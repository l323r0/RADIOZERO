import os
import shutil
import sys
import tempfile

# Permet d'exécuter le test directement depuis n'importe quel dossier
PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

from ingestion.audio_processing import (
    calculate_bpm,
    compute_audio_hash,
    extract_metadata,
    move_to_duplicates,
    move_to_quarantine,
    sanitize_filename,
)
from ingestion.ingest import (
    _cleanup_source_sidecar,
    _read_source_sidecar,
    find_duplicate_track,
)
from ingestion.tags_reference import ALL_ALLOWED_TAGS
from ingestion.youtube_downloader import (
    _iter_entries,
    _resolve_unique_path,
    clean_youtube_title,
    download_youtube_playlist,
    parse_artist_title,
)


def test_sanitize_filename():
    assert sanitize_filename("Artiste Électro - Titre #1 (Mix)!") == "artiste_electro_titre_1_mix"
    assert sanitize_filename("Daft Punk - Around the World") == "daft_punk_around_the_world"


def test_tag_validation():
    # Source de vérité partagée depuis tags_reference.py
    allowed_tags = ALL_ALLOWED_TAGS

    # Cas valide : tags du manifeste
    user_input_valid = "techno, fouronthefloor, instrumental"
    candidates = [t.strip().lower() for t in user_input_valid.split(",") if t.strip()]
    invalid = [t for t in candidates if t not in allowed_tags]
    assert len(invalid) == 0

    # Cas valide : qualifier seul
    user_input_qualifier = "acoustic, lofi"
    candidates_q = [t.strip().lower() for t in user_input_qualifier.split(",") if t.strip()]
    invalid_q = [t for t in candidates_q if t not in allowed_tags]
    assert len(invalid_q) == 0

    # Cas invalide : ancien tag supprimé du référentiel
    user_input_invalid = "techno, electro"  # 'electro' n'est plus dans la liste
    candidates_bad = [t.strip().lower() for t in user_input_invalid.split(",") if t.strip()]
    invalid_bad = [t for t in candidates_bad if t not in allowed_tags]
    assert invalid_bad == ["electro"]

    # Cas invalide : tag pirate / non autorisé
    user_input_pirate = "techno, country_western"
    candidates_pirate = [t.strip().lower() for t in user_input_pirate.split(",") if t.strip()]
    invalid_pirate = [t for t in candidates_pirate if t not in allowed_tags]
    assert invalid_pirate == ["country_western"]


def test_quarantine_movement():
    with tempfile.TemporaryDirectory() as temp_dir:
        dummy_file = os.path.join(temp_dir, "corrupt_audio.mp3")
        with open(dummy_file, "w") as f:
            f.write("corrupted content")

        quarantine_dir = os.path.join(temp_dir, "quarantine")
        moved_path = move_to_quarantine(dummy_file, quarantine_dir, "Format non reconnu")

        assert os.path.exists(moved_path)
        assert not os.path.exists(dummy_file)

        log_path = os.path.join(quarantine_dir, "quarantine_log.txt")
        assert os.path.exists(log_path)
        with open(log_path, "r", encoding="utf-8") as f:
            log_content = f.read()
        assert "corrupt_audio.mp3" in log_content
        assert "Format non reconnu" in log_content


def test_fallback_bpm():
    # En l'absence de fichier réel et avec fallback fourni
    bpm = calculate_bpm("non_existent_file.mp3", fallback_bpm=128.5)
    assert bpm == 128.5

    # Sans fallback
    bpm_default = calculate_bpm("non_existent_file.mp3", fallback_bpm=None)
    assert bpm_default == 120.0


def test_annee_validation():
    """Vérifie la logique de validation de l'année saisie manuellement."""

    def parse_annee(raw: str):
        """Reproduit la logique de ingest.py : retourne int ou None."""
        raw = raw.strip()
        if raw.isdigit() and 1900 <= int(raw) <= 2030:
            return int(raw)
        return None

    # Année valide
    assert parse_annee("2024") == 2024
    assert parse_annee("1975") == 1975
    assert parse_annee("2030") == 2030

    # Années hors bornes → None
    assert parse_annee("1800") is None
    assert parse_annee("2099") is None

    # Saisie vide ou invalide → None (l'utilisateur a ignoré)
    assert parse_annee("") is None
    assert parse_annee("abcd") is None
    assert parse_annee("20-24") is None


