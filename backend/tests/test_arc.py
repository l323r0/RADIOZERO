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




def run_all():
    test_scoring()
    test_empty_slot_tags_do_not_dilute_audience_intent()
    test_arc_tag_fatigue_penalizes_repeated_non_voted_tags()
    test_match_matrix_detects_catalog_changes()
    test_votes_and_creneau_feed_selection_intent()
    test_arc_reselects_after_missing_first_track()
    test_arc_fallback_levels_match_spec()
    test_creneau_accostage_prioritizes_slot_track_on_b1()


if __name__ == "__main__":
    run_all()
