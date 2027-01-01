from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Optional


@dataclass
class MockTrack:
    id: int
    titre: str
    artiste: str
    style: str
    bpm: float
    energie: int = 3
    last_played_date: Optional[datetime] = None


def compute_v1_score(candidate: MockTrack, reference: Optional[MockTrack], now_utc: datetime):
    score = 0.0
    breakdown = {
        "bpm_score": 0.0,
        "style_score": 0.0,
        "rarity_score": 0.0,
    }

    if reference:
        # 1. Critère Continuité BPM (+/- 10 BPM : +5 pts)
        bpm_diff = abs(candidate.bpm - reference.bpm)
        if bpm_diff <= 10.0:
            score += 5.0
            breakdown["bpm_score"] = 5.0

        # 2. Critère Cohérence Style (même style : +3 pts)
        if (
            candidate.style
            and reference.style
            and candidate.style.strip().lower() == reference.style.strip().lower()
        ):
            score += 3.0
            breakdown["style_score"] = 3.0

    # 3. Critère Rareté / Anti-répétition (-20 pts si joué dans les 2 dernières heures)
    if candidate.last_played_date:
        last_played = candidate.last_played_date
        if last_played.tzinfo is None:
            last_played = last_played.replace(tzinfo=timezone.utc)

        delta = now_utc - last_played
        if delta < timedelta(hours=2):
            score -= 20.0
            breakdown["rarity_score"] = -20.0

    return score, breakdown


def test_scoring():
    now = datetime.now(timezone.utc)
    ref = MockTrack(id=1, titre="Ref Track", artiste="Artist", style="Electro", bpm=120.0)

    # Candidat BPM proche (125 vs 120 -> écart <= 10)
    c1 = MockTrack(id=2, titre="Close BPM", artiste="Artist", style="Rock", bpm=125.0)
    s1, b1 = compute_v1_score(c1, ref, now)
    assert s1 == 5.0
    assert b1["bpm_score"] == 5.0
    assert b1["style_score"] == 0.0

    # Candidat même style (Synthwave) mais BPM éloigné (150 vs 120)
    ref_synth = MockTrack(id=1, titre="Ref Track", artiste="Artist", style="Synthwave", bpm=120.0)
    c2 = MockTrack(id=3, titre="Same Style", artiste="Artist", style="Synthwave", bpm=150.0)
    s2, b2 = compute_v1_score(c2, ref_synth, now)
    assert s2 == 3.0
    assert b2["style_score"] == 3.0
    assert b2["bpm_score"] == 0.0

    # Candidat joué récemment (-20 pts)
    c3 = MockTrack(
        id=4,
        titre="Recent",
        artiste="Artist",
        style="Synthwave",
        bpm=120.0,
        last_played_date=now - timedelta(minutes=45),
    )
    s3, b3 = compute_v1_score(c3, ref_synth, now)
    # +5 (BPM) + 3 (Style) - 20 (Rareté) = -12
    assert s3 == -12.0
    assert b3["rarity_score"] == -20.0

    # Candidat joué il y a plus de 2 heures (+0 pt rareté)
    c4 = MockTrack(
        id=5,
        titre="Old",
        artiste="Artist",
        style="Synthwave",
        bpm=120.0,
        last_played_date=now - timedelta(hours=3),
    )
    s4, b4 = compute_v1_score(c4, ref_synth, now)
    assert s4 == 8.0
    assert b4["rarity_score"] == 0.0

    print("SUCCESS: Toutes les regles de scoring V1 sont validees avec succes.")


def test_empty_slot_tags_do_not_dilute_audience_intent():
    import os
    import sys
    from types import SimpleNamespace

    backend_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
    if backend_dir not in sys.path:
        sys.path.insert(0, backend_dir)

    from app.services.arc_engine import _blended_intent_score, _intent_score

    audience_favorite = SimpleNamespace(energie=5, tags="house")
    public_score = _intent_score(audience_favorite, 5.0, {"house"})
    blended_score = _blended_intent_score(
        audience_favorite, 0.7, 5.0, {"house"}, set()
    )
    assert blended_score == public_score

    print("SUCCESS: Un créneau sans tags ne réduit pas le poids de l'intention publique.")


def test_arc_tag_fatigue_penalizes_repeated_non_voted_tags():
    import os
    import sys
    from types import SimpleNamespace

    backend_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
    if backend_dir not in sys.path:
        sys.path.insert(0, backend_dir)

    from app.services.arc_engine import (
        BONUS_ECART_CULT,
        BONUS_NOUVEAUTE,
        MALUS_FATIGUE_TAG,
        _branch_score_multiplier,
        algo_prochain_son,
    )
    from app.services.match_matrix import MatchMatrix

    branch = [
        SimpleNamespace(style="House", nationalite=None, play_count=10, tags="house,disco"),
        SimpleNamespace(style="House", nationalite=None, play_count=10, tags="house,rap"),
        SimpleNamespace(style="House", nationalite=None, play_count=10, tags="jazz"),
    ]

    assert _branch_score_multiplier(branch) == 1.0 + MALUS_FATIGUE_TAG
    assert _branch_score_multiplier(branch, {"house"}) == 1.0
    assert _branch_score_multiplier(branch, {"HOUSE"}) == 1.0

    unique_tags_branch = [
        SimpleNamespace(style="House", nationalite=None, play_count=10, tags="house"),
        SimpleNamespace(style="House", nationalite=None, play_count=10, tags="disco"),
        SimpleNamespace(style="House", nationalite=None, play_count=10, tags="jazz"),
    ]
    assert _branch_score_multiplier(unique_tags_branch) == 1.0

    rewarded_branch = [
        SimpleNamespace(style="House", nationalite=None, play_count=2, tags="house"),
        SimpleNamespace(style="Disco", nationalite=None, play_count=10, tags="disco"),
        SimpleNamespace(style="Rock", nationalite=None, play_count=10, tags="rock"),
    ]
    assert _branch_score_multiplier(rewarded_branch) == (
        1.0 + BONUS_ECART_CULT + BONUS_NOUVEAUTE
    )

    class FlatMatrix(MatchMatrix):
        def get(self, track_a_id, track_b_id):
            return 0.8

    candidates = [
        SimpleNamespace(
            id=track_id,
            style=f"Style {track_id}",
            nationalite=None,
            play_count=10,
            tags=f"tag{track_id}",
            last_played_date=None,
        )
        for track_id in range(1, 6)
    ]
    result = algo_prochain_son(
        current_track=None,
        candidates=candidates,
        now=datetime(2026, 1, 1, 12, 0),
        matrix=FlatMatrix(),
    )
    unadjusted_score = 0.5 + (0.5 * 0.8 + 0.5 * 0.5) + (0.35 * 0.8 + 0.65 * 0.5)
    assert result.score == round(
        unadjusted_score * (1.0 + BONUS_ECART_CULT), 4
    )
    print("SUCCESS: Arc applique un multiplicateur aux ajustements de trajectoire.")


def test_match_matrix_detects_catalog_changes():
    import os
    import sys

    backend_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
    if backend_dir not in sys.path:
        sys.path.insert(0, backend_dir)

    from app.services.match_matrix import MatchMatrix

    first = MockTrack(id=1, titre="First", artiste="Artist A", style="House", bpm=120.0)
    second = MockTrack(id=2, titre="Second", artiste="Artist B", style="House", bpm=120.0)
    matrix = MatchMatrix()
    matrix.build([first, second])

    assert matrix.matches_catalog([second, first])
    original_match = matrix.get(first.id, second.id)

    second.energie = 1 if getattr(second, "energie", 3) != 1 else 5
    assert matrix.matches_catalog([first, second])

    second.bpm = 180.0
    assert not matrix.matches_catalog([first, second])
    matrix.add_or_update(second)
    assert matrix.matches_catalog([first, second])
    assert matrix.get(first.id, second.id) != original_match

    third = MockTrack(id=3, titre="Third", artiste="Artist C", style="Rock", bpm=95.0)
    assert not matrix.matches_catalog([first, second, third])
    matrix.build([first, second, third])
    assert matrix.matches_catalog([first, second, third])
    assert not matrix.matches_catalog([first, second])

    # Catalog co-occurrence for related tags
    from types import SimpleNamespace
    matrix.build([
        SimpleNamespace(id=1, tags="jazz"),
        SimpleNamespace(id=2, tags="rock"),
        SimpleNamespace(id=3, tags="jazz, fusion"),
        SimpleNamespace(id=4, tags="jazz, fusion, afro"),
        SimpleNamespace(id=5, tags="jazz, disco"),
    ])
    assert matrix.get_related_tags("jazz", limit=5) == ["afro", "disco", "fusion"] or matrix.get_related_tags("jazz", limit=5)[0] == "fusion"
    assert matrix.get_related_tags("jazz", limit=5) == ["fusion", "afro", "disco"]
    assert matrix.get_related_tags(None) == []

    print("SUCCESS: La matrice détecte les changements de catalogue et de métadonnées.")


