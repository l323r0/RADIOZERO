"""
Module de traitement et standardisation audio pour le pipeline d'ingestion.
Gère :
- Le downmixing stéréo et rééchantillonnage à 44.1 kHz
- La suppression des silences en début/fin (< -50dB) via FFmpeg
- La normalisation sonore EBU R128 (-18 LUFS, True Peak -1.5 dBTP)
- L'extraction des tags ID3 (mutagen) et le calcul du BPM (aubio / essentia)
- Le calcul de la clé harmonique (essentia / librosa) + conversion Camelot Wheel
- La mise en quarantaine des fichiers corrompus
"""

import hashlib
import json
import os
import re
import shutil
import subprocess
from datetime import datetime
from typing import Dict, Optional, Tuple

try:
    import mutagen
    from mutagen.easyid3 import EasyID3
    from mutagen.flac import FLAC
    from mutagen.mp3 import MP3
    HAS_MUTAGEN = True
except ImportError:
    mutagen = None
    HAS_MUTAGEN = False


def sanitize_filename(name: str) -> str:
    """Nettoie une chaîne pour en faire un nom de fichier ASCII sécurisé sans accents."""
    import re
    import unicodedata
    # Suppression des accents (NFKD)
    normalized = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode("ascii")
    # Suppression des caractères spéciaux
    cleaned = re.sub(r"[^\w\s-]", "", normalized)
    return re.sub(r"[-\s]+", "_", cleaned).strip("-_").lower()


def run_command(cmd: list) -> Tuple[bool, str]:
    """Exécute une commande système via subprocess."""
    try:
        res = subprocess.run(
            cmd,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            check=True,
        )
        return True, res.stdout
    except subprocess.CalledProcessError as e:
        return False, e.stderr
    except FileNotFoundError:
        return False, f"Binaire introuvable: {cmd[0]}"


def safe_move(src: str, dst: str) -> str:
    """
    Déplace un fichier de façon fiable même entre systèmes de fichiers hétérogènes
    (ex. ext4 WSL -> NTFS/exFAT drvfs) sans échouer sur copystat/chmod.
    """
    os.makedirs(os.path.dirname(os.path.abspath(dst)), exist_ok=True)
    try:
        os.replace(src, dst)
    except OSError:
        shutil.copyfile(src, dst)
        os.remove(src)
    return dst


def _move_with_log(file_path: str, target_dir: str, log_filename: str, reason: str) -> str:
    """Déplace un fichier vers un dossier dédié (quarantaine/doublons) et journalise l'incident."""
    os.makedirs(target_dir, exist_ok=True)
    basename = os.path.basename(file_path)
    dest_path = os.path.join(target_dir, basename)

    if os.path.exists(dest_path):
        name, ext = os.path.splitext(basename)
        dest_path = os.path.join(target_dir, f"{name}_{int(datetime.utcnow().timestamp())}{ext}")

    safe_move(file_path, dest_path)

    log_file = os.path.join(target_dir, log_filename)
    with open(log_file, "a", encoding="utf-8") as f:
        f.write(f"[{datetime.utcnow().isoformat()}] {basename} -> {reason}\n")

    return dest_path


def move_to_quarantine(file_path: str, quarantine_dir: str, reason: str) -> str:
    """Déplace un fichier corrompu ou illisible vers le dossier de quarantaine."""
    return _move_with_log(file_path, quarantine_dir, "quarantine_log.txt", reason)


def move_to_duplicates(file_path: str, duplicates_dir: str, reason: str) -> str:
    """Déplace un fichier doublon vers le dossier dédié aux doublons."""
    return _move_with_log(file_path, duplicates_dir, "duplicates_log.txt", reason)


