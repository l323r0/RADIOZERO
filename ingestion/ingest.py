#!/usr/bin/env python3
"""
=============================================================================
PROJET RADIO - PIPELINE D'INGESTION LOCALE POUR LE MAÎTRE DE RADIO
=============================================================================
Modes disponibles via --mode :
  musique  (défaut) : Pipeline complet en 5 étapes
                      Standardisation FFmpeg + Analyse BPM & Clé Camelot +
                      Qualification humaine + INSERT INTO tracks
  jingle            : Pipeline pour les jingles enregistrés
                      Préécoute + Qualification (nom, trigger_type, valeur cible)
                      + INSERT INTO jingles
  fx                : Pipeline minimal pour les effets sonores
                      Préécoute courte (t=0) + Qualification (nom, event_type)
                      + INSERT INTO fx

Architecture unifiée :
  Un moteur d'exécution générique (_run_pipeline) orchestre les étapes communes
  (FFmpeg EBU R128, gestion des dossiers, quarantaine, anti-collision, nettoyage).
=============================================================================
"""

from concurrent.futures import ThreadPoolExecutor
import glob
import json
import os
import shutil
import sys
from typing import Callable, Optional, Set, Tuple

# Configuration robuste du PYTHONPATH
CURRENT_DIR = os.path.dirname(os.path.abspath(__file__))
BASE_DIR = os.path.dirname(CURRENT_DIR)
for path in [CURRENT_DIR, BASE_DIR]:
    if path not in sys.path:
        sys.path.insert(0, path)

import click
from dotenv import load_dotenv

# Modules internes d'ingestion
try:
    from ingestion.audio_processing import (
        analyze_music_audio,
        compute_audio_hash,
        extract_metadata,
        move_to_duplicates,
        move_to_quarantine,
        safe_move,
        sanitize_filename,
        standardize_audio,
    )
    from ingestion.audition import play_preview, stop_preview
    from ingestion.metadata_enrichment import enrich_track_metadata, suggest_energy
    from ingestion.tags_reference import ALL_ALLOWED_TAGS, CANONICAL_TAGS
    from ingestion.youtube_downloader import download_youtube_playlist
except ImportError:
    from audio_processing import (
        analyze_music_audio,
        compute_audio_hash,
        extract_metadata,
        move_to_duplicates,
        move_to_quarantine,
        safe_move,
        sanitize_filename,
        standardize_audio,
    )
    from audition import play_preview, stop_preview
    from metadata_enrichment import enrich_track_metadata, suggest_energy
    from tags_reference import ALL_ALLOWED_TAGS, CANONICAL_TAGS
    from youtube_downloader import download_youtube_playlist

# Chargement du fichier .env
load_dotenv(os.path.join(BASE_DIR, ".env"))

# Import optionnel de psycopg2 pour l'accès PostgreSQL direct
try:
    import psycopg2
    HAS_PSYCOPG2 = True
except ImportError:
    HAS_PSYCOPG2 = False

# Référentiels pour les modes jingle et fx
JINGLE_TRIGGER_TYPES = ["style", "nationalite", "energie", "hourly", "emergency", "transition"]
FX_EVENT_TYPES = ["harbor_in", "harbor_out", "transition_up", "transition_down", "energie_up", "energie_down", "custom"]


def get_db_connection():
    """Établit la connexion à la base de données PostgreSQL de production."""
    if not HAS_PSYCOPG2:
        return None
    host = os.getenv("POSTGRES_HOST", "localhost")
    if host == "postgres":
        host = "localhost"
    port = int(os.getenv("POSTGRES_PORT", 5432))
    user = os.getenv("POSTGRES_USER", "radio_user")
    password = os.getenv("POSTGRES_PASSWORD", "radio_dev_password_123")
    dbname = os.getenv("POSTGRES_DB", "radio_db")
    try:
        return psycopg2.connect(
            host=host,
            port=port,
            user=user,
            password=password,
            dbname=dbname,
            connect_timeout=3,
        )
    except Exception as e:
        click.secho(f"[Avertissement] Connexion PostgreSQL directe impossible ({e}). Mode dégradé actif.", fg="yellow")
        return None


def fetch_allowed_tags(conn) -> Set[str]:
    """
    Récupère le dictionnaire des tags autorisés depuis la table tags_ref.
    Fallback : ensemble canonique ALL_ALLOWED_TAGS (tags_reference.py).
    """
    if conn is None:
        return ALL_ALLOWED_TAGS
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT tag FROM tags_ref;")
            rows = cur.fetchall()
            if rows:
                return {row[0].strip().lower() for row in rows}
    except Exception as e:
        click.secho(f"[Avertissement] Erreur lecture tags_ref : {e}. Utilisation des tags par défaut.", fg="yellow")
    return ALL_ALLOWED_TAGS


def _discover_files(source_dir: str) -> list:
    """Scanne un dossier et retourne la liste triée des fichiers audio trouvés."""
    patterns = ["*.mp3", "*.flac", "*.wav", "*.ogg", "*.opus", "*.m4a", "*.webm"]
    files = []
    for pat in patterns:
        files.extend(glob.glob(os.path.join(source_dir, pat)))
        files.extend(glob.glob(os.path.join(source_dir, pat.upper())))
    return sorted(list(set(files)))