def test_next_selection_failures_are_not_success_paths():
    import asyncio
    import os
    import sys
    from unittest.mock import AsyncMock, patch

    backend_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
    if backend_dir not in sys.path:
        sys.path.insert(0, backend_dir)

    from fastapi import HTTPException
    from app.api.v1 import liquidsoap

    class FakeRedis:
        async def get(self, key):
            return None

    async def verify():
        with (
            patch.object(
                liquidsoap,
                "get_selection_context",
                new=AsyncMock(return_value=(0.0, None, set(), set())),
            ),
            patch.object(
                liquidsoap,
                "select_next_track_arc",
                new=AsyncMock(return_value=None),
            ),
        ):
            try:
                await liquidsoap.get_next_track(
                    x_api_token=None, session=None, redis=FakeRedis()
                )
            except HTTPException as error:
                assert error.status_code == 503
            else:
                raise AssertionError("Une sélection vide doit renvoyer HTTP 503.")

        with patch.object(
            liquidsoap,
            "get_selection_context",
            new=AsyncMock(side_effect=RuntimeError("selection failed")),
        ):
            try:
                await liquidsoap.get_next_track(
                    x_api_token=None, session=None, redis=FakeRedis()
                )
            except RuntimeError as error:
                assert str(error) == "selection failed"
            else:
                raise AssertionError("Une erreur de sélection ne doit pas devenir un succès.")

    asyncio.run(verify())
    print("SUCCESS: /next expose les échecs au lieu de renvoyer un faux chemin valide.")


def test_next_selection_is_reserved_until_started():
    import asyncio
    import os
    import sys
    from types import SimpleNamespace
    from unittest.mock import AsyncMock, patch

    backend_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
    if backend_dir not in sys.path:
        sys.path.insert(0, backend_dir)

    from app.api.v1 import liquidsoap

    class FakeRedis:
        def __init__(self):
            self.values = {}

        async def get(self, key):
            await asyncio.sleep(0)
            return self.values.get(key)

        async def set(self, key, value, ex=None, nx=False):
            await asyncio.sleep(0)
            if nx and key in self.values:
                return False
            self.values[key] = value
            return True

        async def eval(self, script, numkeys, *args):
            keys = args[:numkeys]
            values = args[numkeys:]
            current_key, started_at_key = keys
            track_id, started_at = values
            self.values[current_key] = track_id
            self.values[started_at_key] = started_at
            return 1

    async def verify():
        redis = FakeRedis()
        track_a = SimpleNamespace(id=1, titre="A", path="/audio/a.mp3")
        track_b = SimpleNamespace(id=2, titre="B", path="/audio/b.mp3")
        arc_result = SimpleNamespace(score=0.8, fallback_level=0, hard_cut_fx=False)
        captured_excludes = []

        async def fake_select(_session, **kwargs):
            excluded = set(kwargs.get("exclude_track_ids") or ())
            captured_excludes.append(excluded)
            chosen = track_b if track_a.id in excluded else track_a
            return chosen, arc_result

        load_context = AsyncMock(return_value=(0.0, None, set(), set()))

        with (
            patch.object(liquidsoap, "get_selection_context", new=load_context),
            patch.object(liquidsoap, "select_next_track_arc", new=fake_select),
        ):
            first, second = await asyncio.gather(
                liquidsoap.get_next_track(x_api_token=None, session=None, redis=redis),
                liquidsoap.get_next_track(x_api_token=None, session=None, redis=redis),
            )

        assert first == f"{track_a.path}\n"
        assert second == f"{track_b.path}\n"
        assert captured_excludes == [set(), {track_a.id}]
        assert redis.values[liquidsoap.LAST_RETURNED_TRACK_ID_KEY] == str(track_b.id)

    asyncio.run(verify())
    print("SUCCESS: Deux appels /next consécutifs ou concurrents ne renvoient jamais le même titre.")


def test_file_availability_and_jit_disqualification():
    """
    Vérifie que la logique Just-In-Time ignore les morceaux dont le fichier est introuvable
    sur le disque et sélectionne le morceau valide suivant.
    """
    import os
    import tempfile

    @dataclass
    class MockTrackWithFile:
        id: int
        titre: str
        artiste: str
        style: str
        bpm: float
        path: str
        activ: bool = True
        is_available: bool = True
        last_played_date: Optional[datetime] = None

    with tempfile.TemporaryDirectory() as temp_dir:
        # Fichier 1 : Réellement présent sur le disque
        real_file = os.path.join(temp_dir, "real_track.mp3")
        with open(real_file, "w") as f:
            f.write("audio data")

        # Fichier 2 : Manquant / fantôme
        ghost_file = os.path.join(temp_dir, "ghost_track.mp3")

        now = datetime.now(timezone.utc)
        ref = MockTrackWithFile(id=1, titre="Ref", artiste="Art", style="Electro", bpm=120.0, path=real_file)

        # Candidat A (Ghost) a un meilleur score (+8.0 pts : BPM + Style) mais pas de fichier
        candidate_ghost = MockTrackWithFile(
            id=2, titre="Ghost Top Score", artiste="Art", style="Electro", bpm=120.0, path=ghost_file
        )
        # Candidat B (Real) a un score moyen (+5.0 pts : BPM seul) mais le fichier existe
        candidate_real = MockTrackWithFile(
            id=3, titre="Real Valid", artiste="Art", style="Rock", bpm=120.0, path=real_file
        )

        candidates = [candidate_ghost, candidate_real]

        # Scoring & tri par score décroissant
        scored = []
        for c in candidates:
            score, bd = compute_v1_score(c, ref, now)
            scored.append((score, c))
        scored.sort(key=lambda item: -item[0])

        assert scored[0][1].id == 2  # Ghost est premier au score (8 pts vs 5 pts)

        # Logique Just-In-Time : on itère jusqu'à trouver un fichier existant
        winner = None
        for score, candidate in scored:
            if os.path.isfile(candidate.path):
                winner = candidate
                break
            else:
                candidate.is_available = False

        # Vérification : le candidat fantôme a été disqualifié et son flag mis à False
        assert candidate_ghost.is_available is False
        # Le vainqueur réel est le candidat dont le fichier existe physiquement
        assert winner is not None
        assert winner.id == 3
        assert winner.titre == "Real Valid"

    print("SUCCESS: Le mécanisme Just-In-Time de disponibilité a éliminé le son fantôme et retenu le son réel.")