def compute_audio_hash(file_path: str) -> Optional[str]:
    """
    Calcule l'empreinte SHA-256 du flux audio décodé (PCM s16le 44.1 kHz stéréo),
    indépendamment des tags ID3 ou du nom de fichier.
    Retourne None si FFmpeg échoue ou si le flux est vide.
    """
    if not os.path.exists(file_path):
        return None
    cmd = [
        "ffmpeg", "-v", "error", "-i", file_path,
        "-map", "0:a", "-f", "s16le", "-ac", "2", "-ar", "44100", "-",
    ]
    try:
        proc = subprocess.Popen(
            cmd,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
    except (FileNotFoundError, OSError):
        return None

    hasher = hashlib.sha256()
    total_bytes = 0
    assert proc.stdout is not None
    while True:
        chunk = proc.stdout.read(65536)
        if not chunk:
            break
        hasher.update(chunk)
        total_bytes += len(chunk)

    _, _ = proc.communicate()
    if proc.returncode != 0 or total_bytes == 0:
        return None
    return hasher.hexdigest()


def standardize_audio(input_path: str, temp_dir: str) -> Tuple[bool, Optional[str], Optional[str]]:
    """
    Standardise le fichier audio en une seule passe FFmpeg :
    1. Suppression des silences début/fin (< -50 dB).
    2. Normalisation EBU R128 (-18 LUFS, True Peak -1.5 dBTP).
    3. Rééchantillonnage 44.1 kHz, Downmixing Stéréo (2 canaux).
    Retourne (succès, chemin_normalisé, message_erreur).
    """
    os.makedirs(temp_dir, exist_ok=True)
    filename = os.path.basename(input_path)
    name, ext = os.path.splitext(filename)
    output_ext = ext.lower() if ext.lower() in [".mp3", ".flac"] else ".mp3"
    normalized_path = os.path.join(temp_dir, f"{name}_norm{output_ext}")

    # Filtre combiné : suppression des silences (< -50 dB) + normalisation EBU R128
    combined_filter = (
        "silenceremove=start_periods=1:start_duration=0.1:start_threshold=-50dB:detection=peak,"
        "areverse,"
        "silenceremove=start_periods=1:start_duration=0.1:start_threshold=-50dB:detection=peak,"
        "areverse,"
        "loudnorm=I=-18:TP=-1.5:LRA=7"
    )

    cmd = [
        "ffmpeg", "-y", "-i", input_path,
        "-af", combined_filter,
        "-ar", "44100",
        "-ac", "2",
    ]
    if output_ext == ".mp3":
        cmd.extend(["-c:a", "libmp3lame", "-b:a", "320k"])
    else:
        cmd.extend(["-c:a", "flac"])
    cmd.append(normalized_path)

    success, err = run_command(cmd)
    if not success:
        return False, None, f"Erreur lors de la standardisation/normalisation FFmpeg : {err}"

    return True, normalized_path, None


def _probe_audio_ffprobe(file_path: str) -> dict:
    """Fallback ffprobe pour les conteneurs non lus par mutagen (ex: WebM/Matroska)."""
    info = {
        "duration": 0.0,
        "titre": None,
        "artiste": None,
        "annee": None,
        "existing_bpm": None,
        "existing_genre": None,
    }
    cmd = [
        "ffprobe", "-v", "quiet",
        "-print_format", "json",
        "-show_format", "-show_streams",
        file_path,
    ]
    ok, out = run_command(cmd)
    if not ok or not out:
        return info
    try:
        data = json.loads(out)
    except Exception:
        return info

    fmt = data.get("format") or {}
    dur_raw = fmt.get("duration")
    if dur_raw is None:
        for stream in data.get("streams") or []:
            if stream.get("codec_type") == "audio" and stream.get("duration") is not None:
                dur_raw = stream.get("duration")
                break
    try:
        if dur_raw is not None:
            info["duration"] = round(float(dur_raw), 2)
    except (TypeError, ValueError):
        pass

    tags = {}
    for stream in data.get("streams") or []:
        if stream.get("codec_type") == "audio" and isinstance(stream.get("tags"), dict):
            for k, v in stream["tags"].items():
                tags.setdefault(str(k).lower(), str(v).strip())
    if isinstance(fmt.get("tags"), dict):
        for k, v in fmt["tags"].items():
            tags[str(k).lower()] = str(v).strip()

    if tags.get("title"):
        info["titre"] = tags["title"]
    if tags.get("artist"):
        info["artiste"] = tags["artist"]
    if tags.get("genre"):
        info["existing_genre"] = tags["genre"]
    date_val = tags.get("date") or tags.get("year") or ""
    if date_val[:4].isdigit():
        info["annee"] = int(date_val[:4])
    bpm_val = tags.get("bpm") or ""
    if bpm_val:
        try:
            info["existing_bpm"] = float(bpm_val)
        except ValueError:
            pass
    return info


def extract_metadata(file_path: str) -> dict:
    """
    Extrait les tags audio (titre, artiste, année, bpm, genre) et la durée via mutagen,
    avec fallback automatique ffprobe (nécessaire pour les conteneurs .webm / Matroska).
    """
    meta = {
        "titre": "Inconnu",
        "artiste": "Inconnu",
        "annee": None,
        "duration": 0.0,
        "existing_bpm": None,
        "existing_genre": None,
    }

    if HAS_MUTAGEN:
        try:
            audio = mutagen.File(file_path, easy=True)
            if audio is not None:
                if hasattr(audio, "info") and hasattr(audio.info, "length"):
                    meta["duration"] = round(float(audio.info.length), 2)

                # Lecture unifiée des métadonnées (EasyID3 / Vorbis / MP4)
                if audio.get("title"):
                    meta["titre"] = str(audio["title"][0])
                if audio.get("artist"):
                    meta["artiste"] = str(audio["artist"][0])
                if audio.get("genre"):
                    meta["existing_genre"] = str(audio["genre"][0])

                # Extraction de l'année (ex: '2024' ou '2024-05-12')
                date_val = str(audio.get("date", [""])[0]).strip()
                if date_val[:4].isdigit():
                    meta["annee"] = int(date_val[:4])

                # Extraction du BPM existant
                bpm_val = str(audio.get("bpm", [""])[0]).strip()
                if bpm_val:
                    try:
                        meta["existing_bpm"] = float(bpm_val)
                    except ValueError:
                        pass
        except Exception as e:
            print(f"[Avertissement] Erreur d'analyse des tags mutagen : {e}")

    # Fallback ffprobe si mutagen ne lit pas le conteneur (ex: .webm) ou si la durée est absente
    if meta["duration"] <= 0.0:
        probed = _probe_audio_ffprobe(file_path)
        if probed["duration"] > 0.0:
            meta["duration"] = probed["duration"]
        if meta["titre"] == "Inconnu" and probed["titre"]:
            meta["titre"] = probed["titre"]
        if meta["artiste"] == "Inconnu" and probed["artiste"]:
            meta["artiste"] = probed["artiste"]
        if meta["annee"] is None and probed["annee"] is not None:
            meta["annee"] = probed["annee"]
        if meta["existing_bpm"] is None and probed["existing_bpm"] is not None:
            meta["existing_bpm"] = probed["existing_bpm"]
        if meta["existing_genre"] is None and probed["existing_genre"]:
            meta["existing_genre"] = probed["existing_genre"]

    # Fallback si aucun titre n'est trouvé dans les tags
    if meta["titre"] == "Inconnu":
        meta["titre"] = os.path.splitext(os.path.basename(file_path))[0]

    return meta


# ==============================================================================
# CLÉ HARMONIQUE — TABLE CAMELOT WHEEL (source de vérité, pure Python)
# ==============================================================================
# Mapping note_standardisée (key essentia/librosa) → code Camelot
# Majeur = suffixe B, Mineur = suffixe A
# Les enharmonies (Gb=F#, Db=C#, Ab=G#, Bb=A#) sont toutes couvertes.
_CAMELOT_TABLE: Dict[str, str] = {
    # --- Majeur (B) ---
    "C major":   "8B",  "G major":   "9B",  "D major":  "10B",
    "A major":  "11B",  "E major":  "12B",  "B major":   "1B",
    "F# major":  "2B",  "Gb major":  "2B",  "C# major":  "3B",
    "Db major":  "3B",  "Ab major":  "4B",  "G# major":  "4B",
    "Eb major":  "5B",  "D# major":  "5B",  "Bb major":  "6B",
    "A# major":  "6B",  "F major":   "7B",
    # --- Mineur (A) ---
    "A minor":   "8A",  "E minor":   "9A",  "B minor":  "10A",
    "F# minor": "11A",  "Gb minor": "11A",  "C# minor": "12A",
    "Db minor": "12A",  "Ab minor":  "1A",  "G# minor":  "1A",
    "Eb minor":  "2A",  "D# minor":  "2A",  "Bb minor":  "3A",
    "A# minor":  "3A",  "F minor":   "4A",  "C minor":   "5A",
    "G minor":   "6A",  "D minor":   "7A",
}

# Profils de Krumhansl-Schmuckler (corrélation chroma → clé musicale)
# Référence: Krumhansl, C.L. (1990). Cognitive Foundations of Musical Pitch.
_KS_MAJOR = [6.35, 2.23, 3.48, 2.33, 4.38, 4.09, 2.52, 5.19, 2.39, 3.66, 2.29, 2.88]
_KS_MINOR = [6.33, 2.68, 3.52, 5.38, 2.60, 3.53, 2.54, 4.75, 3.98, 2.69, 3.34, 3.17]
_NOTE_NAMES = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"]


def _note_to_camelot(key_note: str) -> Optional[str]:
    """Convertit une clé normalisée (ex: 'A minor') en code Camelot Wheel (ex: '8A').
    Retourne None si la clé n'est pas dans la table de référence.
    """
    return _CAMELOT_TABLE.get(key_note)


def _ks_detect_key(chroma_mean) -> str:
    """
    Algorithme de Krumhansl-Schmuckler : corrèle un vecteur chroma moyen
    avec les 24 profils de clés (12 majeur + 12 mineur) et retourne la clé
    ayant la corrélation maximale.

    Args:
        chroma_mean: Itérable de 12 valeurs (énergie par demi-ton, C=0 … B=11).

    Returns:
        Chaîne normalisée ex: "A minor", "C major".
    """
    import numpy as np
    chroma = np.array(chroma_mean, dtype=float)
    best_key = "C major"
    best_corr = -999.0

    for shift in range(12):
        # Rotation du profil pour tester chaque tonique
        maj_profile = np.roll(_KS_MAJOR, shift)
        min_profile = np.roll(_KS_MINOR, shift)
        # Coefficient de corrélation de Pearson
        corr_maj = float(np.corrcoef(chroma, maj_profile)[0, 1])
        corr_min = float(np.corrcoef(chroma, min_profile)[0, 1])
        note = _NOTE_NAMES[shift]
        if corr_maj > best_corr:
            best_corr = corr_maj
            best_key = f"{note} major"
        if corr_min > best_corr:
            best_corr = corr_min
            best_key = f"{note} minor"

    return best_key


def calculate_key(file_path: str) -> Optional[Dict[str, str]]:
    """
    Calcule la clé harmonique d'un fichier audio et retourne le code Camelot Wheel.
    Stratégie de détection (par ordre de priorité) :
      1. essentia.KeyExtractor (Linux/prod) — précision élevée
      2. librosa + Krumhansl-Schmuckler (cross-platform) — bonne précision
      3. None si aucune bibliothèque disponible (non bloquant)

    Returns:
        Dict {"key_note": "A minor", "camelot": "8A"} ou None.
    """
    key_note: Optional[str] = None

    # 1. Essentia (Linux / prod)
    try:
        import essentia.standard as es
        loader = es.MonoLoader(filename=file_path, sampleRate=44100)
        audio = loader()
        key_extractor = es.KeyExtractor()
        key, scale, _strength = key_extractor(audio)
        # essentia retourne ("A", "minor") séparément
        key_note = f"{key} {scale}"
    except ImportError:
        pass
    except Exception:
        pass

    # 2. librosa + Krumhansl-Schmuckler (Windows / macOS)
    if key_note is None:
        try:
            import librosa
            import numpy as np
            # Chargement mono, durée limitée à 90s pour la performance
            y, sr = librosa.load(file_path, sr=22050, mono=True, duration=90.0)
            # Chromagramme CQT (meilleure résolution pour la tonalité)
            chroma = librosa.feature.chroma_cqt(y=y, sr=sr, bins_per_octave=36)
            chroma_mean = chroma.mean(axis=1)   # Vecteur de 12 valeurs
            key_note = _ks_detect_key(chroma_mean)
        except ImportError:
            pass
        except Exception:
            pass

    if key_note is None:
        return None

    # Normalisation de la casse (essentia peut renvoyer "major"/"minor" en minuscule)
    # Forme attendue : "Note Scale" ex: "A minor", "C major"
    parts = key_note.strip().split()
    if len(parts) == 2:
        key_note = f"{parts[0].capitalize()} {parts[1].lower()}"

    camelot = _note_to_camelot(key_note)
    if camelot is None:
        # Clé reconnue mais hors table (ne devrait pas arriver)
        return {"key_note": key_note, "camelot": "?"}

    return {"key_note": key_note, "camelot": camelot}


def calculate_bpm(file_path: str, fallback_bpm: Optional[float] = None) -> float:
    """
    Calcule le BPM exact via essentia ou aubio.
    Fallback sur les tags existants ou une valeur par défaut en cas d'absence.
    """
    # 1. Tentative avec aubio
    try:
        import aubio
        samplerate = 44100
        win_s = 512
        hop_s = 512
        s = aubio.source(file_path, samplerate, hop_s)
        samplerate = s.samplerate
        o = aubio.tempo("default", win_s, hop_s, samplerate)
        # Liste des positions de temps
        beats = []
        total_frames = 0
        while True:
            samples, read = s()
            is_beat = o(samples)
            if is_beat:
                this_beat = o.get_last_s()
                beats.append(this_beat)
            total_frames += read
            if read < hop_s:
                break
        bpm = o.get_bpm()
        if bpm and bpm > 40 and bpm < 250:
            return round(float(bpm), 1)
    except ImportError:
        pass
    except Exception:
        pass

    # 2. Tentative avec essentia
    try:
        import essentia.standard as es
        loader = es.MonoLoader(filename=file_path)
        audio = loader()
        rhythm_extractor = es.RhythmExtractor2013(method="multifeature")
        bpm, _, _, _, _ = rhythm_extractor(audio)
        if bpm and bpm > 40 and bpm < 250:
            return round(float(bpm), 1)
    except ImportError:
        pass
    except Exception:
        pass

    # 3. Fallback sur le tag ID3 existant si valide
    if fallback_bpm and fallback_bpm > 40 and fallback_bpm < 250:
        return round(float(fallback_bpm), 1)

    # 4. Fallback par défaut (120.0 BPM)
    return 120.0


def calculate_danceability(file_path: str) -> Optional[float]:
    """
    Calcule un score objectif de dansabilité (0.0 à 1.0) via essentia.standard.Danceability.
    Retourne None si essentia est absent ou si l'analyse échoue.
    """
    if not os.path.exists(file_path):
        return None
    try:
        import essentia.standard as es
        loader = es.MonoLoader(filename=file_path, sampleRate=44100)
        audio = loader()
        danceability_val, _ = es.Danceability()(audio)
        return round(min(1.0, max(0.0, float(danceability_val) / 3.0)), 2)
    except ImportError:
        return None
    except Exception:
        return None


def _measure_duration_sec(audio_array, sr: int = 44100) -> float:
    return float(len(audio_array)) / float(sr) if sr > 0 else 0.0


def extract_essentia_descriptors(file_path: str, bpm_hint: Optional[float] = None) -> Dict[str, object]:
    """
    Extrait les descripteurs Essentia globaux et de bordure (fenêtre 4 mesures)
    pour un morceau musical (Lot 3).

    Retourne un dictionnaire contenant des valeurs None/défaut si Essentia
    n'est pas disponible dans l'environnement local.
    """
    result: Dict[str, object] = {
        "beats_confidence": None,
        "ticks": None,
        "key_strength": None,
        "dynamic_complexity": None,
        "dissonance": None,
        "rms_edge_in": None,
        "rms_edge_out": None,
        "onset_rate_in": None,
        "onset_rate_out": None,
        "centroid_in": None,
        "centroid_out": None,
        "outro_cue_sec": None,
        "intro_calme": False,
    }
    if not os.path.exists(file_path):
        return result

    try:
        import numpy as np
        import essentia.standard as es
    except ImportError:
        return result

    try:
        sr = 44100
        audio = es.MonoLoader(filename=file_path, sampleRate=sr)()
        duration = _measure_duration_sec(audio, sr)
        if duration <= 0:
            return result

        # 1. Rythme & ticks
        bpm, ticks, beats_confidence, _, _ = es.RhythmExtractor2013(method="multifeature")(audio)
        result["beats_confidence"] = round(float(beats_confidence), 4)
        result["ticks"] = [round(float(t), 4) for t in ticks]

        # 2. Clé (force)
        _, _, key_strength = es.KeyExtractor()(audio)
        result["key_strength"] = round(float(key_strength), 4)

        # 3. Complexité dynamique & dissonance
        dyn_complexity, _ = es.DynamicComplexity()(audio)
        result["dynamic_complexity"] = round(float(dyn_complexity), 4)
        spectrum_algo = es.Spectrum()
        windowing = es.Windowing(type="hann")
        spectral_peaks = es.SpectralPeaks()
        dissonance_algo = es.Dissonance()
        diss_vals = []
        for frame in es.FrameGenerator(audio, frameSize=2048, hopSize=1024):
            freqs, mags = spectral_peaks(spectrum_algo(windowing(frame)))
            if len(freqs) > 0:
                diss_vals.append(float(dissonance_algo(freqs, mags)))
        if diss_vals:
            result["dissonance"] = round(float(np.mean(diss_vals)), 4)

        # 4. Fenêtre 4 mesures adaptée au BPM (bornée à [3s, duration/2])
        eff_bpm = float(bpm_hint or bpm or 120.0)
        eff_bpm = eff_bpm if 40.0 < eff_bpm < 250.0 else 120.0
        four_bars_sec = min(duration / 2.0, max(3.0, (60.0 / eff_bpm) * 16.0))
        win_samples = int(four_bars_sec * sr)

        # Détection de fin utile (FadeDetection / chute < -24 dBFS ≈ 0.0631)
        fade_threshold = 10.0 ** (-24.0 / 20.0)
        outro_cue_sec = duration
        hop = int(0.1 * sr)
        for end_idx in range(len(audio), 0, -hop):
            start_idx = max(0, end_idx - hop)
            chunk = audio[start_idx:end_idx]
            if len(chunk) > 0 and float(np.sqrt(np.mean(np.square(chunk)))) >= fade_threshold:
                outro_cue_sec = end_idx / float(sr)
                break
        result["outro_cue_sec"] = round(outro_cue_sec, 3)

        seg_in = audio[:win_samples]
        out_end = int(outro_cue_sec * sr)
        out_start = max(0, out_end - win_samples)
        seg_out = audio[out_start:out_end]

        def _segment_features(seg):
            if len(seg) < 2048:
                return None, None, None
            rms_val = float(es.RMS()(seg))
            onset_rate, _ = es.OnsetRate()(seg)
            c_vals = [float(es.Centroid()(spectrum_algo(windowing(f)))) for f in es.FrameGenerator(seg, frameSize=2048, hopSize=1024)]
            centroid_val = float(np.mean(c_vals)) if c_vals else None
            return round(rms_val, 5), round(float(onset_rate), 4), (round(centroid_val, 4) if centroid_val is not None else None)

        rms_in, onset_in, cent_in = _segment_features(seg_in)
        rms_out, onset_out, cent_out = _segment_features(seg_out)
        result["rms_edge_in"] = rms_in
        result["rms_edge_out"] = rms_out
        result["onset_rate_in"] = onset_in
        result["onset_rate_out"] = onset_out
        result["centroid_in"] = cent_in
        result["centroid_out"] = cent_out

        # Intro calme : faible RMS et faible densité d'attaques (autorise ducking/voice-over)
        if rms_in is not None and onset_in is not None:
            result["intro_calme"] = bool(rms_in < 0.08 and onset_in < 1.5)
    except Exception:
        return result

    return result


def _measure_segment_rms_ffmpeg(file_path: str, start_from_end: bool, duration_sec: float) -> Optional[float]:
    """Mesure le RMS linéaire moyen d'un segment via FFmpeg volumedetect."""
    cmd = ["ffmpeg", "-hide_banner", "-nostats"]
    if start_from_end:
        cmd.extend(["-sseof", f"-{duration_sec:.3f}"])
    else:
        cmd.extend(["-t", f"{duration_sec:.3f}"])
    cmd.extend(["-i", file_path, "-af", "volumedetect", "-f", "null", "-"])
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=15, check=False)
    except Exception:
        return None
    match = re.search(r"mean_volume:\s*([-+]?\d+(?:\.\d+)?)\s*dB", proc.stderr or "")
    if not match:
        return None
    mean_db = float(match.group(1))
    return round(10.0 ** (mean_db / 20.0), 5)


