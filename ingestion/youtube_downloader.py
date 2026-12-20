#!/usr/bin/env python3
"""
=============================================================================
PROJET RADIO - MODULE DE TÉLÉCHARGEMENT DE PLAYLISTS / VIDÉOS YOUTUBE
=============================================================================
Télécharge l'audio d'une vidéo ou playlist YouTube via yt-dlp, nettoie les
métadonnées (Artiste - Titre), écrit les tags ID3 et dépose des fichiers MP3
nommés proprement dans le dossier d'entrée du pipeline (media/incoming).
=============================================================================
"""
import json
import os
import re
import shutil
import sys
import tempfile
from typing import Any, Dict, Iterator, List, Optional, Set, Tuple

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


def _write_source_sidecar(file_path: str, video_id: str) -> None:
    """Enregistre l'ID YouTube dans un fichier compagnon consommé par ingest.py."""
    sidecar_path = f"{file_path}.source.json"
    with open(sidecar_path, "w", encoding="utf-8") as f:
        json.dump({"source_type": "youtube", "source_id": video_id}, f)


def download_youtube_playlist(
    url: str,
    output_dir: str,
    audio_format: str = "mp3",
    audio_quality: str = "320",
    download_archive: Optional[str] = None,
    playlist_end: Optional[int] = None,
    quiet: bool = False,
    skip_video_ids: Optional[Set[str]] = None,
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
    click.secho(f"  • Destination : {output_dir}", fg="cyan")
    if playlist_end:
        click.secho(f"  • Limite      : {playlist_end} titre(s) max", fg="cyan")
    if download_archive:
        click.secho(f"  • Archive     : {download_archive}", fg="cyan")
    click.secho("=" * 70, fg="cyan", bold=True)

    downloaded_files: List[str] = []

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

        ydl_opts: Dict[str, Any] = {
            "format": "bestaudio/best",
            "outtmpl": out_template,
            "concurrent_fragment_downloads": 4,
            "postprocessors": postprocessors,
            "ignoreerrors": True,
            "noplaylist": False,
            "quiet": quiet,
            "remote_components": ["ejs:github"]
        }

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
                    return []

                for entry in _iter_entries(info):
                    video_id = entry.get("id")
                    if skip_video_ids and video_id in skip_video_ids:
                        continue
                    tmp_file = _find_downloaded_file(tmp_dir, video_id, audio_format)
                    if not tmp_file:
                        # Peut arriver si la vidéo était déjà dans download_archive ou indisponible
                        continue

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
                    if video_id:
                        _write_source_sidecar(final_path, str(video_id))
                    downloaded_files.append(final_path)
                    click.secho(f"  ✔ Téléchargé & préparé : {os.path.basename(final_path)}", fg="green")

        except Exception as e:
            click.secho(f"✖ Erreur lors du téléchargement YouTube : {e}", fg="red")

    click.secho(f"✔ Téléchargement terminé : {len(downloaded_files)} fichier(s) extrait(s).\n", fg="green", bold=True)
    return downloaded_files


@click.command()
@click.argument("url")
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
    type=click.Choice(["mp3", "flac", "wav", "ogg", "raw"], case_sensitive=False),
    default="mp3",
    show_default=True,
    help="Format audio cible ('raw' = flux natif sans ré-encodage FFmpeg, plus rapide).",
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
    default=None,
    help="Fichier archive yt-dlp pour ignorer les vidéos déjà téléchargées.",
)
@click.option(
    "--limit",
    "-l",
    "playlist_end",
    type=int,
    default=None,
    help="Nombre maximum de vidéos à télécharger dans la playlist.",
)
def main(
    url: str,
    output_dir: str,
    audio_format: str,
    audio_quality: str,
    download_archive: Optional[str],
    playlist_end: Optional[int],
):
    """Télécharge une vidéo ou une playlist YouTube en audio pour le pipeline RADIO."""
    download_youtube_playlist(
        url=url,
        output_dir=output_dir,
        audio_format=audio_format.lower(),
        audio_quality=audio_quality,
        download_archive=download_archive,
        playlist_end=playlist_end,
    )


if __name__ == "__main__":
    main()