def test_real_backend_scoring_catalog_sync_and_votes():
    """Teste les fonctions réelles : compute_v1_score (anti-répétition artiste), catalog_sync (FX + disabled_reason), et consolidation votes."""
    import asyncio
    import os
    import sys
    import tempfile

    backend_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
    if backend_dir not in sys.path:
        sys.path.insert(0, backend_dir)

    from app.models.track import FX, Jingle, PlayHistory, Track
    from app.services.catalog_sync import sync_catalog_availability
    from app.services.scoring import compute_v1_score as real_compute_v1_score
    from app.api.v1.liquidsoap import _consolidate_outgoing_votes

    now = datetime.utcnow()
    ref = Track(id=1, titre="Ref", artiste="Daft Punk", style="House", bpm=124.0, energie=4, path="/tmp/a.mp3", duration=200.0)
    cand_same_artist = Track(id=2, titre="Other", artiste="daft punk", style="House", bpm=124.0, energie=4, path="/tmp/b.mp3", duration=200.0)
    cand_diff_artist = Track(id=3, titre="Fresh", artiste="Justice", style="House", bpm=124.0, energie=4, path="/tmp/c.mp3", duration=200.0)

    s_same, bd_same = real_compute_v1_score(cand_same_artist, ref, now, recent_artists={"daft punk"})
    s_diff, bd_diff = real_compute_v1_score(cand_diff_artist, ref, now, recent_artists={"daft punk"})
    assert bd_same["artist_score"] == -10.0 and s_same == -2.0
    assert bd_diff["artist_score"] == 0.0 and s_diff == 8.0

    # Test catalog_sync avec Track, Jingle et FX
    with tempfile.TemporaryDirectory() as tmp:
        ok_file = os.path.join(tmp, "ok.mp3")
        with open(ok_file, "wb") as f:
            f.write(b"ok")
        missing_file = os.path.join(tmp, "missing.mp3")

        t_ok = Track(id=1, titre="T1", artiste="A", style="House", bpm=124.0, energie=3, path=ok_file, duration=10.0, is_available=False, disabled_reason="file_missing")
        j_miss = Jingle(id=1, titre="J1", path=missing_file, duration=5.0, trigger_type="hourly", is_available=True)
        fx_miss = FX(id=1, name="fx_in", path=missing_file, duration=2.0, event_type="harbor_in", is_available=True)

        class FakeScalarResult:
            def __init__(self, items):
                self._items = items

            def scalars(self):
                return self

            def all(self):
                return self._items

            def first(self):
                return self._items[0] if self._items else None

        class FakeSession:
            def __init__(self, queues):
                self.queues = list(queues)
                self.added = []
                self.committed = False

            async def execute(self, stmt):
                return FakeScalarResult(self.queues.pop(0))

            def add(self, obj):
                self.added.append(obj)

            async def commit(self):
                self.committed = True

        fake_sess = FakeSession([[t_ok], [j_miss], [fx_miss]])
        stats = asyncio.run(sync_catalog_availability(fake_sess))
        assert stats["tracks_available"] == 1 and stats["tracks_missing"] == 0
        assert stats["jingles_available"] == 0 and stats["jingles_missing"] == 1
        assert stats["fx_available"] == 0 and stats["fx_missing"] == 1
        assert t_ok.is_available is True and t_ok.disabled_reason is None
        assert j_miss.is_available is False and j_miss.disabled_reason == "file_missing"
        assert fx_miss.is_available is False and fx_miss.disabled_reason == "file_missing"
        assert fake_sess.committed is True

        # Test consolidation des votes Redis vers PlayHistory
        history_row = PlayHistory(id=10, track_id=42, played_at=now, target_energy=3.0, total_votes=0)

        class FakePipe:
            def __init__(self, store, keys):
                self.store = store
                self.keys = keys

            def get(self, key):
                self.keys.append(key)

            async def execute(self):
                return [self.store.get(k) for k in self.keys]

        class FakeRedis:
            def __init__(self):
                self.store = {
                    "current_track_id": "42",
                    "vote_tags:42:1.1.1.1": "house,disco",
                    "vote_tags:42:2.2.2.2": "house",
                }

            async def get(self, key):
                return self.store.get(key)

            async def smembers(self, key):
                return {"1.1.1.1", "2.2.2.2"}

            def pipeline(self):
                return FakePipe(self.store, [])

        sess_votes = FakeSession([[history_row]])
        target_energy, target_tags = asyncio.run(_consolidate_outgoing_votes(sess_votes, FakeRedis()))
        assert history_row.total_votes == 2
        assert history_row.target_energy == 3.0
        assert target_energy is None
        assert target_tags == {"house", "disco"}

    print("SUCCESS: Anti-repetition artiste, catalog_sync (FX) et consolidation des votes valides.")


def test_play_history_is_recorded_when_track_starts():
    import asyncio
    import os
    import sys
    import tempfile
    from datetime import datetime, timezone
    from types import SimpleNamespace
    from unittest.mock import patch

    backend_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
    if backend_dir not in sys.path:
        sys.path.insert(0, backend_dir)

    from fastapi import HTTPException
    from app.api.v1 import liquidsoap
    from app.models.track import PlayHistory, Track
    from app.services.scoring import select_next_track_arc

    class FakeScalarResult:
        def __init__(self, items):
            self.items = items

        def scalars(self):
            return self

        def first(self):
            return self.items[0] if self.items else None

        def all(self):
            return self.items

    class FakeSession:
        def __init__(self, results):
            self.results = list(results)
            self.added = []
            self.commits = 0

        async def execute(self, stmt):
            return FakeScalarResult(self.results.pop(0))

        def add(self, obj):
            self.added.append(obj)

        async def commit(self):
            self.commits += 1

        async def refresh(self, obj):
            pass

    class FakeMatrix:
        size = 1

        def matches_catalog(self, tracks):
            return True

    class FakeRedis:
        def __init__(self):
            self.values = {}

        async def get(self, key):
            return self.values.get(key)

        async def smembers(self, key):
            return set()

        async def set(self, key, value):
            self.values[key] = value

        async def eval(self, script, numkeys, *args):
            keys = args[:numkeys]
            values = args[numkeys:]
            if numkeys == 1:
                key = keys[0]
                if self.values.get(key) == values[0]:
                    del self.values[key]
                    return 1
                return 0
            if numkeys == 3:
                current_key, started_at_key, energy_key = keys
                track_id, started_at, energy = values
                current_started_at = int(self.values.get(started_at_key, 0))
                if int(started_at) >= current_started_at:
                    self.values[current_key] = track_id
                    self.values[started_at_key] = started_at
                    self.values[energy_key] = energy
                return 1
            current_key, started_at_key = keys
            track_id, started_at = values
            current_started_at = int(self.values.get(started_at_key, 0))
            if int(started_at) >= current_started_at:
                self.values[current_key] = track_id
                self.values[started_at_key] = started_at
            return 1

    async def verify():
        with tempfile.TemporaryDirectory() as temp_dir:
            path = os.path.join(temp_dir, "track.mp3")
            with open(path, "wb") as audio_file:
                audio_file.write(b"audio")

            reference = Track(
                id=1, titre="Reference", artiste="Artist A", style="House",
                bpm=120.0, energie=3, path=path, duration=120.0,
            )
            selected = Track(
                id=2, titre="Selected", artiste="Artist B", style="House",
                bpm=122.0, energie=4, path=path, duration=120.0, play_count=0,
            )
            selection_session = FakeSession([[reference], ["Artist A"], [selected]])
            arc_result = SimpleNamespace(trajectoire=[selected])

            with (
                patch("app.services.arc_engine.algo_prochain_son", return_value=arc_result),
                patch("app.services.match_matrix.match_matrix", FakeMatrix()),
            ):
                selection = await select_next_track_arc(selection_session)

            assert selection is not None
            assert selected.last_played_date is None
            assert selected.play_count == 0
            assert not any(isinstance(item, PlayHistory) for item in selection_session.added)

            started_at = 1_700_000_000.125
            started_session = FakeSession([[selected], []])
            redis = FakeRedis()
            redis.values[liquidsoap.LAST_RETURNED_TRACK_ID_KEY] = str(selected.id)

            async def no_now_playing(session, redis):
                return {}

            async def no_broadcast(payload):
                return None

            with (
                patch.object(liquidsoap, "get_now_playing_data", no_now_playing),
                patch.object(liquidsoap.manager, "broadcast", no_broadcast),
            ):
                response = await liquidsoap.track_started(
                    liquidsoap.TrackStartedPayload(path=path, started_at=started_at),
                    session=started_session,
                    redis=redis,
                )

            assert response["ok"] is True
            assert selected.last_played_date is not None
            assert selected.play_count == 1
            history_entries = [
                item for item in started_session.added if isinstance(item, PlayHistory)
            ]
            assert len(history_entries) == 1
            expected_started_at = datetime.fromtimestamp(
                started_at, timezone.utc
            ).replace(tzinfo=None)
            assert history_entries[0].played_at == expected_started_at
            assert started_session.commits == 1
            assert redis.values["current_track_id"] == str(selected.id)
            assert redis.values[liquidsoap.CURRENT_TRACK_STARTED_AT_KEY] == str(
                round(started_at * 1_000_000)
            )
            assert redis.values[liquidsoap.LAST_RETURNED_TRACK_ID_KEY] == str(selected.id)

            history_entry = history_entries[0]
            started_session.results.extend(
                [[selected], [history_entry]]
            )
            redis.values[liquidsoap.LAST_RETURNED_TRACK_ID_KEY] = "999"
            with (
                patch.object(liquidsoap, "get_now_playing_data", no_now_playing),
                patch.object(liquidsoap.manager, "broadcast", no_broadcast),
            ):
                retry_response = await liquidsoap.track_started(
                    liquidsoap.TrackStartedPayload(path=path, started_at=started_at),
                    session=started_session,
                    redis=redis,
                )

            assert retry_response["ok"] is True
            assert selected.play_count == 1
            assert sum(isinstance(item, PlayHistory) for item in started_session.added) == 1
            assert started_session.commits == 2
            assert redis.values[liquidsoap.LAST_RETURNED_TRACK_ID_KEY] == "999"

            newer_started_at = started_at + 1
            redis.values["current_track_id"] = "999"
            redis.values[liquidsoap.CURRENT_TRACK_STARTED_AT_KEY] = str(
                round(newer_started_at * 1_000_000)
            )
            started_session.results.extend([[selected], [history_entry]])
            with (
                patch.object(liquidsoap, "get_now_playing_data", no_now_playing),
                patch.object(liquidsoap.manager, "broadcast", no_broadcast),
            ):
                stale_retry_response = await liquidsoap.track_started(
                    liquidsoap.TrackStartedPayload(path=path, started_at=started_at),
                    session=started_session,
                    redis=redis,
                )

            assert stale_retry_response["ok"] is True
            assert redis.values["current_track_id"] == "999"
            assert redis.values[liquidsoap.CURRENT_TRACK_STARTED_AT_KEY] == str(
                round(newer_started_at * 1_000_000)
            )
            assert redis.values[liquidsoap.LAST_RETURNED_TRACK_ID_KEY] == "999"

            try:
                await liquidsoap.track_started(
                    liquidsoap.TrackStartedPayload(path="/missing.mp3", started_at=started_at),
                    session=FakeSession([[]]),
                    redis=redis,
                )
            except HTTPException as error:
                assert error.status_code == 404
            else:
                raise AssertionError("Un chemin inconnu doit produire une erreur HTTP 404.")

    asyncio.run(verify())
    print("SUCCESS: /started enregistre le démarrage réel sans doubler un retry.")