def _measure_segment_centroid_ffmpeg(
    file_path: str,
    start_from_end: bool,
    duration_sec: float,
) -> Optional[float]:
    if not os.path.exists(file_path) or duration_sec <= 0:
        return None
    try:
        import numpy as np
    except ImportError:
        return None
    sr = 22050
    cmd = ["ffmpeg", "-v", "error"]
    if start_from_end:
        cmd.extend(["-sseof", f"-{duration_sec:.2f}"])
    else:
        cmd.extend(["-t", f"{duration_sec:.2f}"])
    cmd.extend(["-i", file_path, "-ac", "1", "-ar", str(sr), "-f", "f32le", "-"])
    try:
        proc = subprocess.run(cmd, capture_output=True, timeout=15, check=False)
    except Exception:
        return None
    if proc.returncode != 0 or not proc.stdout:
        return None
    samples = np.frombuffer(proc.stdout, dtype=np.float32)
    if len(samples) < 512:
        return None
    spec = np.abs(np.fft.rfft(samples))
    total = float(np.sum(spec))
    if total <= 0.0:
        return None
    freqs = np.fft.rfftfreq(len(samples), 1.0 / sr)
    return round(float(np.sum(freqs * spec) / total), 1)


def _measure_intro_cue_ffmpeg(file_path: str, max_scan_sec: float = 16.0) -> Optional[float]:
    """Détecte la fin d'un éventuel silence initial (< -30 dBFS) dans les premières secondes."""
    if not os.path.exists(file_path):
        return None
    try:
        import numpy as np
    except ImportError:
        return None
    sr = 22050
    cmd = [
        "ffmpeg", "-v", "error", "-t", f"{max_scan_sec:.2f}",
        "-i", file_path, "-ac", "1", "-ar", str(sr), "-f", "f32le", "-",
    ]
    try:
        proc = subprocess.run(cmd, capture_output=True, timeout=15, check=False)
    except Exception:
        return None
    if proc.returncode != 0 or not proc.stdout:
        return None
    samples = np.frombuffer(proc.stdout, dtype=np.float32)
    hop = int(0.1 * sr)
    if len(samples) < hop:
        return None
    threshold = 10.0 ** (-30.0 / 20.0)
    for start_idx in range(0, len(samples) - hop + 1, hop):
        chunk = samples[start_idx:start_idx + hop]
        rms = float(np.sqrt(np.mean(np.square(chunk))))
        if rms >= threshold:
            intro_sec = round(start_idx / float(sr), 3)
            return intro_sec if 0.5 < intro_sec <= 15.0 else 0.0
    return 0.0


