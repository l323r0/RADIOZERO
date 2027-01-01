#!/usr/bin/env python3
"""
=============================================================================
PROJET RADIO - MODULE DE TÉLÉCHARGEMENT DE PLAYLISTS / VIDÉOS YOUTUBE
=============================================================================
Télécharge l'audio d'une vidéo, d'une playlist ou d'un lot d'URLs YouTube
via yt-dlp, nettoie les métadonnées (Artiste - Titre), écrit les tags ID3 /
sidecar .source.json et dépose les fichiers dans media/incoming.
=============================================================================
"""

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from typing import Any, Dict, Iterator, List, Optional, Set, Tuple
from urllib.parse import parse_qs, urlparse

import click

try:
    import yt_dlp
    HAS_YTDLP = True
except ImportError:
    yt_dlp = None
    HAS_YTDLP = False

try:
    import mutagen  # noqa: F401
    from mutagen.easyid3 import EasyID3
    from mutagen.mp3 import MP3
    HAS_MUTAGEN = True
except ImportError:
    mutagen = None
    EasyID3 = None
    MP3 = None
    HAS_MUTAGEN = False

CURRENT_DIR = os.path.dirname(os.path.abspath(__file__))
BASE_DIR = os.path.dirname(CURRENT_DIR)
for path in [CURRENT_DIR, BASE_DIR]:
    if path not in sys.path:
        sys.path.insert(0, path)

try:
    from ingestion.audio_processing import safe_move, sanitize_filename
except ImportError:
    from audio_processing import safe_move, sanitize_filename

DEFAULT_ARCHIVE_PATH = os.path.join(BASE_DIR, "media", ".youtube_archive.txt")
DEFAULT_FAILED_LOG_PATH = os.path.join(BASE_DIR, "media", ".youtube_failed_urls.txt")

YOUTUBE_NOISE_PATTERNS = [
    r"[\(\[\{]\s*(?:official\s+music\s+video|official\s+video|official\s+audio|lyric\s+video|lyrics\s+video|video\s+officiel|clip\s+officiel|audio\s+officiel|hd|4k|hq|remastered|out\s+now)\s*[\)\]\}]",
    r"[\(\[\{]\s*(?:lyrics?|audio|official|topic|mv)\s*[\)\]\}]",
    r"\b(?:official\s+video|official\s+audio|clip\s+officiel|lyric\s+video)\b",
]


def clean_youtube_title(title: str) -> str:
    """Nettoie le titre d'une vidéo YouTube en retirant les mentions parasites."""
    cleaned = title
    for pattern in YOUTUBE_NOISE_PATTERNS:
        cleaned = re.sub(pattern, "", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"\s+", " ", cleaned).strip(" -_")
    return cleaned if cleaned else title


def parse_artist_title(raw_title: str, uploader: Optional[str] = None) -> Tuple[str, str]:
    """Extrait le duo (Artiste, Titre) à partir du titre YouTube ou du nom de l'uploader."""
    clean_t = clean_youtube_title(raw_title)
    separators = [" - ", " – ", " — ", " : "]
    for sep in separators:
        if sep in clean_t:
            parts = clean_t.split(sep, 1)
            artist = parts[0].strip()
            title = parts[1].strip()
            if artist and title:
                return artist, title

    artist = "Inconnu"
    if uploader:
        clean_uploader = re.sub(r"\s*-?\s*Topic$", "", uploader, flags=re.IGNORECASE).strip()
        clean_uploader = re.sub(r"VEVO$", "", clean_uploader, flags=re.IGNORECASE).strip()
        if clean_uploader and clean_uploader.lower() not in ["youtube", "unknown"]:
            artist = clean_uploader
    return artist, clean_t


def _extract_entry_metadata(entry: Dict[str, Any]) -> Tuple[str, str, Optional[int]]:
    """Détermine (artiste, titre, annee) à partir d'une entrée yt-dlp."""
    track = entry.get("track")
    artist_meta = entry.get("artist")
    if artist_meta and track:
        artist = str(artist_meta).strip()
        title = clean_youtube_title(str(track).strip())
    else:
        raw_title = entry.get("title") or "Titre Inconnu"
        uploader = entry.get("uploader") or entry.get("channel") or artist_meta
        artist, title = parse_artist_title(str(raw_title), uploader)

    release_year = entry.get("release_year")
    year: Optional[int] = None
    if isinstance(release_year, int) and 1900 <= release_year <= 2030:
        year = release_year
    return artist, title, year