def test_votes_and_creneau_feed_selection_intent():
    import asyncio
    import os
    import sys
    from datetime import timedelta
    from types import SimpleNamespace

    backend_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
    if backend_dir not in sys.path:
        sys.path.insert(0, backend_dir)

    from app.models.track import Creneau, PlayHistory
    from app.schemas.vote import VoteInput
    from app.services.arc_engine import _blended_intent_score
    from app.services.selection_context import get_selection_context

    class FakeScalarResult:
        def __init__(self, items):
            self.items = items

        def scalars(self):
            return self

        def first(self):
            return self.items[0] if self.items else None

    class FakeSession:
        def __init__(self, results):
            self.results = list(results)
            self.added = []

        async def execute(self, stmt):
            return FakeScalarResult(self.results.pop(0))

        def add(self, obj):
            self.added.append(obj)

    class FakePipeline:
        def __init__(self, redis):
            self.redis = redis
            self.keys = []

        def get(self, key):
            self.keys.append(key)

        async def execute(self):
            return [self.redis.values.get(key) for key in self.keys]

    class FakeRedis:
        def __init__(self):
            self.values = {
                "current_track_id": "42",
                "vote:42:listener-1": "5",
                "vote_tags:42:listener-1": "house,disco",
                "vote:42:listener-2": "4",
                "vote_tags:42:listener-2": "house",
                "vote:42:listener-3": "2",
                "vote_tags:42:listener-3": "rock",
            }

        async def get(self, key):
            return self.values.get(key)

        async def smembers(self, key):
            return {"listener-1", "listener-2", "listener-3"}

        def pipeline(self):
            return FakePipeline(self)

    async def verify():
        now = datetime(2026, 1, 1, 12, 0)
        history = PlayHistory(
            id=1, track_id=42, played_at=now, target_energy=3.0, total_votes=0,
        )
        slot = Creneau(
            id=1,
            debut=now - timedelta(minutes=30),
            fin=now + timedelta(minutes=30),
            pseudo="DJ",
            raison="Session",
            tags_focus="jazz,house",
            secret_token="slot-token",
            checkin_ok=True,
            checkin_at=now - timedelta(hours=1),
        )
        session = FakeSession([[slot]])

        alpha, target_energy, target_tags, slot_tags = await get_selection_context(
            session,
            FakeRedis(),
            now=now,
        )
        assert alpha == 0.8
        assert target_energy is None
        assert target_tags == {"house", "disco", "rock"}
        assert slot_tags == {"jazz", "house"}
        assert history.total_votes == 0

        # Legacy payloads containing energie are safely ignored; tags are preserved
        listener_input = VoteInput(energie=4, tags=["house", "disco", "jazz", "funk", "techno"])
        assert listener_input.tags == ["house", "disco", "jazz", "funk", "techno"]
        assert not hasattr(listener_input, "energie")

        audience_favorite = SimpleNamespace(tags="house")
        other_track = SimpleNamespace(tags="rock")
        assert _blended_intent_score(
            audience_favorite, 0.0, None, {"house"}, None
        ) > _blended_intent_score(other_track, 0.0, None, {"house"}, None)
        assert _blended_intent_score(
            other_track, 0.7, None, {"house"}, {"rock"}
        ) > _blended_intent_score(audience_favorite, 0.7, None, {"house"}, {"rock"})

        # Rare voted tag beyond TOP_K=40 by match score is still preserved for Beam Search
        from app.services.arc_engine import algo_prochain_son

        class RareMatrix:
            def get(self, a_id, b_id):
                return 0.55 if b_id == 999 else 0.9

        current = SimpleNamespace(id=1, artiste="Cur", style="Pop", energie=3, bpm=120.0, tags="pop", duration=180.0)
        pool = [
            SimpleNamespace(id=100 + i, artiste=f"A{i}", style="Pop", energie=3, bpm=120.0, tags="pop", play_count=5, last_played_date=None)
            for i in range(55)
        ]
        rare_track = SimpleNamespace(id=999, artiste="Rare", style="Reggae", energie=3, bpm=120.0, tags="reggae", play_count=5, last_played_date=None)
        pool.append(rare_track)
        rare_res = algo_prochain_son(
            current_track=current,
            candidates=pool,
            now=now,
            target_tags={"reggae"},
            matrix=RareMatrix(),
        )
        assert any(tr.id == 999 for tr in rare_res.trajectoire)

        # Weighted target_tags: disco x3 outweighs funk x1
        from app.services.arc_engine import _intent_score

        disco_track = SimpleNamespace(energie=3, tags="disco")
        funk_track = SimpleNamespace(energie=3, tags="funk")
        assert _intent_score(disco_track, target_tags={"disco": 3.0, "funk": 1.0}) == 0.75
        assert _intent_score(funk_track, target_tags={"disco": 3.0, "funk": 1.0}) == 0.25

    asyncio.run(verify())
    print("SUCCESS: Les votes et le focus du créneau alimentent le score Arc.")