def _measure_segment_onset_rate_ffmpeg(
    file_path: str,
    start_from_end: bool,
    duration_sec: float,
) -> Optional[float]:
    """Estime la densité d'attaques (onsets/sec) sur une bordure via FFmpeg + numpy."""
    if not os.path.exists(file_path) or duration_sec <= 0:
        return None
    try:
        import numpy as np
    except ImportError:
        return None
    sr = 22050
    cmd = ["ffmpeg", "-v", "error"]
    if start_from_end:
        cmd.extend(["-sseof", f"-{duration_sec:.2f}"])
    else:
        cmd.extend(["-t", f"{duration_sec:.2f}"])
    cmd.extend(["-i", file_path, "-ac", "1", "-ar", str(sr), "-f", "f32le", "-"])
    try:
        proc = subprocess.run(cmd, capture_output=True, timeout=15, check=False)
    except Exception:
        return None
    if proc.returncode != 0 or not proc.stdout:
        return None
    samples = np.frombuffer(proc.stdout, dtype=np.float32)
    hop = int(0.05 * sr)
    n_frames = len(samples) // hop
    if n_frames < 4:
        return None
    frames = samples[: n_frames * hop].reshape(n_frames, hop)
    rms = np.sqrt(np.mean(np.square(frames), axis=1))
    flux = np.maximum(0.0, np.diff(rms, prepend=rms[0]))
    threshold = float(np.mean(flux) + 1.5 * np.std(flux))
    if threshold <= 1e-6:
        return 0.0
    peaks = int(np.sum((flux > threshold) & (flux >= np.roll(flux, 1))))
    actual_dur = (n_frames * hop) / float(sr)
    return round(peaks / actual_dur, 3) if actual_dur > 0 else None