def update_audio_id3_tags(
    file_path: str,
    artist: str,
    title: str,
    year: Optional[int] = None,
) -> None:
    """Met à jour les tags ID3 (Artiste / Titre / Année) d'un fichier audio MP3."""
    if not HAS_MUTAGEN or not file_path.lower().endswith(".mp3"):
        return
    try:
        try:
            audio = EasyID3(file_path)
        except Exception:
            audio_raw = MP3(file_path)
            audio_raw.add_tags()
            audio_raw.save()
            audio = EasyID3(file_path)
        audio["title"] = [title]
        audio["artist"] = [artist]
        if year is not None:
            audio["date"] = [str(year)]
        audio.save()
    except Exception as e:
        click.secho(f"  [!] Tags ID3 non écrits pour {os.path.basename(file_path)}: {e}", fg="yellow")


def _iter_entries(info: Dict[str, Any]) -> Iterator[Dict[str, Any]]:
    """Itère récursivement sur les entrées vidéo d'un résultat yt-dlp (vidéo ou playlist)."""
    if "entries" in info and info["entries"] is not None:
        for entry in info["entries"]:
            if not entry:
                continue
            if "entries" in entry:
                yield from _iter_entries(entry)
            else:
                yield entry
    else:
        yield info


def _resolve_unique_path(output_dir: str, base_name: str, audio_format: str) -> str:
    """Retourne un chemin de destination sans écraser un fichier déjà présent."""
    candidate = os.path.join(output_dir, f"{base_name}.{audio_format}")
    counter = 1
    while os.path.exists(candidate):
        candidate = os.path.join(output_dir, f"{base_name}_{counter}.{audio_format}")
        counter += 1
    return candidate


def _find_downloaded_file(tmp_dir: str, video_id: Optional[str], audio_format: str) -> Optional[str]:
    """Localise de façon déterministe le fichier extrait pour un ID vidéo donné."""
    if not video_id:
        return None
    if audio_format != "raw":
        expected = os.path.join(tmp_dir, f"{video_id}.{audio_format}")
        if os.path.exists(expected):
            return expected
    for f in os.listdir(tmp_dir):
        if f.startswith(f"{video_id}."):
            return os.path.join(tmp_dir, f)
    return None


def _write_source_sidecar(
    file_path: str,
    video_id: str,
    artist: Optional[str] = None,
    title: Optional[str] = None,
    year: Optional[int] = None,
) -> None:
    """Enregistre l'ID YouTube et les métadonnées nettoyées dans un fichier compagnon."""
    sidecar_path = f"{file_path}.source.json"
    payload: Dict[str, Any] = {"source_type": "youtube", "source_id": video_id}
    if artist:
        payload["artist"] = artist
    if title:
        payload["title"] = title
    if year is not None:
        payload["year"] = year
    with open(sidecar_path, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False)


def _load_batch_urls(batch_file: str) -> List[str]:
    """Charge une liste d'URLs depuis un fichier texte (ignore vides et # commentaires)."""
    urls: List[str] = []
    with open(batch_file, "r", encoding="utf-8") as f:
        for line in f:
            raw = line.strip()
            if not raw or raw.startswith("#"):
                continue
            urls.append(raw)
    return urls


def _log_failed_url(failed_log: str, url: str, reason: str) -> None:
    """Journalise une URL en échec pour reprise ultérieure."""
    try:
        log_dir = os.path.dirname(os.path.abspath(failed_log))
        if log_dir:
            os.makedirs(log_dir, exist_ok=True)
        ts = time.strftime("%Y-%m-%d %H:%M:%S")
        with open(failed_log, "a", encoding="utf-8") as f:
            f.write(f"[{ts}] {url} -> {reason}\n")
    except Exception:
        pass


