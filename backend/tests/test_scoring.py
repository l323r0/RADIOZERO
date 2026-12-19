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
                    "vote:42:1.1.1.1": "5",
                    "vote:42:2.2.2.2": "3",
                }

            async def get(self, key):
                return self.store.get(key)

            async def smembers(self, key):
                return {"1.1.1.1", "2.2.2.2"}

            def pipeline(self):
                return FakePipe(self.store, [])

        sess_votes = FakeSession([[history_row]])
        asyncio.run(_consolidate_outgoing_votes(sess_votes, FakeRedis()))
        assert history_row.total_votes == 2
        assert history_row.target_energy == 4.0

    print("SUCCESS: Anti-repetition artiste, catalog_sync (FX) et consolidation des votes valides.")


if __name__ == "__main__":
    test_scoring()
    test_file_availability_and_jit_disqualification()
    test_real_backend_scoring_catalog_sync_and_votes()