def extract_edge_descriptors_ffmpeg(
    file_path: str,
    bpm_hint: Optional[float] = None,
    duration_hint: Optional[float] = None,
) -> Dict[str, object]:
    """Fallback FFmpeg sans Essentia pour calculer rms_edge_in, rms_edge_out, centroid_in, centroid_out et intro_calme."""
    eff_bpm = float(bpm_hint) if bpm_hint and 40.0 < float(bpm_hint) < 250.0 else 120.0
    duration = float(duration_hint) if duration_hint and float(duration_hint) > 0 else 0.0
    if duration <= 0:
        duration = get_audio_duration(file_path)
    win_sec = min(duration / 2.0, max(3.0, (60.0 / eff_bpm) * 16.0)) if duration > 0 else 4.0

    rms_in = _measure_segment_rms_ffmpeg(file_path, start_from_end=False, duration_sec=win_sec)
    rms_out = _measure_segment_rms_ffmpeg(file_path, start_from_end=True, duration_sec=win_sec)
    centroid_in = _measure_segment_centroid_ffmpeg(file_path, start_from_end=False, duration_sec=win_sec)
    centroid_out = _measure_segment_centroid_ffmpeg(file_path, start_from_end=True, duration_sec=win_sec)
    onset_in = _measure_segment_onset_rate_ffmpeg(file_path, start_from_end=False, duration_sec=win_sec)
    onset_out = _measure_segment_onset_rate_ffmpeg(file_path, start_from_end=True, duration_sec=win_sec)
    intro_cue_sec = _measure_intro_cue_ffmpeg(file_path)
    intro_calme = bool(rms_in is not None and rms_in < 0.08)
    return {
        "rms_edge_in": rms_in,
        "rms_edge_out": rms_out,
        "onset_rate_in": onset_in,
        "onset_rate_out": onset_out,
        "centroid_in": centroid_in,
        "centroid_out": centroid_out,
        "intro_cue_sec": intro_cue_sec,
        "intro_calme": intro_calme,
    }