def _read_source_sidecar_data(raw_file: str) -> dict:
    """Lit les métadonnées complètes du fichier compagnon .source.json si présent."""
    sidecar_path = f"{raw_file}.source.json"
    if os.path.exists(sidecar_path):
        try:
            with open(sidecar_path, "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, dict):
                return data
        except Exception:
            pass
    return {}


def _read_source_sidecar(raw_file: str) -> Tuple[str, Optional[str]]:
    """Lit les métadonnées de provenance (.source.json) si présentes à côté du fichier brut."""
    data = _read_source_sidecar_data(raw_file)
    src_type = str(data.get("source_type") or "local").strip()
    src_id = data.get("source_id")
    return src_type, (str(src_id).strip() if src_id else None)


def _cleanup_source_sidecar(raw_file: str) -> None:
    """Supprime le fichier .source.json compagnon après traitement du fichier brut."""
    sidecar_path = f"{raw_file}.source.json"
    if os.path.exists(sidecar_path):
        os.remove(sidecar_path)


def fetch_known_youtube_ids(conn) -> Set[str]:
    """Récupère les IDs vidéo YouTube déjà présents en base pour éviter de les re-télécharger."""
    if conn is None:
        return set()
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT source_id FROM tracks WHERE source_type = 'youtube' AND source_id IS NOT NULL;")
            return {str(row[0]) for row in cur.fetchall() if row[0]}
    except Exception:
        return set()


def _save_and_commit_audio(
    norm_file: str,
    raw_file: str,
    dest_dir: str,
    base_name: str,
    duration_sec: float,
    docker_dir: str,
    insert_fn: Optional[Callable[[Optional[object], str], None]],
    conn,
) -> bool:
    """Déplace le fichier normalisé vers la destination et insère en base de données."""
    dest_filename = f"{base_name}.mp3"
    dest_filepath = os.path.join(dest_dir, dest_filename)

    # Gestion anti-collision
    if os.path.exists(dest_filepath):
        dest_filename = f"{base_name}_{int(duration_sec)}.mp3"
        dest_filepath = os.path.join(dest_dir, dest_filename)

    safe_move(norm_file, dest_filepath)
    docker_path = f"{docker_dir}/{dest_filename}"

    if conn and insert_fn:
        try:
            insert_fn(conn, docker_path)
            conn.commit()
            click.secho("✔ Enregistrement inséré avec succès dans PostgreSQL.", fg="green", bold=True)
        except Exception as db_err:
            conn.rollback()
            click.secho(f"✖ Erreur lors de l'insertion SQL : {db_err}", fg="red")
    else:
        click.secho("ℹ Mode sans base de données directe. Fichier prêt dans le dossier de production.", fg="yellow")

    if os.path.exists(raw_file):
        os.remove(raw_file)
    _cleanup_source_sidecar(raw_file)
    click.secho(f"✔ Élément ajouté avec succès : {dest_filename}\n", fg="green", bold=True)
    return True


def find_duplicate_track(
    conn,
    audio_hash: Optional[str],
    artiste: str,
    titre: str,
    duration_sec: float,
    source_type: str = "local",
    source_id: Optional[str] = None,
) -> Optional[tuple]:
    """
    Vérifie si un morceau identique (source_id, audio_hash) ou très proche
    (artiste, titre, durée ±3s) existe déjà dans la table tracks.
    Retourne (match_type, dict_info) ou None.
    """
    if conn is None:
        return None
    try:
        with conn.cursor() as cur:
            if source_id:
                cur.execute(
                    """
                    SELECT id, titre, artiste, path, duration
                    FROM tracks
                    WHERE source_type = %s AND source_id = %s
                    LIMIT 1;
                    """,
                    (source_type, source_id),
                )
                row = cur.fetchone()
                if row:
                    return ("exact", {
                        "id": row[0], "titre": row[1], "artiste": row[2],
                        "path": row[3], "duration": row[4],
                    })
            if audio_hash:
                cur.execute(
                    "SELECT id, titre, artiste, path, duration FROM tracks WHERE audio_hash = %s LIMIT 1;",
                    (audio_hash,),
                )
                row = cur.fetchone()
                if row:
                    return ("exact", {
                        "id": row[0], "titre": row[1], "artiste": row[2],
                        "path": row[3], "duration": row[4],
                    })
            clean_artist = (artiste or "").strip()
            clean_title = (titre or "").strip()
            if clean_artist and clean_title and clean_artist.lower() != "inconnu":
                cur.execute(
                    """
                    SELECT id, titre, artiste, path, duration
                    FROM tracks
                    WHERE LOWER(artiste) = LOWER(%s)
                      AND LOWER(titre) = LOWER(%s)
                      AND ABS(duration - %s) <= 3.0
                    LIMIT 1;
                    """,
                    (clean_artist, clean_title, duration_sec),
                )
                row = cur.fetchone()
                if row:
                    return ("probable", {
                        "id": row[0], "titre": row[1], "artiste": row[2],
                        "path": row[3], "duration": row[4],
                    })
    except Exception as e:
        click.secho(f"[Avertissement] Vérification doublon ignorée ({e}).", fg="yellow")
    return None


def _process_audio_async(raw_file: str, temp_dir: str, compute_hash: bool, is_musique: bool) -> dict:
    """
    Exécute en parallèle de la saisie humaine :
    1. Standardisation FFmpeg (silenceremove + loudnorm EBU R128).
    2. Empreinte audio_hash, BPM, clé harmonique et descripteurs Essentia (en mode musique).
    """
    norm_ok, norm_file, norm_err = standardize_audio(raw_file, temp_dir)
    if not norm_ok or not norm_file:
        return {"status": "norm_error", "error": str(norm_err)}

    result = {
        "status": "ok",
        "norm_file": norm_file,
        "audio_hash": compute_audio_hash(norm_file) if compute_hash else None,
        "calculated_bpm": None,
        "key_result": None,
        "danceabilite": None,
        "descriptors": {},
    }
    if is_musique:
        meta_norm = extract_metadata(norm_file)
        analysis = analyze_music_audio(norm_file, fallback_bpm=meta_norm.get("existing_bpm"))
        result["calculated_bpm"] = analysis.get("calculated_bpm")
        result["key_result"] = analysis.get("key_result")
        result["danceabilite"] = analysis.get("danceabilite")
        result["descriptors"] = analysis.get("descriptors") or {}
    return result


def _run_pipeline(
    mode_name: str,
    source_dir: str,
    dest_dir: str,
    quarantine_dir: str,
    docker_dir: str,
    process_item_fn: Callable,
    theme_color: str = "cyan",
    load_tags: bool = False,
    duplicates_dir: Optional[str] = None,
    check_duplicates: bool = False,
):
    """
    Moteur générique d'exécution du pipeline d'ingestion.
    Gère la préparation des dossiers, la standardisation FFmpeg,
    l'appel au handler spécifique au mode, la validation et le nettoyage.
    """
    temp_dir = os.path.join(BASE_DIR, ".temp_ingest")

    # 1. Initialisation de l'environnement
    click.secho(f"▶ Étape 1 : Initialisation & Vérification de l'environnement ({mode_name.capitalize()})...", fg="blue", bold=True)
    os.makedirs(source_dir, exist_ok=True)
    os.makedirs(dest_dir, exist_ok=True)
    os.makedirs(quarantine_dir, exist_ok=True)
    if check_duplicates and duplicates_dir:
        os.makedirs(duplicates_dir, exist_ok=True)
    os.makedirs(temp_dir, exist_ok=True)

    click.echo(f"  • Dossier source      : {source_dir}")
    click.echo(f"  • Dossier destination : {dest_dir}")
    click.echo(f"  • Dossier quarantaine : {quarantine_dir}")
    if check_duplicates and duplicates_dir:
        click.echo(f"  • Dossier doublons    : {duplicates_dir}")

    conn = get_db_connection()
    allowed_tags = fetch_allowed_tags(conn) if load_tags else set()
    if load_tags:
        click.secho(f"  • {len(allowed_tags)} tags autorisés chargés en mémoire.", fg="green")
    click.echo()

    files = _discover_files(source_dir)
    if not files:
        click.secho(f"ℹ Aucun fichier audio trouvé dans '{source_dir}'.", fg="yellow")
        return

    click.secho(f"✔ {len(files)} fichier(s) détecté(s) pour traitement.\n", fg="green", bold=True)

    # 2. Traitement morceau par morceau : saisie humaine en parallèle du traitement audio
    #    + pré-chauffage du morceau suivant (N+1)
    last_nationality = "France"
    is_musique = mode_name == "musique"
    compute_hash = bool(check_duplicates and duplicates_dir)

    with ThreadPoolExecutor(max_workers=4) as executor:
        next_future = executor.submit(
            _process_audio_async, files[0], temp_dir, compute_hash, is_musique
        )

        for idx, raw_file in enumerate(files, start=1):
            filename = os.path.basename(raw_file)
            sidecar = _read_source_sidecar_data(raw_file)
            source_type = str(sidecar.get("source_type") or "local").strip()
            source_id_raw = sidecar.get("source_id")
            source_id = str(source_id_raw).strip() if source_id_raw else None
            click.secho("━" * 70, fg=theme_color)
            click.secho(f"[{idx}/{len(files)}] {mode_name.upper()} entrant : {filename}", fg=theme_color, bold=True)
            click.secho("━" * 70, fg=theme_color)

            audio_future = next_future
            if idx < len(files):
                next_future = executor.submit(
                    _process_audio_async, files[idx], temp_dir, compute_hash, is_musique
                )

            try:
                meta = extract_metadata(raw_file)
                # Compléter depuis .source.json (utile notamment avec --format raw)
                if sidecar.get("artist") and meta.get("artiste") in (None, "", "Inconnu"):
                    meta["artiste"] = str(sidecar["artist"]).strip()
                if sidecar.get("title") and meta.get("titre") in (None, "", "Inconnu", os.path.splitext(filename)[0]):
                    meta["titre"] = str(sidecar["title"]).strip()
                if isinstance(sidecar.get("year"), int) and meta.get("annee") is None:
                    meta["annee"] = sidecar["year"]
                meta["source_type"] = source_type
                meta["source_id"] = source_id
                meta["default_nationality"] = last_nationality
                duration_sec = meta.get("duration", 0.0)
                if duration_sec <= 0:
                    raise ValueError("Durée audio nulle ou indéterminable.")
            except Exception as e:
                click.secho(f"✖ Fichier corrompu ou illisible : {e}", fg="red")
                move_to_quarantine(raw_file, quarantine_dir, str(e))
                _cleanup_source_sidecar(raw_file)
                continue

            # Pré-contrôle de doublon AVANT l'appel MusicBrainz et la qualification humaine
            if check_duplicates and duplicates_dir and conn is not None:
                early_dup = find_duplicate_track(
                    conn=conn,
                    audio_hash=None,
                    artiste=meta.get("artiste", ""),
                    titre=meta.get("titre", ""),
                    duration_sec=duration_sec,
                    source_type=source_type,
                    source_id=source_id,
                )
                if early_dup and early_dup[0] == "exact":
                    existing = early_dup[1]
                    click.secho(
                        f"  ⚠ Doublon exact détecté avant qualification : "
                        f"'{existing['artiste']} - {existing['titre']}' ({existing['path']})",
                        fg="yellow",
                        bold=True,
                    )
                    prep = audio_future.result()
                    if prep.get("norm_file") and os.path.exists(prep["norm_file"]):
                        os.remove(prep["norm_file"])
                    move_to_duplicates(
                        raw_file,
                        duplicates_dir,
                        f"Doublon exact anticipé (src={source_id}) de '{existing['artiste']} - {existing['titre']}'",
                    )
                    _cleanup_source_sidecar(raw_file)
                    click.secho("  → Fichier déplacé vers le dossier doublons.\n", fg="yellow")
                    continue

            click.echo("⚙ Normalisation EBU R128 lancée en arrière-plan pendant votre saisie...")

            # Enrichissement MusicBrainz (nationalité, année originale, tags suggérés)
            if is_musique:
                mb = enrich_track_metadata(meta.get("artiste", ""), meta.get("titre", ""), allowed_tags)
                if mb.get("nationality"):
                    meta["default_nationality"] = mb["nationality"]
                if mb.get("year") and (meta.get("annee") is None or mb["year"] < meta["annee"]):
                    meta["annee"] = mb["year"]
                if mb.get("tags"):
                    meta["suggested_tags"] = mb["tags"]

            # Qualification humaine immédiate sur le fichier brut pendant que FFmpeg tourne
            try:
                item_result = process_item_fn(raw_file, filename, meta, duration_sec, allowed_tags)
                if meta.get("selected_nationality"):
                    last_nationality = meta["selected_nationality"]
            except Exception as proc_err:
                click.secho(f"✖ Erreur lors de la qualification : {proc_err}", fg="red")
                prep = audio_future.result()
                if prep.get("norm_file") and os.path.exists(prep["norm_file"]):
                    os.remove(prep["norm_file"])
                continue

            if not audio_future.done():
                click.secho("⏳ Finalisation du traitement audio en cours...", fg="cyan")
            prep = audio_future.result()

            if prep["status"] == "norm_error":
                click.secho(f"✖ Échec de la normalisation : {prep['error']}", fg="red")
                move_to_quarantine(raw_file, quarantine_dir, prep["error"])
                _cleanup_source_sidecar(raw_file)
                continue

            norm_file = prep["norm_file"]
            meta["audio_hash"] = prep.get("audio_hash")
            if prep.get("calculated_bpm") is not None:
                meta["calculated_bpm"] = prep["calculated_bpm"]
            if prep.get("key_result") is not None:
                meta["key_result"] = prep["key_result"]
            if prep.get("danceabilite") is not None:
                meta["danceabilite"] = prep["danceabilite"]
            if prep.get("descriptors"):
                meta["descriptors"] = prep["descriptors"]

            if not item_result:
                if os.path.exists(norm_file):
                    os.remove(norm_file)
                click.secho("✖ Opération annulée. Fichiers temporaires supprimés.\n", fg="yellow")
                continue

            # Détection de doublons (mode musique) avant insertion en base
            if check_duplicates and duplicates_dir:
                audio_hash = meta.get("audio_hash")
                dup = find_duplicate_track(
                    conn=conn,
                    audio_hash=audio_hash,
                    artiste=meta.get("artiste", ""),
                    titre=meta.get("titre", ""),
                    duration_sec=duration_sec,
                    source_type=source_type,
                    source_id=source_id,
                )
                if dup:
                    match_type, existing = dup
                    if match_type == "exact":
                        click.secho(
                            f"  ⚠ Doublon exact détecté : "
                            f"'{existing['artiste']} - {existing['titre']}' ({existing['path']})",
                            fg="yellow",
                            bold=True,
                        )
                        move_to_duplicates(
                            raw_file,
                            duplicates_dir,
                            f"Doublon exact (hash={str(audio_hash)[:12]}, src={source_id}) de '{existing['artiste']} - {existing['titre']}'",
                        )
                        _cleanup_source_sidecar(raw_file)
                        if os.path.exists(norm_file):
                            os.remove(norm_file)
                        click.secho("  → Fichier déplacé vers le dossier doublons.\n", fg="yellow")
                        continue
                    else:
                        click.secho(
                            f"  ⚠ Doublon probable détecté : '{existing['artiste']} - {existing['titre']}' "
                            f"({existing['duration']}s, {existing['path']})",
                            fg="yellow",
                            bold=True,
                        )
                        if click.confirm("  Déplacer ce fichier vers le dossier doublons ?", default=True):
                            move_to_duplicates(
                                raw_file,
                                duplicates_dir,
                                f"Doublon probable de '{existing['artiste']} - {existing['titre']}'",
                            )
                            _cleanup_source_sidecar(raw_file)
                            if os.path.exists(norm_file):
                                os.remove(norm_file)
                            click.secho("  → Fichier déplacé vers le dossier doublons.\n", fg="yellow")
                            continue

            base_name, insert_fn = item_result
            _save_and_commit_audio(
                norm_file=norm_file,
                raw_file=raw_file,
                dest_dir=dest_dir,
                base_name=base_name,
                duration_sec=duration_sec,
                docker_dir=docker_dir,
                insert_fn=insert_fn,
                conn=conn,
            )

    # 3. Nettoyage final
    shutil.rmtree(temp_dir, ignore_errors=True)
    if conn:
        conn.close()

    click.secho("=" * 70, fg=theme_color, bold=True)
    click.secho(f"✔ Fin du traitement du lot ({mode_name}).", fg="green", bold=True)
    click.secho("=" * 70, fg=theme_color, bold=True)


# ==============================================================================
# HANDLER : MUSIQUE
# ==============================================================================

def _handle_musique_item(norm_file: str, filename: str, meta: dict, duration_sec: float, allowed_tags: Set[str]):
    # Affichage immédiat sans bloquer (BPM / Clé / Danceabilité calculés en arrière-plan)
    bpm_disp = meta.get("calculated_bpm") or meta.get("existing_bpm") or "calcul en cours..."
    key_result = meta.get("key_result")
    click.secho(
        f"  ✔ Titre: '{meta['titre']}' | Artiste: '{meta['artiste']}' | "
        f"BPM: {bpm_disp} | Durée: {duration_sec}s",
        fg="green"
    )
    if key_result:
        click.secho(f"  ✔ Clé harmonique : {key_result['key_note']} → Camelot {key_result['camelot']}", fg="green")
    else:
        click.secho("  ℹ  Clé harmonique : calculée en arrière-plan.", fg="cyan")

    # Préécoute 5s à 33%
    click.echo("\n🎧 Étape 4 : Qualification Humaine (Audition du refrain à 33%)...")
    preview_proc = play_preview(norm_file, duration_sec)
    if preview_proc:
        click.secho("  ▶ Lecture de 5 secondes en cours (ffplay)...", fg="magenta")

    try:
        # 1. Énergie
        suggested_energy = suggest_energy(
            meta.get("calculated_bpm") or meta.get("existing_bpm"),
            meta.get("danceabilite"),
        )
        energy = None
        while energy is None:
            raw = click.prompt(
                "  ⚡ Énergie (note entière de 1 à 5)",
                default=str(suggested_energy) if suggested_energy else None,
                type=str,
            ).strip()
            if raw.isdigit() and 1 <= int(raw) <= 5:
                energy = int(raw)
            else:
                click.secho("    Erreur : Saisir un chiffre entier entre 1 et 5.", fg="red")

        # 2. Nationalité (mémorise la dernière saisie du lot)
        default_nat = meta.get("default_nationality", "France")
        nationality = click.prompt("  🌍 Nationalité de l'artiste", default=default_nat, type=str).strip()
        if nationality:
            meta["selected_nationality"] = nationality

        # 3. Année
        if meta.get("annee") is None:
            click.secho("  ℹ  Aucune année trouvée dans les tags ID3.", fg="yellow")
            annee_str = click.prompt("  📅 Année de sortie (laisser vide pour ignorer)", default="", type=str).strip()
            if annee_str.isdigit() and 1900 <= int(annee_str) <= 2030:
                meta["annee"] = int(annee_str)
        else:
            click.secho(f"  📅 Année détectée : {meta['annee']}", fg="green")

        # 4. Tags
        suggested_tags = meta.get("suggested_tags") or []
        default_tags_str = ",".join(suggested_tags) if suggested_tags else None
        allowed_tags_list = ", ".join(sorted(allowed_tags))
        chosen_tags = []
        primary_style = "Electro"
        while not chosen_tags:
            tags_input = click.prompt(
                f"  🏷  Tags (séparés par virgules) : {allowed_tags_list}\n  Tags",
                default=default_tags_str,
                type=str
            ).strip()
            candidates = [t.strip().lower() for t in tags_input.split(",") if t.strip()]
            invalid = [t for t in candidates if t not in allowed_tags]
            if not candidates:
                click.secho("    Erreur : Spécifier au moins 1 tag.", fg="red")
            elif invalid:
                click.secho(f"    ✖ Tags non autorisés : {', '.join(invalid)}", fg="red", bold=True)
                click.secho(f"    Disponibles : {', '.join(sorted(list(allowed_tags)))}", fg="yellow")
            else:
                chosen_tags = candidates
                primary_style = chosen_tags[0].capitalize()
                click.secho(f"    ✔ Tags validés : {', '.join(chosen_tags)} (Style: {primary_style})", fg="green")
    finally:
        stop_preview(preview_proc)

    # Récapitulatif
    click.echo()
    click.secho("┌────────────────────────────────────────────────────────────────────┐", fg="yellow")
    click.secho("│                    RÉCAPITULATIF DE QUALIFICATION                  │", fg="yellow", bold=True)
    click.secho("├────────────────────────────────────────────────────────────────────┤", fg="yellow")
    click.echo(f"│ Titre         : {meta['titre']:<51} │")
    click.echo(f"│ Artiste       : {meta['artiste']:<51} │")
    click.echo(f"│ Style (Tags)  : {primary_style} ({', '.join(chosen_tags)})"[:68] + " │")
    click.echo(f"│ BPM exact     : {str(bpm_disp):<51} │")
    key_disp = f"{key_result['key_note']} ({key_result['camelot']})" if key_result else "Calcul en arrière-plan"
    click.echo(f"│ Clé / Camelot : {key_disp:<51} │")
    click.echo(f"│ Énergie (1-5) : {str(energy):<51} │")
    click.echo(f"│ Nationalité   : {nationality:<51} │")
    annee_disp = str(meta['annee']) if meta.get('annee') else "Non renseignée"
    click.echo(f"│ Année         : {annee_disp:<51} │")
    click.echo(f"│ Durée finale  : {str(duration_sec)}s"[:68] + " │")
    click.secho("└────────────────────────────────────────────────────────────────────┘", fg="yellow")

    if not click.confirm("\nValider et insérer ce morceau dans la bibliothèque de production ?", default=True):
        return None

    safe_artist = sanitize_filename(meta["artiste"])
    safe_title = sanitize_filename(meta["titre"])
    base_name = f"{safe_artist}_{safe_title}"

    def insert_track(conn, docker_path: str):
        calculated_bpm = meta.get("calculated_bpm") or meta.get("existing_bpm") or 120.0
        final_key = meta.get("key_result")
        desc = meta.get("descriptors") or {}
        ticks_json = json.dumps(desc["ticks"]) if desc.get("ticks") is not None else None
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO tracks (
                    titre, artiste, style, tags, bpm, nationalite, energie, annee,
                    propose_par, key_note, camelot, danceabilite,
                    beats_confidence, ticks, key_strength, dynamic_complexity, dissonance,
                    rms_edge_in, rms_edge_out, onset_rate_in, onset_rate_out,
                    centroid_in, centroid_out, intro_cue_sec, outro_cue_sec, intro_calme,
                    audio_hash, source_type, source_id,
                    path, duration, activ, is_available
                ) VALUES (
                    %s, %s, %s, %s, %s, %s, %s, %s,
                    %s, %s, %s, %s,
                    %s, %s::jsonb, %s, %s, %s,
                    %s, %s, %s, %s,
                    %s, %s, %s, %s, %s,
                    %s, %s, %s,
                    %s, %s, %s, %s
                ) ON CONFLICT (path) DO UPDATE SET
                    titre              = EXCLUDED.titre,
                    artiste            = EXCLUDED.artiste,
                    style              = EXCLUDED.style,
                    tags               = EXCLUDED.tags,
                    bpm                = EXCLUDED.bpm,
                    nationalite        = COALESCE(EXCLUDED.nationalite, tracks.nationalite),
                    energie            = EXCLUDED.energie,
                    annee              = COALESCE(EXCLUDED.annee, tracks.annee),
                    key_note           = EXCLUDED.key_note,
                    camelot            = EXCLUDED.camelot,
                    danceabilite       = COALESCE(EXCLUDED.danceabilite, tracks.danceabilite),
                    beats_confidence   = COALESCE(EXCLUDED.beats_confidence, tracks.beats_confidence),
                    ticks              = COALESCE(EXCLUDED.ticks, tracks.ticks),
                    key_strength       = COALESCE(EXCLUDED.key_strength, tracks.key_strength),
                    dynamic_complexity = COALESCE(EXCLUDED.dynamic_complexity, tracks.dynamic_complexity),
                    dissonance         = COALESCE(EXCLUDED.dissonance, tracks.dissonance),
                    rms_edge_in        = COALESCE(EXCLUDED.rms_edge_in, tracks.rms_edge_in),
                    rms_edge_out       = COALESCE(EXCLUDED.rms_edge_out, tracks.rms_edge_out),
                    onset_rate_in      = COALESCE(EXCLUDED.onset_rate_in, tracks.onset_rate_in),
                    onset_rate_out     = COALESCE(EXCLUDED.onset_rate_out, tracks.onset_rate_out),
                    centroid_in        = COALESCE(EXCLUDED.centroid_in, tracks.centroid_in),
                    centroid_out       = COALESCE(EXCLUDED.centroid_out, tracks.centroid_out),
                    intro_cue_sec      = COALESCE(EXCLUDED.intro_cue_sec, tracks.intro_cue_sec),
                    outro_cue_sec      = COALESCE(EXCLUDED.outro_cue_sec, tracks.outro_cue_sec),
                    intro_calme        = CASE WHEN EXCLUDED.rms_edge_in IS NOT NULL THEN EXCLUDED.intro_calme ELSE tracks.intro_calme END,
                    audio_hash         = COALESCE(EXCLUDED.audio_hash, tracks.audio_hash),
                    source_type        = EXCLUDED.source_type,
                    source_id          = COALESCE(EXCLUDED.source_id, tracks.source_id),
                    is_available       = TRUE,
                    disabled_reason    = NULL;
                """,
                (
                    meta["titre"], meta["artiste"], primary_style, ",".join(chosen_tags),
                    calculated_bpm, nationality, energy, meta.get("annee"),
                    "LeZero",
                    final_key["key_note"] if final_key else None,
                    final_key["camelot"] if final_key else None,
                    meta.get("danceabilite"),
                    desc.get("beats_confidence"),
                    ticks_json,
                    desc.get("key_strength"),
                    desc.get("dynamic_complexity"),
                    desc.get("dissonance"),
                    desc.get("rms_edge_in"),
                    desc.get("rms_edge_out"),
                    desc.get("onset_rate_in"),
                    desc.get("onset_rate_out"),
                    desc.get("centroid_in"),
                    desc.get("centroid_out"),
                    desc.get("intro_cue_sec"),
                    desc.get("outro_cue_sec"),
                    bool(desc.get("intro_calme", False)),
                    meta.get("audio_hash"),
                    meta.get("source_type", "local"),
                    meta.get("source_id"),
                    docker_path, duration_sec, True, True
                )
            )

    return base_name, insert_track


# ==============================================================================
# HANDLER : JINGLE
# ==============================================================================

def _handle_jingle_item(norm_file: str, filename: str, meta: dict, duration_sec: float, allowed_tags: Set[str]):
    click.echo("\n🎧 Étape 3 : Préécoute du jingle (5s à 33%)...")
    preview_proc = play_preview(norm_file, duration_sec)
    if preview_proc:
        click.secho("  ▶ Lecture en cours...", fg="magenta")

    nom_default = os.path.splitext(filename)[0]
    nom = click.prompt("  🎙  Nom du jingle", default=nom_default, type=str).strip()

    click.secho(f"  Types disponibles : {', '.join(JINGLE_TRIGGER_TYPES)}", fg="yellow")
    trigger_type = None
    while trigger_type is None:
        raw_trigger = click.prompt("  🎯 Type de déclencheur (trigger_type)", default="hourly", type=str).strip().lower()
        if raw_trigger in JINGLE_TRIGGER_TYPES:
            trigger_type = raw_trigger
        else:
            click.secho(f"    ✖ Choix invalide : {', '.join(JINGLE_TRIGGER_TYPES)}", fg="red")

    target_value = None
    if trigger_type in ("style", "nationalite", "energie"):
        target_value = click.prompt(f"  🎯 Valeur cible pour '{trigger_type}'", default="", type=str).strip() or None

    stop_preview(preview_proc)

    click.echo()
    click.secho("┌────────────────────────────────────────────────────────────────────┐", fg="magenta")
    click.secho("│               RÉCAPITULATIF JINGLE                                │", fg="magenta", bold=True)
    click.secho("├────────────────────────────────────────────────────────────────────┤", fg="magenta")
    click.echo(f"│ Nom             : {nom:<49} │")
    click.echo(f"│ Trigger type    : {trigger_type:<49} │")
    click.echo(f"│ Valeur cible    : {str(target_value or '—'):<49} │")
    click.echo(f"│ Durée           : {str(duration_sec)}s"[:68] + " │")
    click.secho("└────────────────────────────────────────────────────────────────────┘", fg="magenta")

    if not click.confirm("\nValider et insérer ce jingle dans la base ?", default=True):
        return None

    base_name = sanitize_filename(nom)

    def insert_jingle(conn, docker_path: str):
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO jingles (titre, path, duration, trigger_type, target_value, activ, is_available)
                VALUES (%s, %s, %s, %s, %s, %s, %s)
                ON CONFLICT (path) DO UPDATE SET
                    titre        = EXCLUDED.titre,
                    trigger_type = EXCLUDED.trigger_type,
                    target_value = EXCLUDED.target_value,
                    is_available = TRUE;
                """,
                (nom, docker_path, duration_sec, trigger_type, target_value, True, True)
            )

    return base_name, insert_jingle


