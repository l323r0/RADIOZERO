from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Optional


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




def run_all():
    test_master_skip_delegates_track_selection_to_liquidsoap()
    test_now_playing_musical_key()
    test_youtube_suggestions_and_admin_queue()
    test_public_conditional_skip()
    test_live_metadata_and_vote_ws_broadcast()


if __name__ == "__main__":
    run_all()
