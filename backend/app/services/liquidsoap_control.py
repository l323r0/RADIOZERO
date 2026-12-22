import asyncio
import logging
import os

logger = logging.getLogger("radio.liquidsoap_control")

FX_DIRECTORY = "/media/fx"
MAX_TELNET_RESPONSE_LINES = 16


def is_fx_file_available(path: str) -> bool:
    if not path or "\n" in path or "\r" in path:
        return False

    fx_root = os.path.realpath(FX_DIRECTORY)
    resolved_path = os.path.realpath(path)
    try:
        if os.path.commonpath((fx_root, resolved_path)) != fx_root:
            return False
    except ValueError:
        return False

    return os.path.isfile(resolved_path)


async def _read_telnet_response(reader: asyncio.StreamReader) -> bytes:
    response = []
    for _ in range(MAX_TELNET_RESPONSE_LINES):
        line = await asyncio.wait_for(reader.readline(), timeout=2.0)
        if not line:
            break
        response.append(line)
        if line.strip() == b"END":
            return b"".join(response)
    raise ValueError("Réponse Telnet Liquidsoap incomplète.")


async def request_liquidsoap_skip(fx_path: str | None) -> bool:
    if fx_path and not is_fx_file_available(fx_path):
        logger.warning("[Liquidsoap Skip] FX absent ou invalide; skip sans FX.")
        fx_path = None

    writer = None
    try:
        reader, writer = await asyncio.wait_for(
            asyncio.open_connection("liquidsoap", 1234),
            timeout=2.0,
        )
        argument = f" {os.path.realpath(fx_path)}" if fx_path else ""
        writer.write(f"radio.skip{argument}\n".encode("utf-8"))
        await writer.drain()
        response = await _read_telnet_response(reader)
    except (OSError, asyncio.TimeoutError, asyncio.IncompleteReadError, ValueError) as err:
        logger.warning("[Liquidsoap Skip] Impossible de transmettre le skip : %s", err)
        return False
    finally:
        if writer is not None:
            writer.close()
            try:
                await writer.wait_closed()
            except OSError as err:
                logger.debug("[Liquidsoap Skip] Fermeture de connexion Telnet : %s", err)

    lines = response.decode("utf-8", errors="replace").splitlines()
    if not lines or lines[0].strip() != "Done.":
        logger.warning("[Liquidsoap Skip] Réponse inattendue : %r", response)
        return False

    logger.info("[Liquidsoap Skip] Skip accepté%s.", " avec FX" if fx_path else " sans FX")
    return True