def analyze_music_audio(file_path: str, fallback_bpm: Optional[float] = None) -> Dict[str, object]:
    """
    Analyse audio complète en UNE SEULE passe Essentia (MonoLoader unique).
    Extrait : calculated_bpm, key_result, danceabilite et les descripteurs
    globaux/de bordure utilisés par arc_engine, match_matrix et transitions.
    Fallback automatique sur aubio / librosa si Essentia n'est pas installé.
    """
    descriptors: Dict[str, object] = {
        "beats_confidence": None,
        "ticks": None,
        "key_strength": None,
        "dynamic_complexity": None,
        "dissonance": None,
        "rms_edge_in": None,
        "rms_edge_out": None,
        "onset_rate_in": None,
        "onset_rate_out": None,
        "centroid_in": None,
        "centroid_out": None,
        "intro_cue_sec": None,
        "outro_cue_sec": None,
        "intro_calme": False,
    }
    output: Dict[str, object] = {
        "calculated_bpm": None,
        "key_result": None,
        "danceabilite": None,
        "descriptors": descriptors,
    }
    if not os.path.exists(file_path):
        output["calculated_bpm"] = calculate_bpm(file_path, fallback_bpm=fallback_bpm)
        return output

    try:
        import numpy as np
        import essentia.standard as es
    except ImportError:
        output["calculated_bpm"] = calculate_bpm(file_path, fallback_bpm=fallback_bpm)
        output["key_result"] = calculate_key(file_path)
        edge = extract_edge_descriptors_ffmpeg(file_path, bpm_hint=output["calculated_bpm"])
        descriptors["rms_edge_in"] = edge["rms_edge_in"]
        descriptors["rms_edge_out"] = edge["rms_edge_out"]
        descriptors["onset_rate_in"] = edge.get("onset_rate_in")
        descriptors["onset_rate_out"] = edge.get("onset_rate_out")
        descriptors["centroid_in"] = edge.get("centroid_in")
        descriptors["centroid_out"] = edge.get("centroid_out")
        descriptors["intro_cue_sec"] = edge.get("intro_cue_sec")
        descriptors["intro_calme"] = edge["intro_calme"]
        return output

    try:
        sr = 44100
        audio = es.MonoLoader(filename=file_path, sampleRate=sr)()
        duration = _measure_duration_sec(audio, sr)
        if duration <= 0:
            output["calculated_bpm"] = fallback_bpm or 120.0
            return output

        # 1. Rythme, ticks & confiance
        bpm, ticks, beats_confidence, _, _ = es.RhythmExtractor2013(method="multifeature")(audio)
        if bpm and 40.0 < bpm < 250.0:
            output["calculated_bpm"] = round(float(bpm), 1)
        elif fallback_bpm and 40.0 < fallback_bpm < 250.0:
            output["calculated_bpm"] = round(float(fallback_bpm), 1)
        else:
            output["calculated_bpm"] = 120.0
        descriptors["beats_confidence"] = round(float(beats_confidence), 4)
        descriptors["ticks"] = [round(float(t), 4) for t in ticks]

        # 2. Clé harmonique & force
        key, scale, key_strength = es.KeyExtractor()(audio)
        key_note = f"{key} {scale}"
        camelot = _note_to_camelot(key_note)
        if camelot:
            output["key_result"] = {"key_note": key_note, "camelot": camelot}
        descriptors["key_strength"] = round(float(key_strength), 4)

        # 3. Dansabilité
        danceability_val, _ = es.Danceability()(audio)
        output["danceabilite"] = round(min(1.0, max(0.0, float(danceability_val) / 3.0)), 2)

        # 4. Complexité dynamique & dissonance
        dyn_complexity, _ = es.DynamicComplexity()(audio)
        descriptors["dynamic_complexity"] = round(float(dyn_complexity), 4)
        spectrum_algo = es.Spectrum()
        windowing = es.Windowing(type="hann")
        spectral_peaks = es.SpectralPeaks()
        dissonance_algo = es.Dissonance()
        diss_vals = []
        for frame in es.FrameGenerator(audio, frameSize=2048, hopSize=1024):
            freqs, mags = spectral_peaks(spectrum_algo(windowing(frame)))
            if len(freqs) > 0:
                diss_vals.append(float(dissonance_algo(freqs, mags)))
        if diss_vals:
            descriptors["dissonance"] = round(float(np.mean(diss_vals)), 4)

        # 5. Descripteurs de bordure (fenêtre 4 mesures) & fin utile (-24 dBFS)
        eff_bpm = float(output["calculated_bpm"] or 120.0)
        four_bars_sec = min(duration / 2.0, max(3.0, (60.0 / eff_bpm) * 16.0))
        win_samples = int(four_bars_sec * sr)

        fade_threshold = 10.0 ** (-24.0 / 20.0)
        outro_cue_sec = duration
        hop = int(0.1 * sr)
        for end_idx in range(len(audio), 0, -hop):
            start_idx = max(0, end_idx - hop)
            chunk = audio[start_idx:end_idx]
            if len(chunk) > 0 and float(np.sqrt(np.mean(np.square(chunk)))) >= fade_threshold:
                outro_cue_sec = end_idx / float(sr)
                break
        descriptors["outro_cue_sec"] = round(outro_cue_sec, 3)

        intro_threshold = 10.0 ** (-30.0 / 20.0)
        intro_limit = min(len(audio), int(16.0 * sr))
        intro_cue_sec = 0.0
        for start_idx in range(0, max(0, intro_limit - hop + 1), hop):
            chunk = audio[start_idx:start_idx + hop]
            if len(chunk) > 0 and float(np.sqrt(np.mean(np.square(chunk)))) >= intro_threshold:
                sec = round(start_idx / float(sr), 3)
                intro_cue_sec = sec if 0.5 < sec <= 15.0 else 0.0
                break
        descriptors["intro_cue_sec"] = intro_cue_sec

        seg_in = audio[:win_samples]
        out_end = int(outro_cue_sec * sr)
        out_start = max(0, out_end - win_samples)
        seg_out = audio[out_start:out_end]

        def _segment_features(seg):
            if len(seg) < 2048:
                return None, None, None
            rms_val = float(es.RMS()(seg))
            onset_rate, _ = es.OnsetRate()(seg)
            c_vals = [float(es.Centroid()(spectrum_algo(windowing(f)))) for f in es.FrameGenerator(seg, frameSize=2048, hopSize=1024)]
            centroid_val = float(np.mean(c_vals)) if c_vals else None
            return round(rms_val, 5), round(float(onset_rate), 4), (round(centroid_val, 4) if centroid_val is not None else None)

        rms_in, onset_in, cent_in = _segment_features(seg_in)
        rms_out, onset_out, cent_out = _segment_features(seg_out)
        descriptors["rms_edge_in"] = rms_in
        descriptors["rms_edge_out"] = rms_out
        descriptors["onset_rate_in"] = onset_in
        descriptors["onset_rate_out"] = onset_out
        descriptors["centroid_in"] = cent_in
        descriptors["centroid_out"] = cent_out

        if rms_in is not None and onset_in is not None:
            descriptors["intro_calme"] = bool(rms_in < 0.08 and onset_in < 1.5)
    except Exception:
        if output["calculated_bpm"] is None:
            output["calculated_bpm"] = calculate_bpm(file_path, fallback_bpm=fallback_bpm)
        if output["key_result"] is None:
            output["key_result"] = calculate_key(file_path)

    return output


