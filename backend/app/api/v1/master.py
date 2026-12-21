"""
Endpoints Console Maître (Lot 5). Le skip est ouvert en bêta; les triggers
jingle/FX et la lecture d'état sont protégés par X-Api-Token.
"""
import logging
from fastapi import APIRouter, Depends, Header, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
import redis.asyncio as aioredis
import asyncio

from app.api.v1.websockets import manager
from app.core.config import settings
from app.core.database import get_db_session, get_redis
from app.models.track import FX, Jingle
from app.services.match_matrix import match_matrix
from app.services.liquidsoap_control import enqueue_liquidsoap_fx, is_fx_file_available

logger = logging.getLogger("radio.api.master")

router = APIRouter(prefix="/master", tags=["Console Maître"])


def _verify_master_token(x_api_token: str | None) -> None:
    if settings.LIQUIDSOAP_API_TOKEN and x_api_token != settings.LIQUIDSOAP_API_TOKEN:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Token Maître (X-Api-Token) invalide.",
        )


@router.get("/status")
async def get_master_status(
    x_api_token: str | None = Header(None),
    redis: aioredis.Redis = Depends(get_redis),
):
    """État synthétique pour la vue /admin."""
    _verify_master_token(x_api_token)
    current_track_id = await redis.get("current_track_id")
    return {
        "status": "ok",
        "matrix_size": match_matrix.size,
        "current_track_id": int(current_track_id) if current_track_id else None,
    }


async def _trigger_liquidsoap_skip() -> bool:
    """Envoie 'automation.skip' à Liquidsoap via son port Telnet interne (1234)."""
    try:
        reader, writer = await asyncio.wait_for(
            asyncio.open_connection("liquidsoap", 1234),
            timeout=2.0,
        )
        writer.write(b"automation.flush_and_skip\nquit\n")
        await writer.drain()
        writer.close()
        await writer.wait_closed()
        return True
    except Exception as err:
        logger.warning(f"[Master Skip] Erreur Telnet Liquidsoap : {err}")
        return False

@router.post("/skip")
async def on_master_skip(
    x_api_token: str | None = Header(None),
):
    # Beta : skip ouvert à tous (réactiver _verify_master_token(x_api_token) en prod)

    if not await _trigger_liquidsoap_skip():
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Impossible de transmettre le skip à Liquidsoap.",
        )

    logger.info("[Master Skip] Skip transmis à Liquidsoap; le prochain titre sera choisi par /next.")
    return {"status": "skip_requested"}


@router.post("/fx/{fx_id}")
async def trigger_fx(
    fx_id: int,
    x_api_token: str | None = Header(None),
    session: AsyncSession = Depends(get_db_session),
):
    """Met un FX en file pour lecture à la prochaine frontière de piste."""
    _verify_master_token(x_api_token)
    res = await session.execute(select(FX).where(FX.id == fx_id))
    fx = res.scalars().first()
    if not fx:
        raise HTTPException(status_code=404, detail="FX introuvable.")

    if not fx.is_available or not is_fx_file_available(fx.path):
        raise HTTPException(status_code=409, detail="FX indisponible.")
    if not await enqueue_liquidsoap_fx("manual_fx", fx.path):
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Impossible de mettre le FX en file dans Liquidsoap.",
        )

    await manager.broadcast({"event": "manual_fx", "fx_id": fx.id, "name": fx.name, "path": fx.path})
    return {"status": "queued", "type": "fx", "id": fx.id, "name": fx.name, "path": fx.path}


@router.post("/jingle/{jingle_id}")
async def trigger_jingle(
    jingle_id: int,
    x_api_token: str | None = Header(None),
    session: AsyncSession = Depends(get_db_session),
):
    """Déclenchement manuel d'un jingle depuis la Console Maître."""
    _verify_master_token(x_api_token)
    res = await session.execute(select(Jingle).where(Jingle.id == jingle_id))
    jingle = res.scalars().first()
    if not jingle:
        raise HTTPException(status_code=404, detail="Jingle introuvable.")

    await manager.broadcast({"event": "manual_jingle", "jingle_id": jingle.id, "titre": jingle.titre, "path": jingle.path})
    return {"status": "triggered", "type": "jingle", "id": jingle.id, "titre": jingle.titre, "path": jingle.path}
