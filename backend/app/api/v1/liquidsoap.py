import logging
from datetime import datetime, timezone
from fastapi import APIRouter, Depends, Header, HTTPException, status
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession
import redis.asyncio as aioredis

from app.api.v1.radio import get_now_playing_data
from app.api.v1.websockets import manager
from app.core.config import settings
from app.core.database import get_db_session, get_redis
from app.models.track import FX, PlayHistory, Track
from app.services.liquidsoap_control import enqueue_liquidsoap_fx, is_fx_file_available
from app.services.selection_context import (
    consolidate_outgoing_votes as _consolidate_outgoing_votes,
    get_selection_context,
)
from app.services.scoring import check_track_file_exists, select_next_track_arc
from app.services.transitions import algo_prochaine_transition

logger = logging.getLogger("radio.api.liquidsoap")

router = APIRouter(prefix="/liquidsoap", tags=["Liquidsoap"])
NEXT_TRACK_RESERVATION_KEY = "next_track_reservation"
NEXT_TRACK_RESERVATION_TTL_SEC = 300
CURRENT_TRACK_STARTED_AT_KEY = "current_track_started_at"

_DELETE_RESERVATION_IF_MATCHES = """
if redis.call("GET", KEYS[1]) == ARGV[1] then
  return redis.call("DEL", KEYS[1])
end
return 0
"""

_RECORD_STARTED_TRACK = """
local incoming_started_at = tonumber(ARGV[2])
local current_started_at = tonumber(redis.call("GET", KEYS[2]))
if current_started_at == nil or incoming_started_at >= current_started_at then
  redis.call("SET", KEYS[1], ARGV[1])
  redis.call("SET", KEYS[2], ARGV[2])
end
if redis.call("GET", KEYS[3]) == ARGV[3] then
  redis.call("DEL", KEYS[3])
end
return 1
"""


async def _get_reserved_next_path(redis) -> str | None:
    path = await redis.get(NEXT_TRACK_RESERVATION_KEY)
    if not path:
        return None
    if check_track_file_exists(path):
        return path

    await redis.eval(
        _DELETE_RESERVATION_IF_MATCHES,
        1,
        NEXT_TRACK_RESERVATION_KEY,
        path,
    )
    return None


async def _reserve_next_path(redis, path: str) -> str | None:
    if await redis.set(
        NEXT_TRACK_RESERVATION_KEY,
        path,
        ex=NEXT_TRACK_RESERVATION_TTL_SEC,
        nx=True,
    ):
        return path

    reserved_path = await _get_reserved_next_path(redis)
    if reserved_path is not None:
        return reserved_path

    if await redis.set(
        NEXT_TRACK_RESERVATION_KEY,
        path,
        ex=NEXT_TRACK_RESERVATION_TTL_SEC,
        nx=True,
    ):
        return path
    return await _get_reserved_next_path(redis)


async def _queue_transition_fx(
    session: AsyncSession,
    redis: aioredis.Redis,
    track_b: Track,
    hard_cut: bool,
) -> None:
    current_track_id = await redis.get("current_track_id")
    if not current_track_id:
        return

    try:
        current_track_id = int(current_track_id)
    except (TypeError, ValueError):
        logger.warning("[Liquidsoap FX] Identifiant de piste active invalide; transition sans FX.")
        return

    track_result = await session.execute(select(Track).where(Track.id == current_track_id))
    track_a = track_result.scalars().first()
    if not track_a:
        return

    fx_result = await session.execute(
        select(FX).where(
            FX.is_available.is_(True),
            FX.event_type.in_(("transition_up", "transition_down")),
        )
    )
    fx_samples = [
        fx for fx in fx_result.scalars().all()
        if is_fx_file_available(fx.path)
    ]
    plan = algo_prochaine_transition(track_a, track_b, fx_samples, hard_cut=hard_cut)
    if not plan.fx_path:
        return

    if not await enqueue_liquidsoap_fx("transition_fx", plan.fx_path):
        logger.warning(
            "[Liquidsoap FX] Transition FX '%s' non mise en file; le titre suivant reste programmé.",
            plan.fx_name,
        )