def test_arc_reselects_after_missing_first_track():
    import asyncio
    import os
    import sys
    import tempfile
    from types import SimpleNamespace
    from unittest.mock import patch

    backend_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
    if backend_dir not in sys.path:
        sys.path.insert(0, backend_dir)

    from app.models.track import Track
    from app.services.scoring import select_next_track_arc

    class FakeScalarResult:
        def __init__(self, items):
            self.items = items

        def scalars(self):
            return self

        def first(self):
            return self.items[0] if self.items else None

        def all(self):
            return self.items

    class FakeSession:
        def __init__(self, results):
            self.results = list(results)
            self.added = []
            self.commits = 0

        async def execute(self, stmt):
            return FakeScalarResult(self.results.pop(0))

        def add(self, obj):
            self.added.append(obj)

        async def commit(self):
            self.commits += 1

        async def refresh(self, obj):
            pass

    class FakeMatrix:
        size = 1

        def __init__(self):
            self.built_tracks = []

        def matches_catalog(self, tracks):
            return False

        def build(self, tracks):
            self.built_tracks.append(list(tracks))

    async def verify():
        with tempfile.TemporaryDirectory() as temp_dir:
            missing_first_path = os.path.join(temp_dir, "missing-first.mp3")
            valid_second_path = os.path.join(temp_dir, "valid-second.mp3")
            missing_retry_path = os.path.join(temp_dir, "missing-retry.mp3")
            valid_fallback_path = os.path.join(temp_dir, "valid-fallback.mp3")
            for path in (valid_second_path, valid_fallback_path):
                with open(path, "wb") as audio_file:
                    audio_file.write(b"audio")

            reference = Track(
                id=1, titre="Reference", artiste="Artist A", style="House",
                bpm=120.0, energie=3, path=valid_second_path, duration=120.0,
            )
            missing_first = Track(
                id=2, titre="Missing first", artiste="Artist B", style="House",
                bpm=121.0, energie=3, path=missing_first_path, duration=120.0,
                activ=True, is_available=True,
            )
            valid_second = Track(
                id=3, titre="Trajectory second", artiste="Artist C", style="House",
                bpm=122.0, energie=3, path=valid_second_path, duration=120.0,
                activ=True, is_available=True,
            )
            missing_retry = Track(
                id=4, titre="Missing retry", artiste="Artist D", style="House",
                bpm=123.0, energie=3, path=missing_retry_path, duration=120.0,
                activ=True, is_available=True,
            )
            valid_fallback = Track(
                id=5, titre="Recalculated choice", artiste="Artist E", style="House",
                bpm=124.0, energie=3, path=valid_fallback_path, duration=120.0,
                activ=True, is_available=True,
            )
            session = FakeSession([
                [reference],
                ["Artist A"],
                [missing_first, valid_second, missing_retry, valid_fallback],
            ])
            arc_results = [
                SimpleNamespace(trajectoire=[missing_first, valid_second]),
                SimpleNamespace(trajectoire=[missing_retry]),
                SimpleNamespace(trajectoire=[valid_fallback]),
            ]
            candidate_ids = []

            def choose_arc(**kwargs):
                candidate_ids.append({track.id for track in kwargs["candidates"]})
                return arc_results[len(candidate_ids) - 1]

            matrix = FakeMatrix()
            with (
                patch("app.services.arc_engine.algo_prochain_son", side_effect=choose_arc),
                patch("app.services.match_matrix.match_matrix", matrix),
            ):
                selection = await select_next_track_arc(session)

            assert selection is not None
            winner, arc_result = selection
            assert winner.id == valid_fallback.id
            assert arc_result is arc_results[2]
            assert {track.id for track in matrix.built_tracks[0]} == {1, 2, 3, 4, 5}
            assert candidate_ids == [
                {2, 3, 4, 5},
                {3, 4, 5},
                {3, 5},
            ]
            assert missing_first.is_available is False
            assert missing_retry.is_available is False
            assert valid_second.is_available is True
            assert session.commits == 1

    asyncio.run(verify())
    print("SUCCESS: Arc recalcule une trajectoire sans promouvoir un B2 invalide.")


def test_arc_fallback_levels_match_spec():
    import os
    import sys
    from datetime import datetime, timedelta
    from types import SimpleNamespace

    backend_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
    if backend_dir not in sys.path:
        sys.path.insert(0, backend_dir)

    from app.services.arc_engine import _is_eligible, algo_prochain_son
    from app.services.match_matrix import MatchMatrix

    now = datetime(2026, 1, 1, 12, 0)
    played_three_hours_ago = SimpleNamespace(
        id=1,
        artiste="Artist",
        last_played_date=now - timedelta(hours=3),
    )
    assert not _is_eligible(played_three_hours_ago, now, {}, 0, set(), {})
    assert _is_eligible(played_three_hours_ago, now, {}, 1, set(), {})
    assert not _is_eligible(
        played_three_hours_ago, now, {}, 1, set(), {"artist": 2}
    )
    assert not _is_eligible(
        played_three_hours_ago, now, {"artist": 2}, 0, set(), {}
    )

    played_one_hour_ago = SimpleNamespace(
        id=2,
        artiste="Artist",
        last_played_date=now - timedelta(hours=1),
    )
    assert not _is_eligible(played_one_hour_ago, now, {}, 1, set(), {})
    assert _is_eligible(played_one_hour_ago, now, {"artist": 15}, 2, set(), {})
    assert not _is_eligible(played_one_hour_ago, now, {}, 2, {2}, {})

    class FlatMatrix(MatchMatrix):
        def get(self, track_a_id, track_b_id):
            return 0.8

    candidates = [
        SimpleNamespace(
            id=track_id,
            artiste=f"Artist {track_id}",
            last_played_date=now - timedelta(hours=3),
            energie=3,
            style="House",
            nationalite=None,
            play_count=10,
            tags="",
        )
        for track_id in range(10, 15)
    ]
    result = algo_prochain_son(
        current_track=None,
        candidates=candidates,
        now=now,
        recent_artists={},
        recent_artists_short={},
        matrix=FlatMatrix(),
    )
    assert result.fallback_level == 1
    assert len(result.trajectoire) == 2

    current_track = SimpleNamespace(id=99, duration=120.0, outro_cue_sec=None)
    played_one_hour_ago = now - timedelta(hours=1)
    low_match = SimpleNamespace(
        id=20,
        artiste="Artist 20",
        last_played_date=played_one_hour_ago,
        energie=1,
        style="House",
        nationalite=None,
        play_count=10,
        tags="",
    )
    best_match = SimpleNamespace(
        id=21,
        artiste="Artist 21",
        last_played_date=played_one_hour_ago,
        energie=5,
        style="House",
        nationalite=None,
        play_count=10,
        tags="",
    )

    class RankedMatrix(MatchMatrix):
        def get(self, track_a_id, track_b_id):
            return {20: 0.2, 21: 0.9}.get(track_b_id, 0.5)

    survival_result = algo_prochain_son(
        current_track=current_track,
        candidates=[low_match, best_match],
        now=now,
        recent_artists={},
        recent_artists_short={},
        target_energy=1.0,
        matrix=RankedMatrix(),
    )
    assert survival_result.fallback_level == 2
    assert survival_result.trajectoire == [best_match]
    assert survival_result.score == 0.9
    print("SUCCESS: Les replis Arc appliquent cooldown, fenêtre artiste et horizons prévus.")


def test_master_skip_delegates_track_selection_to_liquidsoap():
    import asyncio
    import os
    import sys
    from types import SimpleNamespace
    from unittest.mock import AsyncMock, patch

    backend_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
    if backend_dir not in sys.path:
        sys.path.insert(0, backend_dir)

    from fastapi import HTTPException
    from app.api.v1 import master

    async def verify():
        result = SimpleNamespace(scalars=lambda: SimpleNamespace(all=lambda: []))
        session = SimpleNamespace(execute=AsyncMock(return_value=result))
        skip = AsyncMock(return_value=True)
        with patch.object(master, "request_liquidsoap_skip", new=skip):
            response = await master.on_master_skip(x_api_token=None, session=session)
        assert response == {"status": "skip_requested"}
        skip.assert_awaited_once_with(None)

        with patch.object(master, "request_liquidsoap_skip", new=AsyncMock(return_value=False)):
            try:
                await master.on_master_skip(x_api_token=None, session=session)
            except HTTPException as error:
                assert error.status_code == 503
            else:
                raise AssertionError("Un échec de commande Liquidsoap doit remonter en 503.")

    asyncio.run(verify())
    print("SUCCESS: Le skip ne pré-sélectionne pas un titre et signale l'échec Liquidsoap.")


