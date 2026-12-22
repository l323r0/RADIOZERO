"""
Endpoints Console Maître (Lot 5). Le skip est ouvert en bêta; le trigger
jingle et la lecture d'état sont protégés par X-Api-Token.
"""
import logging
import random
from fastapi import APIRouter, Depends, Header, HTTPException, status
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession
import redis.asyncio as aioredis

from app.api.v1.websockets import manager
from app.core.config import settings
from app.core.database import get_db_session, get_redis
from app.models.track import FX, Jingle
from app.services.match_matrix import match_matrix
from app.services.liquidsoap_control import is_fx_file_available, request_liquidsoap_skip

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


@router.post("/skip")
async def on_master_skip(
    x_api_token: str | None = Header(None),
    session: AsyncSession = Depends(get_db_session),
):
    # Beta : skip ouvert à tous (réactiver _verify_master_token(x_api_token) en prod)

    fx_path = None
    try:
        result = await session.execute(
            select(FX).where(
                FX.is_available.is_(True),
                FX.event_type.in_(("transition_up", "transition_down")),
            )
        )
        available_fx = [
            fx for fx in result.scalars().all() if is_fx_file_available(fx.path)
        ]
        if available_fx:
            fx_path = random.choice(available_fx).path
        else:
            logger.info("[Master Skip] Aucun FX disponible; skip sans FX.")
    except SQLAlchemyError as err:
        logger.warning("[Master Skip] Sélection du FX impossible; skip sans FX : %s", err)

    if not await request_liquidsoap_skip(fx_path):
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
):
    """Les FX sont réservés aux demandes de skip."""
    _verify_master_token(x_api_token)
    raise HTTPException(
        status_code=status.HTTP_410_GONE,
        detail=f"Le FX {fx_id} ne peut être déclenché que par une demande de skip.",
    )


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