def download_youtube_playlist(
    url: str,
    output_dir: str,
    audio_format: str = "mp3",
    audio_quality: str = "320",
    download_archive: Optional[str] = None,
    playlist_end: Optional[int] = None,
    quiet: bool = False,
    skip_video_ids: Optional[Set[str]] = None,
    sleep_interval: Optional[int] = 1,
    max_sleep_interval: Optional[int] = 3,
    failed_log: Optional[str] = None,
) -> List[str]:
    """
    Télécharge le flux audio d'une vidéo ou playlist YouTube vers output_dir.
    Utilise un dossier temporaire et l'ID vidéo pour associer exactement chaque
    fichier audio à ses métadonnées avant renommage.
    """
    if not HAS_YTDLP:
        click.secho("✖ Erreur : yt-dlp n'est pas installé. (pip install yt-dlp)", fg="red", bold=True)
        raise ImportError("yt-dlp requis pour le téléchargement YouTube.")

    os.makedirs(output_dir, exist_ok=True)

    click.secho("=" * 70, fg="cyan", bold=True)
    click.secho("📥 TÉLÉCHARGEMENT YOUTUBE AUDIO VIA YT-DLP", fg="cyan", bold=True)
    click.secho(f"  • URL source  : {url}", fg="cyan")
    click.secho(f"  • Format      : {audio_format}", fg="cyan")
    click.secho(f"  • Destination : {output_dir}", fg="cyan")
    if playlist_end:
        click.secho(f"  • Limite      : {playlist_end} titre(s) max", fg="cyan")
    if download_archive:
        click.secho(f"  • Archive     : {download_archive}", fg="cyan")
    click.secho("=" * 70, fg="cyan", bold=True)

    downloaded_files: List[str] = []
    finalized_ids: Set[str] = set()

    def _finalize_entry(entry: Dict[str, Any], tmp_dir: str, explicit_path: Optional[str] = None) -> None:
        video_id = entry.get("id")
        if not video_id or video_id in finalized_ids:
            return
        if skip_video_ids and video_id in skip_video_ids:
            return
        tmp_file = explicit_path if (explicit_path and os.path.exists(explicit_path)) else _find_downloaded_file(tmp_dir, video_id, audio_format)
        if not tmp_file:
            return

        artist, title, year = _extract_entry_metadata(entry)
        safe_artist = sanitize_filename(artist)
        safe_title = sanitize_filename(title)

        if safe_artist and safe_title:
            base_name = f"{safe_artist}_{safe_title}"
        elif safe_title:
            base_name = safe_title
        else:
            base_name = sanitize_filename(video_id or "youtube_track") or "youtube_track"

        actual_ext = os.path.splitext(tmp_file)[1].lstrip(".") or audio_format
        final_path = _resolve_unique_path(output_dir, base_name, actual_ext)
        safe_move(tmp_file, final_path)
        update_audio_id3_tags(final_path, artist, title, year=year)
        _write_source_sidecar(final_path, str(video_id), artist=artist, title=title, year=year)
        finalized_ids.add(str(video_id))
        downloaded_files.append(final_path)
        click.secho(f"  ✔ Téléchargé & préparé : {os.path.basename(final_path)}", fg="green")

    with tempfile.TemporaryDirectory(prefix="radio_yt_") as tmp_dir:
        out_template = os.path.join(tmp_dir, "%(id)s.%(ext)s")

        postprocessors = []
        if audio_format != "raw":
            postprocessors.append({
                "key": "FFmpegExtractAudio",
                "preferredcodec": audio_format,
                "preferredquality": audio_quality,
            })
            postprocessors.append({
                "key": "FFmpegMetadata",
                "add_metadata": True,
            })

        def _on_postprocessor(d: Dict[str, Any]) -> None:
            if d.get("status") != "finished":
                return
            info_dict = d.get("info_dict") or {}
            pp_name = d.get("postprocessor")
            # Pour les formats ré-encodés, attendre la fin de FFmpegMetadata
            if audio_format != "raw" and pp_name != "FFmpegMetadata":
                return
            filepath = info_dict.get("filepath") or info_dict.get("_filename")
            if info_dict.get("id") and filepath:
                _finalize_entry(info_dict, tmp_dir, explicit_path=filepath)

        def _on_progress(d: Dict[str, Any]) -> None:
            # En mode raw sans post-processeur, déplacer immédiatement après téléchargement
            if audio_format == "raw" and d.get("status") == "finished":
                info_dict = d.get("info_dict") or {}
                filepath = d.get("filename")
                if info_dict.get("id") and filepath:
                    _finalize_entry(info_dict, tmp_dir, explicit_path=filepath)

        ydl_opts: Dict[str, Any] = {
            "format": "bestaudio/best",
            "outtmpl": out_template,
            "concurrent_fragment_downloads": 4,
            "postprocessors": postprocessors,
            "postprocessor_hooks": [_on_postprocessor],
            "progress_hooks": [_on_progress],
            "ignoreerrors": True,
            "noplaylist": False,
            "quiet": quiet,
            "remote_components": ["ejs:github"],
        }

        if sleep_interval and sleep_interval > 0:
            ydl_opts["sleep_interval"] = sleep_interval
            ydl_opts["max_sleep_interval"] = max(sleep_interval, max_sleep_interval or sleep_interval)

        if download_archive:
            archive_dir = os.path.dirname(os.path.abspath(download_archive))
            if archive_dir:
                os.makedirs(archive_dir, exist_ok=True)
            ydl_opts["download_archive"] = download_archive

        if playlist_end is not None and playlist_end > 0:
            ydl_opts["playlistend"] = playlist_end

        if skip_video_ids:
            def _skip_known_filter(info_dict, *, incomplete=False):
                vid = info_dict.get("id")
                if vid and vid in skip_video_ids:
                    return f"Vidéo {vid} déjà présente en base"
                return None

            ydl_opts["match_filter"] = _skip_known_filter

        try:
            with yt_dlp.YoutubeDL(ydl_opts) as ydl:
                info = ydl.extract_info(url, download=True)
                if not info:
                    click.secho("✖ Aucune donnée extraite depuis YouTube.", fg="red")
                    if failed_log:
                        _log_failed_url(failed_log, url, "Aucune donnée extraite")
                    return downloaded_files

                # Filet de sécurité (et compatibilité avec les mocks de test sans hooks)
                for entry in _iter_entries(info):
                    _finalize_entry(entry, tmp_dir)

        except Exception as e:
            click.secho(f"✖ Erreur lors du téléchargement YouTube : {e}", fg="red")
            if failed_log:
                _log_failed_url(failed_log, url, str(e))

    click.secho(f"✔ Téléchargement terminé : {len(downloaded_files)} fichier(s) extrait(s).\n", fg="green", bold=True)
    return downloaded_files