def test_now_playing_musical_key():
    import asyncio
    from types import SimpleNamespace
    from unittest.mock import AsyncMock, patch

    from app.api.v1.radio import _display_musical_key, get_now_playing_data

    cases = [
        ("A minor", 0.9, "Am"),
        ("C# major", 0.9, "C#"),
        ("Bb minor", 0.9, "Bbm"),
        (None, 0.9, None),
        ("A minor", None, None),
        ("A minor", 0.65, None),
        ("A minor", float("nan"), None),
        ("A minor", 1.1, None),
        ("A unknown", 0.9, None),
    ]
    for key_note, key_strength, expected in cases:
        track = SimpleNamespace(key_note=key_note, key_strength=key_strength)
        assert _display_musical_key(track) == expected

    async def verify():
        track = SimpleNamespace(
            id=42, titre="Live", artiste="A", style="Jazz", bpm=120.0,
            tags="jazz", propose_par="Test", key_note="A minor", key_strength=0.9,
        )
        history_result = SimpleNamespace(all=lambda: [])
        current_result = SimpleNamespace(scalars=lambda: SimpleNamespace(first=lambda: track))
        session = SimpleNamespace(execute=AsyncMock(side_effect=[history_result, current_result]))
        redis = SimpleNamespace(get=AsyncMock(return_value="42"))
        with patch("app.api.v1.radio._load_live_metadata", new_callable=AsyncMock, return_value={}):
            payload = await get_now_playing_data(session, redis)
        assert payload["current"]["musical_key"] == "Am"

    asyncio.run(verify())


def test_youtube_suggestions_and_admin_queue():
    import asyncio
    from types import SimpleNamespace
    from unittest.mock import AsyncMock, patch

    from app.api.v1 import master, radio

    # URL parsing & normalization
    assert radio._parse_youtube_url("https://youtu.be/dQw4w9WgXcQ?si=abc") == (
        "https://www.youtube.com/watch?v=dQw4w9WgXcQ",
        "dQw4w9WgXcQ",
    )
    assert radio._parse_youtube_url("https://music.youtube.com/watch?v=dQw4w9WgXcQ&list=RD") == (
        "https://www.youtube.com/watch?v=dQw4w9WgXcQ",
        "dQw4w9WgXcQ",
    )
    assert radio._parse_youtube_url("https://www.youtube.com/shorts/dQw4w9WgXcQ") == (
        "https://www.youtube.com/watch?v=dQw4w9WgXcQ",
        "dQw4w9WgXcQ",
    )
    for bad_url in (
        "https://vimeo.com/123456789",
        "javascript:alert(1)",
        "https://www.youtube.com/watch?v=short",
    ):
        try:
            radio._parse_youtube_url(bad_url)
        except ValueError:
            pass
        else:
            raise AssertionError(f"URL invalide acceptée : {bad_url}")

    assert radio._normalize_suggestion_tags(" Jazz , reggae , jazz ") == "jazz,reggae"
    assert radio._normalize_suggestion_tags("   ") is None

    async def verify():
        added = []

        class FakeSuggestSession:
            def add(self, obj):
                added.append(obj)

            async def commit(self):
                return None

            async def refresh(self, obj):
                obj.id = 7

        req = SimpleNamespace(client=SimpleNamespace(host="127.0.0.1"), headers={})
        res = await radio.submit_track_suggestion(
            radio.TrackSuggestionInput(youtube_url="https://youtu.be/dQw4w9WgXcQ", tags="Jazz, Reggae"),
            req,
            FakeSuggestSession(),
            None,
        )
        assert res == {
            "ok": True,
            "id": 7,
            "youtube_url": "https://www.youtube.com/watch?v=dQw4w9WgXcQ",
            "tags": "jazz,reggae",
        }
        assert len(added) == 1 and added[0].status == "pending"

        # Private admin routes reject invalid token
        with patch.object(master.settings, "LIQUIDSOAP_API_TOKEN", "secret-token"):
            try:
                await master.list_suggestions(x_api_token="wrong", session=FakeSuggestSession())
            except Exception as exc:
                assert getattr(exc, "status_code", None) == 401
            else:
                raise AssertionError("GET /master/suggestions doit exiger le token admin.")

    asyncio.run(verify())


def test_public_conditional_skip():
    import asyncio
    from types import SimpleNamespace
    from unittest.mock import AsyncMock, patch

    from app.api.v1 import radio

    assert radio._is_public_skip_eligible("rap, typebeat") is True
    assert radio._is_public_skip_eligible("Jazz, Rap, TypeBeat") is True
    assert radio._is_public_skip_eligible("freestyle, typebeat") is True
    assert radio._is_public_skip_eligible("rap") is False
    assert radio._is_public_skip_eligible("freestyle") is False
    assert radio._is_public_skip_eligible("typebeat") is False
    assert radio._is_public_skip_eligible(None) is False

    class LockRedis:
        def __init__(self, current_id="42"):
            self.store = {"current_track_id": current_id}

        async def get(self, key):
            return self.store.get(key)

        async def set(self, key, val, ex=None, nx=False):
            if nx and key in self.store:
                return False
            self.store[key] = val
            return True

        async def delete(self, key):
            self.store.pop(key, None)
            return 1

    def make_session(track):
        res = SimpleNamespace(scalars=lambda: SimpleNamespace(first=lambda: track))
        return SimpleNamespace(execute=AsyncMock(return_value=res))

    async def verify():
        # Non-eligible track -> 403
        non_eligible = SimpleNamespace(id=10, tags="rap,jazz")
        try:
            await radio.public_skip(make_session(non_eligible), LockRedis("10"))
        except Exception as exc:
            assert getattr(exc, "status_code", None) == 403
        else:
            raise AssertionError("Un morceau sans rap+typebeat doit être refusé en 403.")

        # Eligible track -> 1st skip succeeds, 2nd simultaneous/chained skip blocked (429/409)
        eligible = SimpleNamespace(id=42, tags="rap,typebeat")
        r = LockRedis("42")
        with patch("app.api.v1.master.execute_skip_with_fx", new_callable=AsyncMock, return_value={"status": "skip_requested"}) as skip_mock:
            ok = await radio.public_skip(make_session(eligible), r)
            assert ok == {"status": "skip_requested"}
            assert skip_mock.await_count == 1

            # Cooldown blocks chained skip
            try:
                await radio.public_skip(make_session(eligible), r)
            except Exception as exc:
                assert getattr(exc, "status_code", None) == 429
            else:
                raise AssertionError("Un skip en chaîne doit être bloqué en 429.")

            # Even after cooldown expires, same track lock blocks duplicate skip on same track
            r.store.pop("public_skip_cooldown", None)
            try:
                await radio.public_skip(make_session(eligible), r)
            except Exception as exc:
                assert getattr(exc, "status_code", None) == 409
            else:
                raise AssertionError("Un deuxième skip sur le même morceau doit être bloqué en 409.")

    asyncio.run(verify())