# ==============================================================================
# HANDLER : FX
# ==============================================================================

def _handle_fx_item(norm_file: str, filename: str, meta: dict, duration_sec: float, allowed_tags: Set[str]):
    click.echo("\n🔊 Étape 3 : Préécoute FX (3s dès le début)...")
    preview_proc = play_preview(norm_file, duration_sec, preview_duration=3.0, start_ratio=0.0)
    if preview_proc:
        click.secho("  ▶ Lecture en cours...", fg="yellow")

    nom_default = os.path.splitext(filename)[0]
    name = click.prompt("  🔊 Nom du FX (identifiant unique)", default=nom_default, type=str).strip()

    click.secho(f"  Types disponibles : {', '.join(FX_EVENT_TYPES)}", fg="yellow")
    event_type = None
    while event_type is None:
        raw_event = click.prompt("  ⚡ Type d'événement (event_type)", default="custom", type=str).strip().lower()
        if raw_event in FX_EVENT_TYPES:
            event_type = raw_event
        else:
            click.secho(f"    ✖ Choix invalide : {', '.join(FX_EVENT_TYPES)}", fg="red")

    stop_preview(preview_proc)

    click.echo()
    click.secho("┌────────────────────────────────────────────────────────────────────┐", fg="yellow")
    click.secho("│               RÉCAPITULATIF FX                                    │", fg="yellow", bold=True)
    click.secho("├────────────────────────────────────────────────────────────────────┤", fg="yellow")
    click.echo(f"│ Nom (unique)    : {name:<49} │")
    click.echo(f"│ Event type      : {event_type:<49} │")
    click.echo(f"│ Durée           : {str(duration_sec)}s"[:68] + " │")
    click.secho("└────────────────────────────────────────────────────────────────────┘", fg="yellow")

    if not click.confirm("\nValider et insérer ce FX dans la base ?", default=True):
        return None

    base_name = sanitize_filename(name)

    def insert_fx(conn, docker_path: str):
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO fx (name, path, duration, event_type)
                VALUES (%s, %s, %s, %s)
                ON CONFLICT (name) DO UPDATE SET
                    path       = EXCLUDED.path,
                    duration   = EXCLUDED.duration,
                    event_type = EXCLUDED.event_type;
                """,
                (name, docker_path, duration_sec, event_type)
            )

    return base_name, insert_fx


# ==============================================================================
# COMMANDE CLI CLICK
# ==============================================================================

def print_banner():
    click.clear()
    click.secho("=" * 70, fg="cyan", bold=True)
    click.secho("   📻 PROJET RADIO - PIPELINE D'INGESTION DU MAÎTRE D'ANTENNE", fg="cyan", bold=True)
    click.secho("=" * 70, fg="cyan", bold=True)
    click.echo()


@click.command()
@click.option(
    "--mode",
    "-m",
    type=click.Choice(["musique", "jingle", "fx"], case_sensitive=False),
    default="musique",
    show_default=True,
    help="Mode d'ingestion : musique (défaut), jingle ou fx.",
)
@click.option(
    "--source-dir",
    "-s",
    default=os.path.join(BASE_DIR, "media", "incoming"),
    help="Dossier contenant les fichiers audio à ingérer.",
)
@click.option(
    "--dest-dir",
    "-d",
    default=None,
    help="Dossier de destination (défaut automatique selon --mode).",
)
@click.option(
    "--quarantine-dir",
    "-q",
    default=os.path.join(BASE_DIR, "media", "quarantine"),
    help="Dossier de mise à l'écart des fichiers corrompus/rejetés.",
)
@click.option(
    "--duplicates-dir",
    default=os.path.join(BASE_DIR, "media", "duplicates"),
    help="Dossier de mise à l'écart des doublons détectés (mode musique).",
)
@click.option(
    "--youtube-url",
    "-y",
    default=None,
    help="URL d'une vidéo ou playlist YouTube à télécharger dans --source-dir avant l'ingestion.",
)
@click.option(
    "--youtube-archive",
    default=os.path.join(BASE_DIR, "media", ".youtube_archive.txt"),
    show_default=True,
    help="Fichier archive yt-dlp pour ignorer les vidéos déjà téléchargées.",
)
@click.option(
    "--youtube-format",
    type=click.Choice(["raw", "mp3", "flac", "wav", "ogg"], case_sensitive=False),
    default="raw",
    show_default=True,
    help="Format de téléchargement yt-dlp ('raw' recommandé pour éviter un double encodage MP3).",
)
@click.option(
    "--youtube-limit",
    type=int,
    default=None,
    help="Nombre maximum de titres à télécharger depuis la playlist YouTube.",
)
def run_pipeline(
    mode: str,
    source_dir: str,
    dest_dir: Optional[str],
    quarantine_dir: str,
    duplicates_dir: str,
    youtube_url: Optional[str],
    youtube_archive: Optional[str],
    youtube_format: str,
    youtube_limit: Optional[int],
):
    """Pipeline d'ingestion du Maître — modes : musique | jingle | fx."""
    print_banner()

    mode = mode.lower()

    if youtube_url:
        pre_conn = get_db_connection()
        known_yt_ids = fetch_known_youtube_ids(pre_conn)
        if pre_conn:
            pre_conn.close()
        if known_yt_ids:
            click.secho(f"  ℹ {len(known_yt_ids)} vidéo(s) YouTube déjà connues en base (ignorées).", fg="cyan")
        try:
            download_youtube_playlist(
                url=youtube_url,
                output_dir=source_dir,
                audio_format=youtube_format.lower(),
                download_archive=youtube_archive,
                playlist_end=youtube_limit,
                skip_video_ids=known_yt_ids,
            )
        except ImportError:
            sys.exit(1)

    dest_map = {
        "musique": os.path.join(BASE_DIR, "media", "music"),
        "jingle": os.path.join(BASE_DIR, "media", "jingles"),
        "fx": os.path.join(BASE_DIR, "media", "fx"),
    }
    docker_map = {
        "musique": "/media/music",
        "jingle": "/media/jingles",
        "fx": "/media/fx",
    }
    if dest_dir is None:
        dest_dir = dest_map[mode]

    click.secho(f"  Mode sélectionné : [{mode.upper()}]", fg="cyan", bold=True)
    click.echo()

    if mode == "musique":
        _run_pipeline(
            mode_name="musique",
            source_dir=source_dir,
            dest_dir=dest_dir,
            quarantine_dir=quarantine_dir,
            docker_dir=docker_map["musique"],
            process_item_fn=_handle_musique_item,
            theme_color="cyan",
            load_tags=True,
            duplicates_dir=duplicates_dir,
            check_duplicates=True,
        )
    elif mode == "jingle":
        _run_pipeline(
            mode_name="jingle",
            source_dir=source_dir,
            dest_dir=dest_dir,
            quarantine_dir=quarantine_dir,
            docker_dir=docker_map["jingle"],
            process_item_fn=_handle_jingle_item,
            theme_color="magenta",
            load_tags=False,
        )
    elif mode == "fx":
        _run_pipeline(
            mode_name="fx",
            source_dir=source_dir,
            dest_dir=dest_dir,
            quarantine_dir=quarantine_dir,
            docker_dir=docker_map["fx"],
            process_item_fn=_handle_fx_item,
            theme_color="yellow",
            load_tags=False,
        )


if __name__ == "__main__":
    run_pipeline()