def _extract_youtube_video_id(raw_url: str) -> Optional[str]:
    """Retourne l'ID vidéo YouTube (11 car.) s'il s'agit d'une vidéo unique sans playlist."""
    try:
        parsed = urlparse(str(raw_url or "").strip())
    except Exception:
        return None
    host = (parsed.hostname or "").lower()
    if host not in {
        "youtube.com", "www.youtube.com", "m.youtube.com",
        "music.youtube.com", "youtu.be", "www.youtu.be",
    }:
        return None
    query = parse_qs(parsed.query)
    if "list" in query:
        return None
    vid = ""
    parts = [p for p in parsed.path.split("/") if p]
    if host in ("youtu.be", "www.youtu.be"):
        vid = parts[0] if parts else ""
    elif parsed.path == "/watch":
        vid = (query.get("v") or [""])[0]
    elif len(parts) >= 2 and parts[0] in ("shorts", "embed", "live"):
        vid = parts[1]
    return vid if re.fullmatch(r"[A-Za-z0-9_-]{11}", vid) else None


def _fetch_known_youtube_ids_from_db() -> Set[str]:
    """Charge les source_id YouTube déjà présents dans PostgreSQL (repli silencieux si inaccessible)."""
    try:
        import psycopg2
    except ImportError:
        return set()
    try:
        conn = psycopg2.connect(
            host=os.getenv("POSTGRES_HOST", "localhost"),
            port=os.getenv("POSTGRES_PORT", "5432"),
            dbname=os.getenv("POSTGRES_DB", "radio_db"),
            user=os.getenv("POSTGRES_USER", "radio_user"),
            password=os.getenv("POSTGRES_PASSWORD", "change_this_secret_postgres_password"),
            connect_timeout=3,
        )
        try:
            with conn.cursor() as cur:
                cur.execute("SELECT source_id FROM tracks WHERE source_type = 'youtube' AND source_id IS NOT NULL;")
                return {str(row[0]).strip() for row in cur.fetchall() if row and row[0]}
        finally:
            conn.close()
    except Exception:
        return set()


