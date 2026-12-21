import asyncio
from pathlib import Path
import sys
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from fastapi import HTTPException

from app.api.v1 import liquidsoap, master
from app.services import liquidsoap_control


class FakeResult:
    def __init__(self, value):
        self.value = value

    def scalars(self):
        return self

    def first(self):
        return self.value

    def all(self):
        return self.value


class FakeSession:
    async def execute(self, _statement):
        return FakeResult(self.fx)


class FakeReader:
    def __init__(self, response: bytes):
        self.lines = response.splitlines(keepends=True)

    async def readline(self) -> bytes:
        return self.lines.pop(0) if self.lines else b""


class FakeWriter:
    def __init__(self):
        self.payload = None
        self.closed = False

    def write(self, payload: bytes):
        self.payload = payload

    async def drain(self):
        return None

    def close(self):
        self.closed = True

    async def wait_closed(self):
        return None


def test_liquidsoap_queue_requires_acknowledgement():
    async def verify():
        writer = FakeWriter()
        with (
            patch.object(liquidsoap_control, "is_fx_file_available", return_value=True),
            patch.object(
                liquidsoap_control.asyncio,
                "open_connection",
                new=AsyncMock(return_value=(FakeReader(b"17\r\nEND\r\n"), writer)),
            ),
        ):
            assert await liquidsoap_control.enqueue_liquidsoap_fx(
                "manual_fx", "/media/fx/test.mp3"
            )
        assert writer.payload == b"manual_fx.push /media/fx/test.mp3\n"
        assert writer.closed

        with (
            patch.object(liquidsoap_control, "is_fx_file_available", return_value=True),
            patch.object(
                liquidsoap_control.asyncio,
                "open_connection",
                new=AsyncMock(return_value=(FakeReader(b"unknown command\nEND\n"), FakeWriter())),
            ),
        ):
            assert not await liquidsoap_control.enqueue_liquidsoap_fx(
                "transition_fx", "/media/fx/test.mp3"
            )

    asyncio.run(verify())


def test_manual_fx_is_queued_and_failures_are_reported():
    async def verify():
        fx = SimpleNamespace(
            id=3,
            name="Backspin",
            path="/media/fx/backspin.mp3",
            is_available=True,
        )
        session = FakeSession()
        session.fx = fx

        with (
            patch.object(master, "_verify_master_token"),
            patch.object(master, "is_fx_file_available", return_value=True),
            patch.object(master, "enqueue_liquidsoap_fx", new=AsyncMock(return_value=True)) as enqueue,
            patch.object(master.manager, "broadcast", new=AsyncMock()),
        ):
            result = await master.trigger_fx(3, x_api_token=None, session=session)
        assert result["status"] == "queued"
        enqueue.assert_awaited_once_with("manual_fx", fx.path)

        with (
            patch.object(master, "_verify_master_token"),
            patch.object(master, "is_fx_file_available", return_value=True),
            patch.object(master, "enqueue_liquidsoap_fx", new=AsyncMock(return_value=False)),
        ):
            try:
                await master.trigger_fx(3, x_api_token=None, session=session)
            except HTTPException as error:
                assert error.status_code == 503
            else:
                raise AssertionError("Un échec de Liquidsoap doit remonter en HTTP 503.")

        with (
            patch.object(master, "_verify_master_token"),
            patch.object(master, "is_fx_file_available", return_value=False),
        ):
            try:
                await master.trigger_fx(3, x_api_token=None, session=session)
            except HTTPException as error:
                assert error.status_code == 409
            else:
                raise AssertionError("Un FX indisponible ne doit pas être mis en file.")

    asyncio.run(verify())


def test_next_track_queues_automatic_fx_at_transition():
    class FakeRedis:
        async def get(self, _key):
            return None

        async def set(self, _key, _value, ex=None, nx=False):
            return True

    async def verify():
        track = SimpleNamespace(id=12, titre="Next", path="/media/music/next.mp3")
        arc_result = SimpleNamespace(score=0.8, fallback_level=0, hard_cut_fx=True)
        queue_fx = AsyncMock()
        with (
            patch.object(liquidsoap.settings, "LIQUIDSOAP_API_TOKEN", ""),
            patch.object(
                liquidsoap,
                "get_selection_context",
                new=AsyncMock(return_value=(0.0, None, set(), set())),
            ),
            patch.object(
                liquidsoap,
                "select_next_track_arc",
                new=AsyncMock(return_value=(track, arc_result)),
            ),
            patch.object(liquidsoap, "check_track_file_exists", return_value=True),
            patch.object(liquidsoap, "_queue_transition_fx", new=queue_fx),
        ):
            response = await liquidsoap.get_next_track(
                x_api_token=None, session=None, redis=FakeRedis()
            )

        assert response == f"{track.path}\n"
        assert queue_fx.await_count == 1
        assert queue_fx.await_args.args[0] is None
        assert queue_fx.await_args.args[2] is track
        assert queue_fx.await_args.kwargs == {"hard_cut": True}

    asyncio.run(verify())


def test_automatic_transition_queues_only_selected_available_fx():
    class FakeRedis:
        async def get(self, _key):
            return b"7"

    class QuerySession:
        def __init__(self, results):
            self.results = iter(results)

        async def execute(self, _statement):
            return next(self.results)

    async def verify():
        track_a = SimpleNamespace(id=7, bpm=120.0)
        track_b = SimpleNamespace(id=8, bpm=124.0)
        fx = SimpleNamespace(path="/media/fx/backspin.mp3", name="Backspin")
        plan = SimpleNamespace(fx_path=fx.path, fx_name=fx.name)
        session = QuerySession([FakeResult(track_a), FakeResult([fx])])
        with (
            patch.object(liquidsoap, "is_fx_file_available", return_value=True),
            patch.object(
                liquidsoap,
                "algo_prochaine_transition",
                return_value=plan,
            ) as select_fx,
            patch.object(
                liquidsoap,
                "enqueue_liquidsoap_fx",
                new=AsyncMock(return_value=True),
            ) as enqueue,
        ):
            await liquidsoap._queue_transition_fx(
                session, FakeRedis(), track_b, hard_cut=True
            )

        select_fx.assert_called_once_with(track_a, track_b, [fx], hard_cut=True)
        enqueue.assert_awaited_once_with("transition_fx", fx.path)

    asyncio.run(verify())


if __name__ == "__main__":
    test_liquidsoap_queue_requires_acknowledgement()
    test_manual_fx_is_queued_and_failures_are_reported()
    test_next_track_queues_automatic_fx_at_transition()
    test_automatic_transition_queues_only_selected_available_fx()