def test_live_metadata_and_vote_ws_broadcast():
    import asyncio
    import os
    import sys
    from datetime import datetime, timedelta
    from types import SimpleNamespace
    from unittest.mock import AsyncMock, patch

    backend_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
    if backend_dir not in sys.path:
        sys.path.insert(0, backend_dir)

    from fastapi import Response
    from app.api.v1 import radio, votes
    from app.schemas.vote import VoteInput

    class FakePipe:
        def __init__(self, store):
            self.store = store
            self.keys = []

        def get(self, key):
            self.keys.append(key)

        async def execute(self):
            return [self.store.get(k) for k in self.keys]

    class FakeRedis:
        def __init__(self):
            self.store = {"current_track_id": "42", "next_projection_tags": "jazz,funk"}
            self.sets = {}

        async def incr(self, k):
            self.store[k] = int(self.store.get(k, 0)) + 1
            return self.store[k]

        async def expire(self, k, t):
            self.expired_calls = getattr(self, "expired_calls", [])
            self.expired_calls.append((k, t))
            return True

        async def get(self, k):
            return self.store.get(k)

        async def set(self, k, v, ex=None):
            self.store[k] = str(v)
            return True

        async def delete(self, k):
            self.store.pop(k, None)
            return 1

        async def ttl(self, k):
            return 600 if k in self.store else -2

        async def sadd(self, k, v):
            self.sets.setdefault(k, set()).add(v)

        async def srem(self, k, *values):
            s = self.sets.get(k, set())
            for v in values:
                s.discard(v)

        async def smembers(self, k):
            return self.sets.get(k, set())

        def pipeline(self):
            return FakePipe(self.store)

    class FakeSession:
        def __init__(self, rows, creneau=None):
            self.rows = rows
            self.creneau = creneau
            self.calls = 0

        async def execute(self, _stmt):
            self.calls += 1
            if self.calls == 1:
                return SimpleNamespace(all=lambda: self.rows)
            return SimpleNamespace(scalars=lambda: SimpleNamespace(first=lambda: self.creneau))

    async def verify():
        redis = FakeRedis()
        now = datetime.utcnow()
        track = SimpleNamespace(
            id=42, titre="Live", artiste="A", style="Jazz", bpm=120.0, tags="jazz",
            propose_par="Test", key_note="A minor", key_strength=0.9,
        )
        creneau = SimpleNamespace(
            raison="Soirée Jazz",
            tags_focus="jazz, fusion",
            checkin_ok=True,
            checkin_at=now - timedelta(minutes=10),
            debut=now - timedelta(minutes=5),
            fin=now + timedelta(minutes=30),
        )
        broadcasts = []

        async def fake_broadcast(payload):
            broadcasts.append(payload)

        with patch.object(votes.manager, "broadcast", side_effect=fake_broadcast):
            req_tag_only = SimpleNamespace(client=SimpleNamespace(host="127.0.0.1"), cookies={"radio_sid": "s0"})
            tag_only_summary = await votes.submit_vote(
                VoteInput(tags=["jazz"]), req_tag_only, Response(), redis
            )
            assert tag_only_summary.target_energy is None
            assert tag_only_summary.total_votes == 1

            req = SimpleNamespace(client=SimpleNamespace(host="127.0.0.1"), cookies={"radio_sid": "s1"})
            await votes.submit_vote(VoteInput(energie=4, tags=["techno", "house"]), req, Response(), redis)

        assert broadcasts[-1] == {
            "event": "votes_updated",
            "track_id": 42,
            "votes_consideres": 2,
            "audience_tags": ["house", "jazz", "techno"],
            "audience_tag_counts": [
                {"tag": "house", "count": 1},
                {"tag": "jazz", "count": 1},
                {"tag": "techno", "count": 1},
            ],
            "audience_energy_delta": None,
            "energy_up_count": 0,
            "energy_down_count": 0,
            "arc_tags": ["jazz", "funk"],
            "projection_tags": ["house", "jazz", "techno"],
        }

        payload = await radio.get_now_playing_data(FakeSession([(track, now)], creneau=creneau), redis)
        assert payload["current"]["musical_key"] == "Am"
        assert payload["current"]["played_at"].endswith("+00:00")
        assert payload["server_time"].endswith("+00:00")
        assert radio._effective_duration(SimpleNamespace(duration=210.0, intro_cue_sec=10.0, outro_cue_sec=190.0)) == 182.5
        assert radio._effective_duration(SimpleNamespace(duration=210.0, intro_cue_sec=None, outro_cue_sec=None)) == 210.0
        assert payload["votes_consideres"] == 2
        assert payload["arc_tags"] == ["jazz", "funk"]
        assert payload["audience_tags"] == ["house", "jazz", "techno"]
        assert payload["audience_tag_counts"] == [
            {"tag": "house", "count": 1},
            {"tag": "jazz", "count": 1},
            {"tag": "techno", "count": 1},
        ]
        assert payload["energy_up_count"] == 0
        assert payload["energy_down_count"] == 0
        assert payload["audience_energy_delta"] is None
        assert payload["projection_tags"] == ["house", "jazz", "techno"]
        assert payload["creneau_actif"] == {
            "actif": True,
            "en_cours": True,
            "debut": creneau.debut.isoformat() + "Z",
            "raison": "Soirée Jazz",
            "focus_tags": ["jazz", "fusion"],
        }

        # Pre-ramp banner: hidden at T-20 min, visible with en_cours=False at T-5 min
        far_creneau = SimpleNamespace(
            raison="Bientôt",
            tags_focus="reggae",
            checkin_ok=True,
            checkin_at=datetime.utcnow() - timedelta(minutes=10),
            debut=datetime.utcnow() + timedelta(minutes=20),
            fin=datetime.utcnow() + timedelta(minutes=80),
        )
        far_payload = await radio.get_now_playing_data(FakeSession([(track, now)], creneau=far_creneau), redis)
        assert far_payload["creneau_actif"] is None

        near_creneau = SimpleNamespace(
            raison="Bientôt",
            tags_focus="reggae",
            checkin_ok=True,
            checkin_at=datetime.utcnow() - timedelta(minutes=10),
            debut=datetime.utcnow() + timedelta(minutes=5),
            fin=datetime.utcnow() + timedelta(minutes=65),
        )
        near_payload = await radio.get_now_playing_data(FakeSession([(track, now)], creneau=near_creneau), redis)
        assert near_payload["creneau_actif"]["actif"] is True
        assert near_payload["creneau_actif"]["en_cours"] is False

        me = await votes.get_my_active_vote(req, redis)
        assert me == {"energie": None, "tags": ["house", "techno"], "ttl_sec": 600}

        with patch.object(votes.manager, "broadcast", side_effect=fake_broadcast):
            cleared = await votes.clear_my_active_vote(req, redis)
            assert cleared.total_votes == 1
        me_after = await votes.get_my_active_vote(req, redis)
        assert me_after == {"energie": None, "tags": [], "ttl_sec": 0}

        # Legacy active_vote_choice keys in Redis (from before energy-vote removal) are ignored
        # and tag votes still persist across track changes (10-min TTL)
        rel_redis = FakeRedis()
        rel_redis.store["current_track_energie"] = "5"
        rel_redis.store["active_vote_choice:legacy-only"] = "4"
        rel_redis.sets[votes.ACTIVE_VOTERS_KEY] = {"legacy-only"}
        with patch.object(votes.manager, "broadcast", side_effect=fake_broadcast):
            req_up = SimpleNamespace(client=SimpleNamespace(host="127.0.0.1"), cookies={"radio_sid": "r-up"})
            res_up = await votes.submit_vote(VoteInput(tags=["disco"]), req_up, Response(), rel_redis)
            assert res_up.target_energy is None
            assert res_up.total_votes == 1
            assert "legacy-only" not in rel_redis.sets[votes.ACTIVE_VOTERS_KEY]

            # Vote persists across track changes (10-min TTL) even if track_id changes
            rel_redis.store["current_track_id"] = "99"
            persisted = await votes.submit_vote(
                VoteInput(tags=["house"], track_id=42), req_up, Response(), rel_redis
            )
            assert persisted.track_id == 99
            assert persisted.total_votes == 1

            # Rate-limit is isolated per session on shared IP
            ip_hash = votes._hash_ip_daily("127.0.0.1")
            rel_redis.store[f"rate_vote:{ip_hash}:r-up"] = votes.RATE_LIMIT_MAX_PER_MIN
            try:
                await votes.submit_vote(VoteInput(tags=["jazz"], track_id=99), req_up, Response(), rel_redis)
            except Exception as exc:
                assert getattr(exc, "status_code", None) == 429
            else:
                raise AssertionError("Une session dépassant RATE_LIMIT_MAX_PER_MIN doit être bloquée en 429.")

            other_same_ip = SimpleNamespace(client=SimpleNamespace(host="127.0.0.1"), cookies={"radio_sid": "other-session"})
            ok_other = await votes.submit_vote(VoteInput(tags=["jazz"], track_id=99), other_same_ip, Response(), rel_redis)
            assert ok_other.total_votes == 2

            # Up to 5 voted tags are returned in broadcasts
            await votes.submit_vote(
                VoteInput(tags=["afro", "disco", "funk", "house", "jazz", "rock"], track_id=99),
                other_same_ip,
                Response(),
                rel_redis,
            )
            assert broadcasts[-1]["audience_tags"] == ["house", "afro", "disco", "funk", "jazz"]

            # Créneau UTC conversion, 12h-00h Paris window, 7-day horizon, and overlap guard
            from zoneinfo import ZoneInfo
            from app.api.v1 import creneaux

            paris_zone = ZoneInfo("Europe/Paris")
            tomorrow_paris = (datetime.now(paris_zone) + timedelta(days=1)).replace(
                hour=20, minute=0, second=0, microsecond=0
            )
            creneau_payload = creneaux.CreneauCreate(
                debut=tomorrow_paris,
                fin=tomorrow_paris + timedelta(hours=1),
                pseudo="Test",
                raison="Test UTC",
                tags_focus=[],
            )

            class FakeCreneauSession:
                def __init__(self, existing=None):
                    self.existing = existing
                    self.added = []

                async def execute(self, _stmt):
                    return SimpleNamespace(scalars=lambda: SimpleNamespace(first=lambda: self.existing, all=lambda: []))

                def add(self, obj):
                    self.added.append(obj)

                async def commit(self):
                    return None

                async def refresh(self, obj):
                    obj.id = 1

            created = await creneaux.create_creneau(creneau_payload, None, None, FakeCreneauSession(), None)
            expected_utc_debut = tomorrow_paris.astimezone(timezone.utc).replace(tzinfo=None).isoformat() + "Z"
            assert created["debut"] == expected_utc_debut

            try:
                await creneaux.create_creneau(creneau_payload, None, None, FakeCreneauSession(existing=object()), None)
            except Exception as exc:
                assert getattr(exc, "status_code", None) == 409
            else:
                raise AssertionError("Un créneau chevauchant doit être rejeté en 409.")

            # Morning slot (< 12h00 Paris) and >7-day slot must be rejected (400)
            morning_paris = (datetime.now(paris_zone) + timedelta(days=1)).replace(hour=10, minute=0, second=0, microsecond=0)
            for bad_payload in (
                creneaux.CreneauCreate(debut=morning_paris, fin=morning_paris + timedelta(hours=1), pseudo="T", raison="Matin", tags_focus=[]),
                creneaux.CreneauCreate(debut=tomorrow_paris + timedelta(days=8), fin=tomorrow_paris + timedelta(days=8, hours=1), pseudo="T", raison="Loin", tags_focus=[]),
            ):
                try:
                    await creneaux.create_creneau(bad_payload, None, None, FakeCreneauSession(), None)
                except Exception as exc:
                    assert getattr(exc, "status_code", None) == 400
                else:
                    raise AssertionError("Créneau hors 12h-00h ou >7j doit être refusé en 400.")

            # Liquidsoap annotate: URI formatting
            from app.api.v1 import liquidsoap

            annotated_track = SimpleNamespace(
                id=77,
                titre="Annotated",
                path="/media/music/annotated.mp3",
                bpm=124.5,
                camelot="8A",
                intro_calme=True,
                tags="house, funk",
                centroid_in=1450.2,
                centroid_out=3210.8,
                onset_rate_in=2.1,
                onset_rate_out=3.8,
                ticks=[0.3, 0.8, 1.3, 1.8, 4.1, 4.6, 5.1, 5.6, 182.2],
                intro_cue_sec=4.2,
                outro_cue_sec=180.0,
                duration=200.0,
            )
            uri = liquidsoap._format_liquidsoap_uri(annotated_track)
            assert uri == (
                'annotate:radio_bpm="124.5",radio_camelot="8A",'
                'radio_intro_calme="true",radio_tags="house, funk",'
                'liq_cross_duration="8.0",'
                'radio_centroid_in="1450.2",radio_centroid_out="3210.8",'
                'radio_onset_in="2.1",radio_onset_out="3.8",'
                'liq_cue_in="4.1",liq_cue_out="180.0":'
                '/media/music/annotated.mp3'
            )

            # Electronic track without outro_cue_sec anticipates exit in last 20% (~85%)
            electro_no_outro = SimpleNamespace(
                id=79,
                titre="TechnoSet",
                path="/media/music/techno.mp3",
                tags="techno",
                duration=240.0,
                intro_cue_sec=18.0,
                outro_cue_sec=None,
                ticks=[0.0] * 16 + [18.2] + [0.0] * 3 + [203.6],
            )
            e_in, e_out = liquidsoap.compute_effective_cues(electro_no_outro)
            assert e_in == 18.2
            assert e_out == 203.6
            assert radio._effective_duration(electro_no_outro) == 185.4

            # Non-electronic track without outro_cue_sec is never cut early
            jazz_track = SimpleNamespace(
                id=80,
                titre="JazzStandard",
                path="/media/music/jazz.mp3",
                tags="jazz",
                duration=240.0,
                intro_cue_sec=None,
                outro_cue_sec=None,
                ticks=None,
            )
            assert liquidsoap.compute_effective_cues(jazz_track) == (None, None)
            assert radio._effective_duration(jazz_track) == 240.0

            short_tail_track = SimpleNamespace(
                id=78,
                titre="ShortTail",
                path="/media/music/short_tail.mp3",
                intro_cue_sec=0.2,
                outro_cue_sec=198.5,
                duration=200.0,
            )
            assert liquidsoap._format_liquidsoap_uri(short_tail_track) == "/media/music/short_tail.mp3"

            # Arc X=3 projection tags should rank across all [B1, B2, B3] tracks, not just B1
            b1 = SimpleNamespace(tags="afro, jazz, rock")
            b2 = SimpleNamespace(tags="disco, funk")
            b3 = SimpleNamespace(tags="disco, funk, house")
            assert liquidsoap._compute_arc_projection_tags([b1, b2, b3]) == ["disco", "funk", "afro"]

    asyncio.run(verify())
    print("SUCCESS: /now-playing et /ws exposent votes_consideres, projection_tags et creneau_actif.")


