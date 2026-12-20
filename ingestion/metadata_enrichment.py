"""
Enrichissement des métadonnées musicales via l'API publique MusicBrainz
(rate-limit 1 req/s respecté, timeout généreux, retry automatique et cache mémoire).
"""
import json
import time
from typing import Dict, List, Optional, Set, Tuple
import urllib.error
import urllib.parse
import urllib.request

USER_AGENT = "RADIO-ZERO/1.0 (https://github.com/l323r0/RADIOZERO)"
MIN_REQUEST_INTERVAL = 1.1  # Limite officielle MusicBrainz : 1 req/s

COUNTRY_CODE_MAP: Dict[str, str] = {
    "US": "USA",
    "GB": "UK",
    "FR": "France",
    "IT": "Italie",
    "DE": "Allemagne",
    "JP": "Japon",
    "CA": "Canada",
    "BR": "Brésil",
    "ES": "Espagne",
    "NL": "Pays-Bas",
    "BE": "Belgique",
    "CH": "Suisse",
    "JM": "Jamaïque",
    "NG": "Nigeria",
    "SE": "Suède",
    "AU": "Australie",
}

_ARTIST_CACHE: Dict[str, Optional[str]] = {}
_RECORDING_CACHE: Dict[Tuple[str, str], dict] = {}
_LAST_REQUEST_TS: float = 0.0


def _throttle() -> None:
    global _LAST_REQUEST_TS
    elapsed = time.monotonic() - _LAST_REQUEST_TS
    if elapsed < MIN_REQUEST_INTERVAL:
        time.sleep(MIN_REQUEST_INTERVAL - elapsed)
    _LAST_REQUEST_TS = time.monotonic()


def _get_json(url: str, timeout: float = 8.0, retries: int = 2) -> Optional[dict]:
    """Effectue une requête GET JSON vers MusicBrainz avec throttling et retry."""
    req = urllib.request.Request(
        url,
        headers={"User-Agent": USER_AGENT, "Accept": "application/json"},
    )
    for attempt in range(retries + 1):
        _throttle()
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                if resp.status == 200:
                    return json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            if e.code in (429, 503) and attempt < retries:
                time.sleep(1.5 * (attempt + 1))
                continue
            print(f"  [MusicBrainz] HTTP {e.code} sur {url}")
            return None
        except Exception as e:
            if attempt < retries:
                time.sleep(1.0)
                continue
            print(f"  [MusicBrainz] Indisponible ({e})")
            return None
    return None


def fetch_artist_nationality(artist: str, timeout: float = 8.0) -> Optional[str]:
    clean_artist = (artist or "").strip()
    if not clean_artist or clean_artist.lower() == "inconnu":
        return None

    primary = clean_artist.split(",")[0].split("&")[0].strip()
    cache_key = primary.lower()
    if cache_key in _ARTIST_CACHE:
        return _ARTIST_CACHE[cache_key]

    query = urllib.parse.quote(f'artist:"{primary}"')
    url = f"https://musicbrainz.org/ws/2/artist/?query={query}&fmt=json&limit=1"
    data = _get_json(url, timeout=timeout)

    nationality: Optional[str] = None
    if data and data.get("artists"):
        art = data["artists"][0]
        code = art.get("country")
        if code:
            nationality = COUNTRY_CODE_MAP.get(code.upper(), code.upper())
        elif isinstance(art.get("area"), dict) and art["area"].get("name"):
            nationality = str(art["area"]["name"])

    _ARTIST_CACHE[cache_key] = nationality
    return nationality


def fetch_recording_metadata(
    artist: str,
    title: str,
    allowed_tags: Set[str],
    timeout: float = 8.0,
) -> dict:
    clean_artist = (artist or "").strip()
    clean_title = (title or "").strip()
    if not clean_artist or not clean_title or clean_artist.lower() == "inconnu":
        return {"year": None, "tags": []}

    primary_artist = clean_artist.split(",")[0].split("&")[0].strip()
    cache_key = (primary_artist.lower(), clean_title.lower())
    if cache_key in _RECORDING_CACHE:
        return _RECORDING_CACHE[cache_key]

    query = urllib.parse.quote(f'artist:"{primary_artist}" AND recording:"{clean_title}"')
    url = f"https://musicbrainz.org/ws/2/recording/?query={query}&fmt=json&limit=3"
    data = _get_json(url, timeout=timeout)

    year: Optional[int] = None
    matched_tags: List[str] = []

    if data and data.get("recordings"):
        rec = data["recordings"][0]
        rel_date = str(rec.get("first-release-date") or "").strip()
        if len(rel_date) >= 4 and rel_date[:4].isdigit():
            y = int(rel_date[:4])
            if 1900 <= y <= 2030:
                year = y

        raw_tags = rec.get("tags") or []
        sorted_tags = sorted(raw_tags, key=lambda t: t.get("count", 0), reverse=True)
        for t in sorted_tags:
            name = str(t.get("name") or "").strip().lower()
            if name in allowed_tags and name not in matched_tags:
                matched_tags.append(name)
            if len(matched_tags) >= 3:
                break

    res = {"year": year, "tags": matched_tags}
    _RECORDING_CACHE[cache_key] = res
    return res


def enrich_track_metadata(artist: str, title: str, allowed_tags: Set[str]) -> dict:
    nationality = fetch_artist_nationality(artist)
    rec = fetch_recording_metadata(artist, title, allowed_tags)
    return {
        "nationality": nationality,
        "year": rec.get("year"),
        "tags": rec.get("tags", []),
    }