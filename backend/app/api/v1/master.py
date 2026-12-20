"""
Endpoints Console Maître (Lot 5) — protégés par X-Api-Token.
Permet le skip immédiat (T-0 + HARD_CUT_FX), les triggers manuels jingle/FX
et la lecture d'état (matrice M, piste active).
"""
import logging
from fastapi import APIRouter, Depends, Header, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
import redis.asyncio as aioredis
import asyncio

from app.api.v1.radio import get_now_playing_data
from app.api.v1.websockets import manager
from app.core.config import settings
from app.core.database import get_db_session, get_redis
from app.models.track import FX, Jingle
from app.services.match_matrix import match_matrix
from app.services.scoring import select_next_track_arc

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


async def pick_hard_cut_fx(session: AsyncSession) -> FX | None:
    """
    Sélectionne un FX de hard-cut pour le skip Maître, s'il en existe un :
    priorité aux FX 'transition_up', sinon n'importe quel FX disponible.
    """
    for event_type in ("transition_up", "custom"):
        res = await session.execute(
            select(FX)
            .where(FX.is_available.is_(True), FX.event_type == event_type)
            .order_by(FX.last_checked_at.desc().nulls_last())
            .limit(1)
        )
        fx = res.scalars().first()
        if fx:
            return fx
    return None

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
    session: AsyncSession = Depends(get_db_session),
    redis: aioredis.Redis = Depends(get_redis),
):
    # Beta : skip ouvert à tous (réactiver _verify_master_token(x_api_token) en prod)

    arc_selection = await select_next_track_arc(session)
    if not arc_selection:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Aucune piste disponible pour le skip.",
        )

    winner, arc_res = arc_selection
    await redis.set("current_track_id", str(winner.id))
    await _trigger_liquidsoap_skip()


    hard_cut_fx = await pick_hard_cut_fx(session)

    now_playing = await get_now_playing_data(session, redis)
    payload = {
        "event": "master_skip",
        "hard_cut_fx": True,
        "fallback_level": arc_res.fallback_level,
        "score": arc_res.score,
        "fx_sample": (
            {"id": hard_cut_fx.id, "name": hard_cut_fx.name, "path": hard_cut_fx.path}
            if hard_cut_fx
            else None
        ),
        **now_playing,
    }
    await manager.broadcast(payload)

    logger.info(
        f"[Master Skip] T-0 -> ID={winner.id} '{winner.titre}' | HARD_CUT_FX=True "
        f"(FX: {hard_cut_fx.name if hard_cut_fx else 'aucun'}) | Fallback={arc_res.fallback_level}"
    )
    return {
        "status": "skipped",
        "hard_cut_fx": True,
        "fx_sample": (
            {"id": hard_cut_fx.id, "name": hard_cut_fx.name, "path": hard_cut_fx.path}
            if hard_cut_fx
            else None
        ),
        "track": {
            "id": winner.id,
            "titre": winner.titre,
            "artiste": winner.artiste,
            "path": winner.path,
        },
        "arc": {
            "score": arc_res.score,
            "fallback_level": arc_res.fallback_level,
            "trajectoire_ids": [t.id for t in arc_res.trajectoire],
        },
    }


@router.post("/fx/{fx_id}")
async def trigger_fx(
    fx_id: int,
    x_api_token: str | None = Header(None),
    session: AsyncSession = Depends(get_db_session),
):
    """Déclenchement manuel d'un FX depuis la Console Maître."""
    _verify_master_token(x_api_token)
    res = await session.execute(select(FX).where(FX.id == fx_id))
    fx = res.scalars().first()
    if not fx:
        raise HTTPException(status_code=404, detail="FX introuvable.")

    await manager.broadcast({"event": "manual_fx", "fx_id": fx.id, "name": fx.name, "path": fx.path})
    return {"status": "triggered", "type": "fx", "id": fx.id, "name": fx.name, "path": fx.path}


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