def test_jingle_trigger_types():
    """Vérifie la liste des trigger_type autorisés pour les jingles."""
    # Référentiel du manifeste (doit rester en cohérence avec JINGLE_TRIGGER_TYPES dans ingest.py)
    valid_types = {"style", "nationalite", "energie", "hourly", "emergency", "transition"}

    # Cas valides
    assert "hourly" in valid_types
    assert "style" in valid_types
    assert "energie" in valid_types
    assert "emergency" in valid_types
    assert "transition" in valid_types

    # Cas invalides — anciens noms ou valeurs hors référentiel
    assert "genre" not in valid_types
    assert "random" not in valid_types
    assert "" not in valid_types


def test_fx_event_types():
    """Vérifie la liste des event_type autorisés pour les FX."""
    valid_types = {"harbor_in", "harbor_out", "transition_up", "transition_down",
                   "energie_up", "energie_down", "custom"}

    # Cas valides — transitions live (manifeste)
    assert "harbor_in" in valid_types
    assert "harbor_out" in valid_types
    # Transitions énergie
    assert "transition_up" in valid_types
    assert "energie_down" in valid_types
    # Catch-all
    assert "custom" in valid_types

    # Cas invalides
    assert "live_in" not in valid_types
    assert "" not in valid_types


def test_play_preview_params():
    """Vérifie la logique de calcul du start_time dans play_preview."""

    def compute_start(duration: float, start_ratio: float) -> float:
        return max(0.0, round(duration * start_ratio, 2))

    # Musique : 33% de 240s = 79.2s
    assert compute_start(240.0, 0.33) == 79.2

    # FX : depuis le début
    assert compute_start(3.5, 0.0) == 0.0

    # Jingle court : depuis le début
    assert compute_start(8.0, 0.0) == 0.0

    # Durée nulle : toujours 0
    assert compute_start(0.0, 0.33) == 0.0


def test_youtube_title_and_artist_parsing():
    assert clean_youtube_title("Daft Punk - One More Time (Official Video) [HD]") == "Daft Punk - One More Time"
    assert parse_artist_title("Justice - D.A.N.C.E. (Official Audio)") == ("Justice", "D.A.N.C.E.")
    assert parse_artist_title("Around the World", uploader="Daft Punk - Topic") == ("Daft Punk", "Around the World")
    assert parse_artist_title("Midnight City", uploader="M83VEVO") == ("M83", "Midnight City")


def test_youtube_resolve_unique_path_and_iter_entries():
    with tempfile.TemporaryDirectory() as temp_dir:
        first = _resolve_unique_path(temp_dir, "daft_punk_one_more_time", "mp3")
        assert first.endswith("daft_punk_one_more_time.mp3")
        with open(first, "wb") as f:
            f.write(b"dummy")

        second = _resolve_unique_path(temp_dir, "daft_punk_one_more_time", "mp3")
        assert second.endswith("daft_punk_one_more_time_1.mp3")

    nested = {
        "entries": [
            {"id": "v1", "title": "A - B"},
            None,
            {"entries": [{"id": "v2", "title": "C - D"}]},
        ]
    }
    ids = [e["id"] for e in _iter_entries(nested)]
    assert ids == ["v1", "v2"]


