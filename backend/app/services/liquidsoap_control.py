import asyncio
import logging
import os
from typing import Literal

logger = logging.getLogger("radio.liquidsoap_control")

FX_QUEUE_ID = Literal["manual_fx", "transition_fx"]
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


async def enqueue_liquidsoap_fx(queue_id: FX_QUEUE_ID, path: str) -> bool:
    if not is_fx_file_available(path):
        logger.warning("[Liquidsoap FX] Refus de mettre en file un chemin FX absent ou invalide.")
        return False

    writer = None
    try:
        reader, writer = await asyncio.wait_for(
            asyncio.open_connection("liquidsoap", 1234),
            timeout=2.0,
        )
        writer.write(f"{queue_id}.push {os.path.realpath(path)}\n".encode("utf-8"))
        await writer.drain()
        response = await _read_telnet_response(reader)
    except (OSError, asyncio.TimeoutError, asyncio.IncompleteReadError, ValueError) as err:
        logger.warning("[Liquidsoap FX] Impossible d'ajouter le FX à la file %s : %s", queue_id, err)
        return False
    finally:
        if writer is not None:
            writer.close()
            try:
                await writer.wait_closed()
            except OSError as err:
                logger.debug("[Liquidsoap FX] Fermeture de connexion Telnet : %s", err)

    request_id = response.decode("utf-8", errors="replace").splitlines()
    if not request_id or not request_id[0].strip().isdigit():
        logger.warning("[Liquidsoap FX] Réponse inattendue de la file %s : %r", queue_id, response)
        return False

    logger.info("[Liquidsoap FX] FX mis en file %s (requête %s).", queue_id, request_id[0].strip())
    return True