def test_creneau_accostage_prioritizes_slot_track_on_b1():
    from types import SimpleNamespace
    from app.services.arc_engine import ALPHA_CRENEAU, algo_prochain_son

    class FakeMatrix:
        def __init__(self, scores):
            self._scores = scores

        def get(self, a_id, b_id):
            return self._scores.get((a_id, b_id), 0.5)

    track_a = SimpleNamespace(id=1, titre="A", artiste="ArtA", tags="dnb", style="electro", nationalite="fr", play_count=10, last_played_date=None)
    off_theme = SimpleNamespace(id=2, titre="OffTheme", artiste="ArtB", tags="rap", style="rap", nationalite="us", play_count=10, last_played_date=None)
    on_theme = SimpleNamespace(id=3, titre="OnTheme", artiste="ArtC", tags="techno", style="electro", nationalite="de", play_count=10, last_played_date=None)
    backup_1 = SimpleNamespace(id=4, titre="OnTheme2", artiste="ArtD", tags="techno", style="electro", nationalite="uk", play_count=10, last_played_date=None)
    backup_2 = SimpleNamespace(id=5, titre="OnTheme3", artiste="ArtE", tags="techno", style="electro", nationalite="jp", play_count=10, last_played_date=None)

    mm = FakeMatrix({
        (1, 2): 0.83,
        (1, 3): 0.48,
        (1, 4): 0.48,
        (1, 5): 0.48,
        (2, 3): 0.50,
        (3, 4): 0.80,
        (4, 5): 0.80,
    })
    res = algo_prochain_son(
        current_track=track_a,
        candidates=[track_a, off_theme, on_theme, backup_1, backup_2],
        alpha=ALPHA_CRENEAU,
        slot_tags={"techno"},
        matrix=mm,
    )
    assert res.trajectoire and res.trajectoire[0].id in {3, 4, 5}, f"Attendu titre techno en B1, obtenu {res.trajectoire[0].titre}"


if __name__ == "__main__":
    test_scoring()
    test_empty_slot_tags_do_not_dilute_audience_intent()
    test_arc_tag_fatigue_penalizes_repeated_non_voted_tags()
    test_match_matrix_detects_catalog_changes()
    test_next_selection_failures_are_not_success_paths()
    test_next_selection_is_reserved_until_started()
    test_file_availability_and_jit_disqualification()
    test_real_backend_scoring_catalog_sync_and_votes()
    test_play_history_is_recorded_when_track_starts()
    test_votes_and_creneau_feed_selection_intent()
    test_arc_reselects_after_missing_first_track()
    test_arc_fallback_levels_match_spec()
    test_master_skip_delegates_track_selection_to_liquidsoap()
    test_now_playing_musical_key()
    test_youtube_suggestions_and_admin_queue()
    test_public_conditional_skip()
    test_live_metadata_and_vote_ws_broadcast()
    test_creneau_accostage_prioritizes_slot_track_on_b1()