def test_youtube_playlist_download_mocked():
    import types
    import ingestion.youtube_downloader as yd

    with tempfile.TemporaryDirectory() as temp_dir:
        class FakeYDL:
            def __init__(self, opts):
                self.opts = opts

            def __enter__(self):
                return self

            def __exit__(self, exc_type, exc, tb):
                return False

            def extract_info(self, url, download=True):
                tmp_dir = os.path.dirname(self.opts["outtmpl"])
                for vid in ("abc123", "def456"):
                    with open(os.path.join(tmp_dir, f"{vid}.mp3"), "wb") as f:
                        f.write(b"fake-mp3-data")
                return {
                    "entries": [
                        {"id": "abc123", "title": "Daft Punk - Harder Better Faster Stronger (Official Video)"},
                        {"id": "def456", "title": "Kavinsky - Nightcall", "release_year": 2010},
                        None,
                    ]
                }

        orig_yt_dlp = yd.yt_dlp
        orig_has_ytdlp = yd.HAS_YTDLP
        try:
            yd.yt_dlp = types.SimpleNamespace(YoutubeDL=FakeYDL)
            yd.HAS_YTDLP = True
            results = download_youtube_playlist("https://youtube.com/playlist?list=PL123", temp_dir, quiet=True)
        finally:
            yd.yt_dlp = orig_yt_dlp
            yd.HAS_YTDLP = orig_has_ytdlp

        assert len(results) == 2
        basenames = sorted(os.path.basename(p) for p in results)
        assert basenames == [
            "daft_punk_harder_better_faster_stronger.mp3",
            "kavinsky_nightcall.mp3",
        ]
        assert all(os.path.exists(p) for p in results)
        # Sidecars créés puis lisibles par ingest.py
        for p in results:
            assert os.path.exists(f"{p}.source.json")
            src_type, src_id = _read_source_sidecar(p)
            assert src_type == "youtube"
            assert src_id in {"abc123", "def456"}
            _cleanup_source_sidecar(p)
            assert not os.path.exists(f"{p}.source.json")


def test_youtube_skip_known_ids_mocked():
    import types
    import ingestion.youtube_downloader as yd

    with tempfile.TemporaryDirectory() as temp_dir:
        class FakeYDL:
            def __init__(self, opts):
                self.opts = opts

            def __enter__(self):
                return self

            def __exit__(self, exc_type, exc, tb):
                return False

            def extract_info(self, url, download=True):
                tmp_dir = os.path.dirname(self.opts["outtmpl"])
                for vid in ("abc123", "new999"):
                    with open(os.path.join(tmp_dir, f"{vid}.mp3"), "wb") as f:
                        f.write(b"fake-mp3-data")
                return {
                    "entries": [
                        {"id": "abc123", "title": "Daft Punk - Already In DB"},
                        {"id": "new999", "title": "Justice - Genesis"},
                    ]
                }

        orig_yt_dlp = yd.yt_dlp
        orig_has_ytdlp = yd.HAS_YTDLP
        try:
            yd.yt_dlp = types.SimpleNamespace(YoutubeDL=FakeYDL)
            yd.HAS_YTDLP = True
            results = yd.download_youtube_playlist(
                "https://youtube.com/playlist?list=PL123",
                temp_dir,
                quiet=True,
                skip_video_ids={"abc123"},
            )
        finally:
            yd.yt_dlp = orig_yt_dlp
            yd.HAS_YTDLP = orig_has_ytdlp

        assert len(results) == 1
        assert os.path.basename(results[0]) == "justice_genesis.mp3"


def test_duplicates_movement_and_hash():
    import hashlib
    import io
    import ingestion.audio_processing as ap

    with tempfile.TemporaryDirectory() as temp_dir:
        dummy_file = os.path.join(temp_dir, "duplicate_track.mp3")
        with open(dummy_file, "wb") as f:
            f.write(b"audio content")

        dup_dir = os.path.join(temp_dir, "duplicates")
        moved_path = move_to_duplicates(dummy_file, dup_dir, "Doublon exact")
        assert os.path.exists(moved_path)
        assert not os.path.exists(dummy_file)
        assert os.path.exists(os.path.join(dup_dir, "duplicates_log.txt"))

        # Fichier inexistant -> None
        assert compute_audio_hash(os.path.join(temp_dir, "missing.mp3")) is None

        # Hash déterministe avec Popen mocké
        class FakeProc:
            def __init__(self):
                self.stdout = io.BytesIO(b"pcm-frame-1pcm-frame-2")
                self.returncode = 0

            def communicate(self):
                return (b"", b"")

        orig_popen = ap.subprocess.Popen
        try:
            ap.subprocess.Popen = lambda *args, **kwargs: FakeProc()
            digest = compute_audio_hash(moved_path)
        finally:
            ap.subprocess.Popen = orig_popen

        assert digest == hashlib.sha256(b"pcm-frame-1pcm-frame-2").hexdigest()


