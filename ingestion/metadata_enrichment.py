"""Enrichissement des métadonnées musicales via l'API publique MusicBrainz
(rate-limit 1 req/s respecté, thread-safe, retry automatique, cache disque JSON,
nettoyage des titres, alias de tags et fallback release-group)."""

import json
import os
import re
import threading
import time
from typing import Dict, List, Optional, Set, Tuple
import urllib.error
import urllib.parse
import urllib.request

USER_AGENT = "RADIO-ZERO/1.0 (https://github.com/l323r0/RADIOZERO)"
MIN_REQUEST_INTERVAL = 1.1  # Limite officielle MusicBrainz : 1 req/s

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEFAULT_CACHE_PATH = os.getenv(
    "MUSICBRAINZ_CACHE_PATH",
    os.path.join(BASE_DIR, "media", ".musicbrainz_cache.json"),
)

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
    "NZ": "Nouvelle-Zélande",
    "IE": "Irlande",
    "PT": "Portugal",
    "NO": "Norvège",
    "DK": "Danemark",
    "FI": "Finlande",
    "IS": "Islande",
    "AT": "Autriche",
    "PL": "Pologne",
    "CZ": "Tchéquie",
    "RU": "Russie",
    "UA": "Ukraine",
    "GR": "Grèce",
    "TR": "Turquie",
    "IL": "Israël",
    "KR": "Corée du Sud",
    "CN": "Chine",
    "IN": "Inde",
    "DZ": "Algérie",
    "MA": "Maroc",
    "TN": "Tunisie",
    "SN": "Sénégal",
    "CI": "Côte d'Ivoire",
    "ML": "Mali",
    "GH": "Ghana",
    "CM": "Cameroun",
    "CD": "Congo",
    "CG": "Congo",
    "ZA": "Afrique du Sud",
    "ET": "Éthiopie",
    "MX": "Mexique",
    "CO": "Colombie",
    "AR": "Argentine",
    "CL": "Chili",
    "PR": "Porto Rico",
    "CU": "Cuba",
    "HT": "Haïti",
    "TT": "Trinité-et-Tobago",
}

# Mapping de synonymes MusicBrainz -> tags canoniques autorisés (CANONICAL_TAGS).
# Remarque : "soul" est volontairement laissé hors mapping pour rester compatible
# avec test_musicbrainz_enrichment_mocked (ajouter "soul": "funk" si souhaité).
TAG_ALIASES: Dict[str, str] = {
    "hip hop": "rap",
    "hip-hop": "rap",
    "hiphop": "rap",
    "french hip hop": "rap",
    "french rap": "rap",
    "rap francais": "rap",
    "rap français": "rap",
    "trap": "rap",
    "boom bap": "sample",
    "g funk": "g-funk",
    "gfunk": "g-funk",
    "west coast hip hop": "g-funk",
    "afrobeat": "afro",
    "afrobeats": "afro",
    "afropop": "afro",
    "amapiano": "afro",
    "drum and bass": "dnb",
    "drum & bass": "dnb",
    "drum'n'bass": "dnb",
    "d&b": "dnb",
    "jungle": "dnb",
    "liquid funk": "dnb",
    "deep house": "house",
    "tech house": "house",
    "french house": "house",
    "garage house": "house",
    "acid house": "house",
    "microhouse": "house",
    "uk garage": "house",
    "minimal techno": "techno",
    "acid techno": "techno",
    "detroit techno": "techno",
    "dub techno": "techno",
    "hard techno": "techno",
    "nu disco": "disco",
    "nu-disco": "disco",
    "italo-disco": "disco",
    "italo disco": "disco",
    "boogie": "funk",
    "electro-funk": "funk",
    "electro funk": "funk",
    "p-funk": "funk",
    "jazz-funk": "funk",
    "nu jazz": "jazz",
    "nu-jazz": "jazz",
    "smooth jazz": "jazz",
    "bebop": "jazz",
    "acid jazz": "jazz",
    "jazz fusion": "fusion",
    "indie rock": "rock",
    "alternative rock": "rock",
    "alt rock": "rock",
    "classic rock": "rock",
    "hard rock": "rock",
    "post-rock": "rock",
    "punk rock": "rock",
    "garage rock": "rock",
    "psychedelic rock": "rock",
    "roots reggae": "reggae",
    "dub": "reggae",
    "dancehall": "reggae",
    "ska": "reggae",
    "indie pop": "pop",
    "synthpop": "pop",
    "synth-pop": "pop",
    "electropop": "pop",
    "french pop": "pop",
    "dream pop": "pop",
    "city pop": "pop",
    "hyper-pop": "hyperpop",
    "breakbeats": "breakbeat",
    "big beat": "breakbeat",
    "broken beat": "breakbeat",
    "unplugged": "acoustic",
    "acoustic guitar": "acoustic",
    "type beat": "typebeat",
    "four on the floor": "fouronthefloor",
    "4-on-the-floor": "fouronthefloor",
    "4x4": "fouronthefloor",
}