def analyze_short_audio(file_path: str) -> Dict[str, object]:
    """
    Analyse Essentia commune pour les jingles et FX (Lot 3).
    Retourne : key_camelot, spectral_centroid, is_spoken, has_music.
    """
    result: Dict[str, object] = {
        "key_camelot": None,
        "spectral_centroid": None,
        "is_spoken": False,
        "has_music": False,
    }
    if not os.path.exists(file_path):
        return result

    key_info = calculate_key(file_path)
    if key_info and key_info.get("camelot") != "?":
        result["key_camelot"] = key_info["camelot"]

    try:
        import numpy as np
        import essentia.standard as es
        sr = 44100
        audio = es.MonoLoader(filename=file_path, sampleRate=sr)()
        if len(audio) >= 2048:
            spectrum_algo = es.Spectrum()
            windowing = es.Windowing(type="hann")
            c_vals = [float(es.Centroid()(spectrum_algo(windowing(f)))) for f in es.FrameGenerator(audio, frameSize=2048, hopSize=1024)]
            if c_vals:
                result["spectral_centroid"] = round(float(np.mean(c_vals)), 4)
            # Heuristique simple voix vs musique (zcr / beat confidence)
            _, _, beats_conf, _, _ = es.RhythmExtractor2013(method="multifeature")(audio)
            has_music = float(beats_conf) >= 0.4
            result["has_music"] = has_music
            result["is_spoken"] = not has_music
    except ImportError:
        pass
    except Exception:
        pass

    return result