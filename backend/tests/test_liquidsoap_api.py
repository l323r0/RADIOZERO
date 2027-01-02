from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import sys
from pathlib import Path
from typing import Optional

if str(Path(__file__).resolve().parent) not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_arc import MockTrack, compute_v1_score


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




def run_all():
    test_next_selection_failures_are_not_success_paths()
    test_next_selection_is_reserved_until_started()
    test_file_availability_and_jit_disqualification()
    test_real_backend_scoring_catalog_sync_and_votes()
    test_play_history_is_recorded_when_track_starts()


if __name__ == "__main__":
    run_all()
