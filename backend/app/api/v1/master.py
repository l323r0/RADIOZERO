"""
Endpoints Console Maître (Lot 5). Le skip est ouvert en bêta; le trigger
jingle et la lecture d'état sont protégés par X-Api-Token.
"""
import logging
import random
from typing import Literal
from fastapi import APIRouter, Depends, Header, HTTPException, status
from pydantic import BaseModel
from sqlalchemy import desc, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession
import redis.asyncio as aioredis

from app.core.config import settings
from app.core.database import get_db_session, get_redis
from app.models.track import Creneau, FX, TrackSuggestion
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


async def execute_skip_with_fx(session: AsyncSession) -> dict:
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
            logger.info("[Skip] Aucun FX disponible; skip sans FX.")
    except SQLAlchemyError as err:
        logger.warning("[Skip] Sélection du FX impossible; skip sans FX : %s", err)

    if not await request_liquidsoap_skip(fx_path):
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Impossible de transmettre le skip à Liquidsoap.",
        )

    logger.info("[Skip] Skip transmis à Liquidsoap; le prochain titre sera choisi par /next.")
    return {"status": "skip_requested"}


@router.post("/skip")
async def on_master_skip(
    x_api_token: str | None = Header(None),
    session: AsyncSession = Depends(get_db_session),
):
    _verify_master_token(x_api_token)
    return await execute_skip_with_fx(session)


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
):
    """Déclenchement manuel d'un jingle non encore câblé à Liquidsoap (Lot 6)."""
    _verify_master_token(x_api_token)
    raise HTTPException(
        status_code=status.HTTP_501_NOT_IMPLEMENTED,
        detail=f"Le déclenchement du jingle {jingle_id} n'est pas encore câblé à Liquidsoap.",
    )


class SuggestionStatusUpdate(BaseModel):
    status: Literal["pending", "approved", "rejected"]


@router.get("/suggestions")
async def list_suggestions(
    x_api_token: str | None = Header(None),
    session: AsyncSession = Depends(get_db_session),
):
    """Liste privée des propositions YouTube soumises par le public."""
    _verify_master_token(x_api_token)
    result = await session.execute(
        select(TrackSuggestion)
        .order_by(desc(TrackSuggestion.created_at), desc(TrackSuggestion.id))
        .limit(100)
    )
    rows = result.scalars().all()
    return [
        {
            "id": item.id,
            "youtube_url": item.youtube_url,
            "youtube_video_id": item.youtube_video_id,
            "tags": item.tags,
            "status": item.status,
            "created_at": item.created_at.isoformat() if item.created_at else None,
        }
        for item in rows
    ]


@router.patch("/suggestions/{suggestion_id}")
async def update_suggestion_status(
    suggestion_id: int,
    payload: SuggestionStatusUpdate,
    x_api_token: str | None = Header(None),
    session: AsyncSession = Depends(get_db_session),
):
    _verify_master_token(x_api_token)
    result = await session.execute(
        select(TrackSuggestion).where(TrackSuggestion.id == suggestion_id).limit(1)
    )
    item = result.scalars().first()
    if not item:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Proposition introuvable.")
    item.status = payload.status
    session.add(item)
    await session.commit()
    return {"id": item.id, "status": item.status}


@router.delete("/suggestions/{suggestion_id}")
async def delete_suggestion(
    suggestion_id: int,
    x_api_token: str | None = Header(None),
    session: AsyncSession = Depends(get_db_session),
):
    _verify_master_token(x_api_token)
    result = await session.execute(
        select(TrackSuggestion).where(TrackSuggestion.id == suggestion_id).limit(1)
    )
    item = result.scalars().first()
    if not item:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Proposition introuvable.")
    await session.delete(item)
    await session.commit()
    return {"deleted": True, "id": suggestion_id}


@router.get("/creneaux")
async def list_master_creneaux(
    x_api_token: str | None = Header(None),
    session: AsyncSession = Depends(get_db_session),
):
    """Liste privée des créneaux à venir pour modération dans /admin."""
    _verify_master_token(x_api_token)
    from datetime import datetime

    now = datetime.utcnow()
    result = await session.execute(
        select(Creneau)
        .where(Creneau.fin > now)
        .order_by(Creneau.debut.asc())
        .limit(100)
    )
    rows = result.scalars().all()
    return [
        {
            "id": item.id,
            "debut": item.debut.isoformat() + "Z",
            "fin": item.fin.isoformat() + "Z",
            "pseudo": item.pseudo,
            "raison": item.raison,
            "tags_focus": [t for t in (item.tags_focus or "").split(",") if t],
            "contact": item.contact,
            "checkin_ok": bool(item.checkin_ok),
        }
        for item in rows
    ]


@router.delete("/creneaux/{creneau_id}")
async def delete_master_creneau(
    creneau_id: int,
    x_api_token: str | None = Header(None),
    session: AsyncSession = Depends(get_db_session),
):
    _verify_master_token(x_api_token)
    result = await session.execute(
        select(Creneau).where(Creneau.id == creneau_id).limit(1)
    )
    item = result.scalars().first()
    if not item:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Créneau introuvable.")
    await session.delete(item)
    await session.commit()
    return {"deleted": True, "id": creneau_id}