_NOISE_SUFFIX_PATTERNS = [
    r"\s*[\(\[]\s*(?:feat\.?|ft\.?|featuring|with|prod\.?\s*by)\b[^\)\]]*[\)\]]",
    r"\s*[\(\[]\s*(?:official|radio\s+edit|original\s+mix|extended\s+mix|club\s+mix|(?:\d{4}\s+)?remaster(?:ed)?(?:\s+\d{4})?|live|acoustic|audio|video|clip|hd|4k|hq|explicit|clean|bonus\s+track|version)[^\)\]]*[\)\]]",
    r"\s+(?:feat\.?|ft\.?|featuring)\s+.+$",
    r"\s*-\s*(?:\d{4}\s+)?remaster(?:ed)?(?:\s+version)?$",
]

_ARTIST_CACHE: Dict[str, Optional[str]] = {}
_RECORDING_CACHE: Dict[Tuple[str, str], dict] = {}
_CACHE_LOADED = False
_CACHE_ENABLED = True
_LAST_REQUEST_TS: float = 0.0
_LOCK = threading.RLock()


def _load_disk_cache() -> None:
    """Charge le cache JSON persistant s'il existe (une seule fois par processus)."""
    global _CACHE_LOADED
    if _CACHE_LOADED or not _CACHE_ENABLED:
        return
    with _LOCK:
        if _CACHE_LOADED:
            return
        _CACHE_LOADED = True
        if not os.path.exists(DEFAULT_CACHE_PATH):
            return
        try:
            with open(DEFAULT_CACHE_PATH, "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, dict):
                artists = data.get("artists") or {}
                for k, v in artists.items():
                    if k not in _ARTIST_CACHE:
                        _ARTIST_CACHE[k] = v
                recordings = data.get("recordings") or {}
                for k, v in recordings.items():
                    if "|||" in k and isinstance(v, dict):
                        a_k, t_k = k.split("|||", 1)
                        pair = (a_k, t_k)
                        if pair not in _RECORDING_CACHE:
                            _RECORDING_CACHE[pair] = v
        except Exception:
            pass


def _save_disk_cache() -> None:
    """Sauvegarde le cache sur disque de manière atomique."""
    if not _CACHE_ENABLED:
        return
    with _LOCK:
        try:
            cache_dir = os.path.dirname(os.path.abspath(DEFAULT_CACHE_PATH))
            if cache_dir:
                os.makedirs(cache_dir, exist_ok=True)
            payload = {
                "artists": _ARTIST_CACHE,
                "recordings": {
                    f"{k[0]}|||{k[1]}": v for k, v in _RECORDING_CACHE.items()
                },
            }
            tmp_path = f"{DEFAULT_CACHE_PATH}.tmp"
            with open(tmp_path, "w", encoding="utf-8") as f:
                json.dump(payload, f, ensure_ascii=False, indent=2)
            os.replace(tmp_path, DEFAULT_CACHE_PATH)
        except Exception:
            pass


def _extract_primary_artist(artist: str) -> str:
    """Extrait l'artiste principal depuis une chaîne type 'A feat. B & C'."""
    clean = (artist or "").strip()
    if not clean:
        return ""
    parts = re.split(r"\s*(?:,|&|\bfeat\.?\b|\bft\.?\b|\bfeaturing\b|\bx\b)\s*", clean, maxsplit=1, flags=re.IGNORECASE)
    return parts[0].strip() or clean


def _clean_query_title(title: str) -> str:
    """Retire les mentions parasites (feat., Remastered, Radio Edit...) avant requête API."""
    clean = (title or "").strip()
    if not clean:
        return ""
    for pat in _NOISE_SUFFIX_PATTERNS:
        clean = re.sub(pat, "", clean, flags=re.IGNORECASE)
    clean = re.sub(r"\s+", " ", clean).strip(" -_")
    return clean or (title or "").strip()


def _map_tags_to_allowed(raw_tags: List[dict], allowed_tags: Set[str], limit: int = 3) -> List[str]:
    """Convertit les tags bruts MusicBrainz (avec alias) vers allowed_tags."""
    matched: List[str] = []
    sorted_tags = sorted(raw_tags or [], key=lambda t: t.get("count", 0), reverse=True)
    for t in sorted_tags:
        name = str(t.get("name") or "").strip().lower()
        if not name:
            continue
        candidate = name if name in allowed_tags else TAG_ALIASES.get(name)
        if candidate and candidate in allowed_tags and candidate not in matched:
            matched.append(candidate)
        if len(matched) >= limit:
            break
    return matched


def _extract_year(date_str: object) -> Optional[int]:
    rel_date = str(date_str or "").strip()
    if len(rel_date) >= 4 and rel_date[:4].isdigit():
        y = int(rel_date[:4])
        if 1900 <= y <= 2030:
            return y
    return None


def _throttle() -> None:
    global _LAST_REQUEST_TS
    with _LOCK:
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
    _load_disk_cache()
    clean_artist = (artist or "").strip()
    if not clean_artist or clean_artist.lower() == "inconnu":
        return None
    primary = _extract_primary_artist(clean_artist)
    cache_key = primary.lower()
    with _LOCK:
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

    with _LOCK:
        _ARTIST_CACHE[cache_key] = nationality
    _save_disk_cache()
    return nationality


def fetch_recording_metadata(
    artist: str,
    title: str,
    allowed_tags: Set[str],
    timeout: float = 8.0,
) -> dict:
    _load_disk_cache()
    clean_artist = (artist or "").strip()
    clean_title = _clean_query_title(title)
    if not clean_artist or not clean_title or clean_artist.lower() == "inconnu":
        return {"year": None, "tags": []}

    primary_artist = _extract_primary_artist(clean_artist)
    cache_key = (primary_artist.lower(), clean_title.lower())
    with _LOCK:
        if cache_key in _RECORDING_CACHE:
            return _RECORDING_CACHE[cache_key]

    # 1. Requête exacte (guillemets)
    query = urllib.parse.quote(f'artist:"{primary_artist}" AND recording:"{clean_title}"')
    url = f"https://musicbrainz.org/ws/2/recording/?query={query}&fmt=json&limit=3"
    data = _get_json(url, timeout=timeout)

    # 2. Fallback plus souple sans guillemets si 0 résultat
    if not data or not data.get("recordings"):
        loose_query = urllib.parse.quote(f"{primary_artist} {clean_title}")
        loose_url = f"https://musicbrainz.org/ws/2/recording/?query={loose_query}&fmt=json&limit=3"
        data = _get_json(loose_url, timeout=timeout)

    year: Optional[int] = None
    matched_tags: List[str] = []
    release_group_id: Optional[str] = None

    if data and data.get("recordings"):
        rec = data["recordings"][0]
        year = _extract_year(rec.get("first-release-date"))
        matched_tags = _map_tags_to_allowed(rec.get("tags") or [], allowed_tags, limit=3)

        # Récupérer le release-group pour compléter tags/année si le recording est pauvre
        releases = rec.get("releases") or []
        if releases and isinstance(releases[0], dict):
            rg = releases[0].get("release-group")
            if isinstance(rg, dict) and rg.get("id"):
                release_group_id = str(rg["id"])

    # 3. Fallback release-group si tags vides ou année absente
    if release_group_id and (not matched_tags or year is None):
        rg_url = f"https://musicbrainz.org/ws/2/release-group/{release_group_id}?inc=tags&fmt=json"
        rg_data = _get_json(rg_url, timeout=timeout)
        if rg_data:
            if year is None:
                year = _extract_year(rg_data.get("first-release-date"))
            if not matched_tags:
                matched_tags = _map_tags_to_allowed(rg_data.get("tags") or [], allowed_tags, limit=3)

    res = {"year": year, "tags": matched_tags}
    with _LOCK:
        _RECORDING_CACHE[cache_key] = res
    _save_disk_cache()
    return res


def suggest_energy(
    bpm: Optional[float] = None,
    danceability: Optional[float] = None,
) -> Optional[int]:
    """
    Suggère une note d'énergie (1 à 5) à partir du BPM et de la dansabilité
    (retourne None si aucune donnée exploitable n'est disponible).
    """
    if bpm is None and danceability is None:
        return None
    score = 0.0
    weights = 0.0
    if bpm is not None and 40.0 < bpm < 250.0:
        # 70 BPM -> 1, 130+ BPM -> 5
        bpm_norm = max(0.0, min(1.0, (float(bpm) - 70.0) / 65.0))
        score += bpm_norm * 0.6
        weights += 0.6
    if danceability is not None:
        dance_norm = max(0.0, min(1.0, float(danceability)))
        score += dance_norm * 0.4
        weights += 0.4
    if weights <= 0:
        return None
    ratio = score / weights
    return max(1, min(5, int(round(1.0 + ratio * 4.0))))


def enrich_track_metadata(artist: str, title: str, allowed_tags: Set[str]) -> dict:
    nationality = fetch_artist_nationality(artist)
    rec = fetch_recording_metadata(artist, title, allowed_tags)
    return {
        "nationality": nationality,
        "year": rec.get("year"),
        "tags": rec.get("tags", []),
    }