def _fetch_approved_suggestions_from_pi(pi_host: str, pi_dir: str) -> List[tuple[int, str, str]]:
    """Récupère les propositions 'approved' (id, url, tags) depuis PostgreSQL sur le Pi."""
    sql = (
        "SELECT id, youtube_url, COALESCE(tags, '') "
        "FROM track_suggestions WHERE status = 'approved' ORDER BY created_at ASC;"
    )
    remote_cmd = (
        f"cd {pi_dir} && docker compose exec -T postgres "
        f"psql -U radio_user -d radio_db -At -F '|' -c \"{sql}\""
    )
    cmd = ["bash", "-lc", remote_cmd] if pi_host == "local" else ["ssh", pi_host, remote_cmd]
    try:
        out = subprocess.check_output(cmd, text=True, timeout=20)
    except Exception as err:
        click.secho(f"⚠ Impossible de lire les propositions sur {pi_host} : {err}", fg="yellow")
        return []

    rows: List[tuple[int, str, str]] = []
    for line in out.splitlines():
        line = line.strip()
        if not line or "|" not in line:
            continue
        parts = line.split("|", 2)
        if len(parts) == 3 and parts[0].isdigit() and parts[1].strip():
            rows.append((int(parts[0]), parts[1].strip(), parts[2].strip()))
    return rows


def _delete_approved_suggestions_on_pi(ids: List[int], pi_host: str, pi_dir: str) -> None:
    """Supprime du Pi les propositions 'approved' déjà récupérées."""
    if not ids:
        return
    id_list = ",".join(str(int(i)) for i in ids)
    remote_cmd = (
        f"cd {pi_dir} && docker compose exec -T postgres "
        f"psql -U radio_user -d radio_db -c \"DELETE FROM track_suggestions WHERE id IN ({id_list});\""
    )
    cmd = ["bash", "-lc", remote_cmd] if pi_host == "local" else ["ssh", pi_host, remote_cmd]
    try:
        subprocess.run(cmd, check=True, timeout=20)
        click.secho(f"✔ {len(ids)} proposition(s) nettoyée(s) sur {pi_host}.", fg="green")
    except Exception as err:
        click.secho(f"⚠ Nettoyage des propositions sur {pi_host} échoué : {err}", fg="yellow")