def test_find_duplicate_track():
    assert find_duplicate_track(None, "abc", "Artist", "Title", 180.0) is None

    class FakeCursor:
        def __init__(self, rows):
            self.rows = rows
            self.idx = 0

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def execute(self, query, params=None):
            pass

        def fetchone(self):
            if self.idx < len(self.rows):
                r = self.rows[self.idx]
                self.idx += 1
                return r
            return None

    class FakeConn:
        def __init__(self, rows):
            self.rows = rows

        def cursor(self):
            return FakeCursor(self.rows)

    # Match exact sur source_type + source_id
    conn_src = FakeConn([(99, "Genesis", "Justice", "/media/music/justice_genesis.mp3", 234.0)])
    res_src = find_duplicate_track(
        conn_src, None, "Justice", "Genesis", 234.0, source_type="youtube", source_id="new999"
    )
    assert res_src is not None and res_src[0] == "exact" and res_src[1]["id"] == 99

    # Match exact sur audio_hash
    conn_exact = FakeConn([(42, "One More Time", "Daft Punk", "/media/music/daft_punk_one_more_time.mp3", 320.0)])
    res_exact = find_duplicate_track(conn_exact, "hash123", "Daft Punk", "One More Time", 320.0)
    assert res_exact is not None and res_exact[0] == "exact" and res_exact[1]["id"] == 42

    # Match probable sur (artiste, titre, durée) quand hash ne matche pas
    conn_probable = FakeConn([None, (7, "Nightcall", "Kavinsky", "/media/music/kavinsky_nightcall.mp3", 258.0)])
    res_prob = find_duplicate_track(conn_probable, "hash_new", "Kavinsky", "Nightcall", 259.5)
    assert res_prob is not None and res_prob[0] == "probable" and res_prob[1]["id"] == 7


def test_musicbrainz_enrichment_mocked():
    import ingestion.metadata_enrichment as me

    orig_get_json = me._get_json
    me._ARTIST_CACHE.clear()
    me._RECORDING_CACHE.clear()

    def fake_get_json(url: str, timeout: float = 2.5):
        if "/artist/" in url:
            return {"artists": [{"country": "US"}]}
        if "/recording/" in url:
            return {
                "recordings": [
                    {
                        "first-release-date": "1978-08-01",
                        "tags": [
                            {"name": "soul", "count": 10},
                            {"name": "jazz", "count": 8},
                            {"name": "disco", "count": 5},
                        ],
                    }
                ]
            }
        return None

    try:
        me._get_json = fake_get_json
        res = me.enrich_track_metadata("Bobby Caldwell", "What You Won't Do for Love", ALL_ALLOWED_TAGS)
    finally:
        me._get_json = orig_get_json

    assert res["nationality"] == "USA"
    assert res["year"] == 1978
    assert res["tags"] == ["jazz", "disco"]


if __name__ == "__main__":
    test_sanitize_filename()
    test_tag_validation()
    test_quarantine_movement()
    test_fallback_bpm()
    test_annee_validation()
    test_jingle_trigger_types()
    test_fx_event_types()
    test_play_preview_params()
    test_youtube_title_and_artist_parsing()
    test_youtube_resolve_unique_path_and_iter_entries()
    test_youtube_playlist_download_mocked()
    test_youtube_skip_known_ids_mocked()
    test_duplicates_movement_and_hash()
    test_find_duplicate_track()
    test_musicbrainz_enrichment_mocked()
    print("SUCCESS: Tous les tests d'ingestion ont été validés avec succès.")
