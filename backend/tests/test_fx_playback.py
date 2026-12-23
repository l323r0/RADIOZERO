import asyncio
from pathlib import Path
import sys
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from fastapi import HTTPException
from sqlalchemy.exc import SQLAlchemyError

from app.api.v1 import liquidsoap, master
from app.services import liquidsoap_control


class FakeResult:
    def __init__(self, value):
        self.value = value

    def scalars(self):
        return self

    def all(self):
        return self.value


class FakeSession:
    def __init__(self, fx):
        self.fx = fx

    async def execute(self, _statement):
        if isinstance(self.fx, Exception):
            raise self.fx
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


def test_skip_requires_acknowledgement_and_invalid_fx_does_not_block_it():
    async def verify():
        writer = FakeWriter()
        with (
            patch.object(liquidsoap_control, "is_fx_file_available", return_value=True),
            patch.object(
                liquidsoap_control.asyncio,
                "open_connection",
                new=AsyncMock(return_value=(FakeReader(b"Done.\r\nEND\r\n"), writer)),
            ),
        ):
            assert await liquidsoap_control.request_liquidsoap_skip("/media/fx/test.mp3")
        assert writer.payload == b"radio.skip /media/fx/test.mp3\n"
        assert writer.closed

        writer = FakeWriter()
        with (
            patch.object(liquidsoap_control, "is_fx_file_available", return_value=False),
            patch.object(
                liquidsoap_control.asyncio,
                "open_connection",
                new=AsyncMock(return_value=(FakeReader(b"Done.\nEND\n"), writer)),
            ),
        ):
            assert await liquidsoap_control.request_liquidsoap_skip("/media/fx/missing.mp3")
        assert writer.payload == b"radio.skip\n"

        with patch.object(
            liquidsoap_control.asyncio,
            "open_connection",
            new=AsyncMock(return_value=(FakeReader(b"unknown command\nEND\n"), FakeWriter())),
        ):
            assert not await liquidsoap_control.request_liquidsoap_skip(None)

    asyncio.run(verify())


def test_manual_fx_endpoint_is_disabled():
    async def verify():
        with patch.object(master, "_verify_master_token"):
            try:
                await master.trigger_fx(3, x_api_token=None)
            except HTTPException as error:
                assert error.status_code == 410
                assert "skip" in error.detail
            else:
                raise AssertionError("Un FX manuel ne doit pas être déclenché sans skip.")

    asyncio.run(verify())


def test_next_track_never_queues_fx_even_for_hard_cut():
    class FakeRedis:
        async def get(self, _key):
            return None

        async def set(self, _key, _value, ex=None, nx=False):
            return True

    async def verify():
        track = SimpleNamespace(id=12, titre="Next", path="/media/music/next.mp3")
        for hard_cut in (False, True):
            arc_result = SimpleNamespace(score=0.8, fallback_level=0, hard_cut_fx=hard_cut)
            session = SimpleNamespace(execute=AsyncMock())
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
            ):
                response = await liquidsoap.get_next_track(
                    x_api_token=None, session=session, redis=FakeRedis()
                )
            assert response == f"{track.path}\n"
            session.execute.assert_not_awaited()

    asyncio.run(verify())


def test_skip_attempts_available_fx_and_still_skips_if_none_or_database_fails():
    async def verify():
        fx = SimpleNamespace(path="/media/fx/test.mp3")
        for available, expected in ((True, fx.path), (False, None)):
            skip = AsyncMock(return_value=True)
            with (
                patch.object(master, "is_fx_file_available", return_value=available),
                patch.object(master, "request_liquidsoap_skip", new=skip),
            ):
                result = await master.on_master_skip(
                    x_api_token=None, session=FakeSession([fx])
                )
            assert result["status"] == "skip_requested"
            skip.assert_awaited_once_with(expected)

        skip = AsyncMock(return_value=True)
        with patch.object(master, "request_liquidsoap_skip", new=skip):
            result = await master.on_master_skip(
                x_api_token=None, session=FakeSession(SQLAlchemyError("test"))
            )
        assert result["status"] == "skip_requested"
        skip.assert_awaited_once_with(None)

        with patch.object(master, "request_liquidsoap_skip", new=AsyncMock(return_value=False)):
            try:
                await master.on_master_skip(x_api_token=None, session=FakeSession([]))
            except HTTPException as error:
                assert error.status_code == 503
            else:
                raise AssertionError("Un échec de skip doit remonter en HTTP 503.")

        with patch.object(master.settings, "LIQUIDSOAP_API_TOKEN", "secret-token"):
            try:
                await master.on_master_skip(x_api_token="wrong", session=FakeSession([]))
            except HTTPException as error:
                assert error.status_code == 401
            else:
                raise AssertionError("Un skip sans token valide doit être refusé en HTTP 401.")

    asyncio.run(verify())


if __name__ == "__main__":
    test_skip_requires_acknowledgement_and_invalid_fx_does_not_block_it()
    test_manual_fx_endpoint_is_disabled()
    test_next_track_never_queues_fx_even_for_hard_cut()
    test_skip_attempts_available_fx_and_still_skips_if_none_or_database_fails()