@click.command()
@click.argument("url", required=False, default=None)
@click.option(
    "--batch-file",
    "-b",
    type=click.Path(exists=True, dir_okay=False, readable=True),
    default=None,
    help="Fichier texte contenant une URL (vidéo ou playlist) par ligne (# pour commenter).",
)
@click.option(
    "--output-dir",
    "-o",
    default=os.path.join(BASE_DIR, "media", "incoming"),
    show_default=True,
    help="Dossier de destination des fichiers audio extraits.",
)
@click.option(
    "--format",
    "-f",
    "audio_format",
    type=click.Choice(["raw", "mp3", "flac", "wav", "ogg"], case_sensitive=False),
    default="raw",
    show_default=True,
    help="Format audio cible ('raw' recommandé pour éviter le double ré-encodage MP3).",
)
@click.option(
    "--quality",
    "-q",
    "audio_quality",
    default="320",
    show_default=True,
    help="Qualité audio (kbps pour MP3, ex: 320).",
)
@click.option(
    "--archive",
    "-a",
    "download_archive",
    default=DEFAULT_ARCHIVE_PATH,
    show_default=True,
    help="Fichier archive yt-dlp pour ignorer les vidéos déjà téléchargées.",
)
@click.option(
    "--limit",
    "-l",
    "playlist_end",
    type=int,
    default=None,
    help="Nombre maximum de vidéos à télécharger par playlist.",
)
@click.option(
    "--sleep-interval",
    type=int,
    default=1,
    show_default=True,
    help="Pause minimale en secondes entre deux téléchargements (0 pour désactiver).",
)
@click.option(
    "--max-sleep-interval",
    type=int,
    default=3,
    show_default=True,
    help="Pause maximale en secondes entre deux téléchargements.",
)
@click.option(
    "--failed-log",
    default=DEFAULT_FAILED_LOG_PATH,
    show_default=True,
    help="Fichier de journalisation des URLs en échec (utile en mode --batch-file).",
)
@click.option(
    "--include-approved",
    is_flag=True,
    help="Récupère aussi les propositions YouTube 'approved' depuis le Raspberry Pi.",
)
@click.option(
    "--clear-approved",
    is_flag=True,
    help="Supprime du Pi les propositions 'approved' récupérées après téléchargement.",
)
@click.option(
    "--pi-host",
    default="irigate-cits-rpi@100.91.136.62",
    show_default=True,
    help="Hôte SSH du Raspberry Pi ('local' pour exécuter sur le Pi).",
)
@click.option(
    "--pi-dir",
    default="/home/irigate-cits-rpi/radio",
    show_default=True,
    help="Répertoire du projet sur le Raspberry Pi.",
)
def main(
    url: Optional[str],
    batch_file: Optional[str],
    output_dir: str,
    audio_format: str,
    audio_quality: str,
    download_archive: Optional[str],
    playlist_end: Optional[int],
    sleep_interval: int,
    max_sleep_interval: int,
    failed_log: Optional[str],
    include_approved: bool,
    clear_approved: bool,
    pi_host: str,
    pi_dir: str,
):
    """Télécharge une vidéo, une playlist ou un lot d'URLs YouTube pour le pipeline RADIO."""
    urls: List[str] = []
    if url:
        urls.append(url.strip())
    if batch_file:
        urls.extend(_load_batch_urls(batch_file))

    approved_ids_by_url: Dict[str, List[int]] = {}
    if include_approved:
        approved_rows = _fetch_approved_suggestions_from_pi(pi_host, pi_dir)
        if approved_rows:
            click.secho(f"ℹ {len(approved_rows)} proposition(s) 'approved' récupérée(s) depuis {pi_host} :", fg="cyan")
            seen_urls = set(urls)
            for sid, surl, stags in approved_rows:
                approved_ids_by_url.setdefault(surl, []).append(sid)
                tag_note = f" (tags suggérés: {stags})" if stags else ""
                click.secho(f"  • #{sid} {surl}{tag_note}", fg="cyan")
                if surl not in seen_urls:
                    urls.append(surl)
                    seen_urls.add(surl)
        else:
            click.secho("ℹ Aucune proposition 'approved' en attente sur le Pi.", fg="cyan")

    if not urls:
        raise click.UsageError("Fournir une URL, --batch-file urls.txt ou --include-approved.")

    known_ids = _fetch_known_youtube_ids_from_db()
    if known_ids:
        click.secho(f"ℹ {len(known_ids)} vidéo(s) YouTube déjà en base seront ignorées.", fg="cyan")

    total_downloaded = 0
    skipped_db = 0
    succeeded_approved_ids: List[int] = []
    for idx, target_url in enumerate(urls, start=1):
        vid = _extract_youtube_video_id(target_url)
        if vid and vid in known_ids:
            skipped_db += 1
            if target_url in approved_ids_by_url:
                succeeded_approved_ids.extend(approved_ids_by_url[target_url])
            click.secho(f"⏭ [{idx}/{len(urls)}] Déjà en base (id={vid}), ignoré.", fg="yellow")
            continue
        if len(urls) > 1:
            click.secho(f"\n▶ [Lot {idx}/{len(urls)}] {target_url}", fg="yellow", bold=True)
        files = download_youtube_playlist(
            url=target_url,
            output_dir=output_dir,
            audio_format=audio_format.lower(),
            audio_quality=audio_quality,
            download_archive=download_archive,
            playlist_end=playlist_end,
            skip_video_ids=known_ids or None,
            sleep_interval=sleep_interval,
            max_sleep_interval=max_sleep_interval,
            failed_log=failed_log,
        )
        total_downloaded += len(files)
        if files and target_url in approved_ids_by_url:
            succeeded_approved_ids.extend(approved_ids_by_url[target_url])

    if len(urls) > 1:
        click.secho("=" * 70, fg="green", bold=True)
        click.secho(
            f"✔ Lot terminé : {total_downloaded} fichier(s) téléchargé(s), {skipped_db} ignoré(s) car déjà en base, sur {len(urls)} URL(s).",
            fg="green",
            bold=True,
        )
        click.secho("=" * 70, fg="green", bold=True)

    if clear_approved and succeeded_approved_ids:
        _delete_approved_suggestions_on_pi(succeeded_approved_ids, pi_host, pi_dir)


if __name__ == "__main__":
    main()