@router.get("/next", response_class=PlainTextResponse)
async def get_next_track(
    x_api_token: str | None = Header(None),
    session: AsyncSession = Depends(get_db_session),
    redis: aioredis.Redis = Depends(get_redis),
):
    """
    Endpoint T-30 appelé de façon asynchrone par Liquidsoap via request.dynamic.
    1. Valide le token de sécurité interne (si configuré).
    2. Exécute le moteur Arc X=3.
    3. Retourne le chemin du titre sélectionné sans le marquer comme diffusé.
       Une sélection vide renvoie 503; les erreurs inattendues restent des 5xx
       pour que Liquidsoap active son jingle de secours.
    """
    # 1. Vérification du token d'authentification interne
    if settings.LIQUIDSOAP_API_TOKEN and x_api_token != settings.LIQUIDSOAP_API_TOKEN:
        logger.warning("[Liquidsoap API] Tentative d'accès non autorisée avec token invalide.")
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Token d'authentification Liquidsoap invalide.",
        )

    reserved_path = await _get_reserved_next_path(redis)
    if reserved_path is not None:
        logger.info("[Liquidsoap API] Réutilisation du prochain titre réservé : %s", reserved_path)
        return f"{reserved_path}\n"

    # 2. Consolidation des votes et chargement des préférences du créneau
    alpha, target_energy, target_tags, slot_tags = await get_selection_context(session, redis)

    # 3. Exécution du moteur Arc X=3 (Prochain Son)
    arc_selection = await select_next_track_arc(
        session,
        alpha=alpha,
        target_energy=target_energy,
        target_tags=target_tags,
        slot_tags=slot_tags,
    )
    selected_track = arc_selection[0] if arc_selection else None
    arc_res = arc_selection[1] if arc_selection else None

    if not selected_track or not selected_track.path:
        logger.warning("[Liquidsoap API] Aucun morceau valide sélectionné par l'algorithme.")
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Aucun morceau valide disponible pour la sélection.",
        )

    reserved_path = await _reserve_next_path(redis, selected_track.path)
    if reserved_path is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Impossible de réserver le prochain morceau.",
        )
    if reserved_path != selected_track.path:
        logger.info(
            "[Liquidsoap API] Une sélection concurrente a réservé le prochain titre : %s",
            reserved_path,
        )
        return f"{reserved_path}\n"

    try:
        await _queue_transition_fx(
            session,
            redis,
            selected_track,
            hard_cut=bool(getattr(arc_res, "hard_cut_fx", False)),
        )
    except SQLAlchemyError as err:
        logger.warning("[Liquidsoap FX] Erreur de sélection du FX; le titre reste programmé : %s", err)

    logger.info(
        f"[Liquidsoap API] Piste sélectionnée (Arc X=3) : ID={selected_track.id} | Titre='{selected_track.titre}' "
        f"| Chemin='{selected_track.path}' | Score={arc_res.score if arc_res else 0.0} "
        f"| Fallback={arc_res.fallback_level if arc_res else 0} | HardCut={arc_res.hard_cut_fx if arc_res else False}"
    )
    return f"{selected_track.path}\n"


class TrackStartedPayload(BaseModel):
    path: str
    started_at: float = Field(ge=0, allow_inf_nan=False)


@router.post("/started")
async def track_started(
    payload: TrackStartedPayload,
    x_api_token: str | None = Header(None),
    session: AsyncSession = Depends(get_db_session),
    redis: aioredis.Redis = Depends(get_redis),
):
    if settings.LIQUIDSOAP_API_TOKEN and x_api_token != settings.LIQUIDSOAP_API_TOKEN:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Token d'authentification Liquidsoap invalide.",
        )

    res = await session.execute(
        select(Track)
        .where(Track.path == payload.path)
        .limit(1)
        .with_for_update()
    )
    track = res.scalars().first()
    if not track:
        await redis.eval(
            _DELETE_RESERVATION_IF_MATCHES,
            1,
            NEXT_TRACK_RESERVATION_KEY,
            payload.path,
        )
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Piste introuvable pour ce chemin.",
        )

    # 1. Consolide les votes de la piste sortante
    await _consolidate_outgoing_votes(session, redis)

    started_at = datetime.fromtimestamp(payload.started_at, timezone.utc).replace(tzinfo=None)
    history_res = await session.execute(
        select(PlayHistory)
        .where(
            PlayHistory.track_id == track.id,
            PlayHistory.played_at == started_at,
        )
        .limit(1)
    )
    existing_start = history_res.scalars().first()

    if existing_start is None:
        track.last_played_date = started_at
        track.play_count = (track.play_count or 0) + 1
        session.add(track)
        session.add(PlayHistory(
            track_id=track.id,
            played_at=started_at,
            target_energy=float(track.energie),
            total_votes=0,
        ))
    await session.commit()

    # L'ID actif n'est publié qu'après la persistance du démarrage.
    await redis.eval(
        _RECORD_STARTED_TRACK,
        3,
        "current_track_id",
        CURRENT_TRACK_STARTED_AT_KEY,
        NEXT_TRACK_RESERVATION_KEY,
        str(track.id),
        str(round(payload.started_at * 1_000_000)),
        payload.path,
    )
    # 3. Notifie l'UI WebSocket
    now_playing = await get_now_playing_data(session, redis)
    await manager.broadcast({"event": "now_playing", **now_playing})
    return {"ok": True, "track_id": track.id, "titre": track.titre}