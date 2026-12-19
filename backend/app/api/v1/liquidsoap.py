import os
import logging
from fastapi import APIRouter, Depends, Header, HTTPException, status
from fastapi.responses import PlainTextResponse
from sqlalchemy import desc, select
from sqlalchemy.ext.asyncio import AsyncSession
import redis.asyncio as aioredis

from app.api.v1.radio import get_now_playing_data
from app.api.v1.websockets import manager
from app.core.config import settings
from app.core.database import get_db_session, get_redis
from app.models.track import PlayHistory
from app.services.scoring import select_next_track_arc

logger = logging.getLogger("radio.api.liquidsoap")

router = APIRouter(prefix="/liquidsoap", tags=["Liquidsoap"])


async def _consolidate_outgoing_votes(session: AsyncSession, redis: aioredis.Redis) -> None:
    """Consolide en base (play_history) les votes Redis de la piste qui vient d'être jouée."""
    try:
        current_track_id = await redis.get("current_track_id")
        if not current_track_id:
            return
        track_id = int(current_track_id)
        votes_set_key = f"track_votes:{track_id}"
        voter_ips = await redis.smembers(votes_set_key)
        if not voter_ips:
            return

        pipe = redis.pipeline()
        for ip in voter_ips:
            pipe.get(f"vote:{track_id}:{ip}")
        values = await pipe.execute()
        valid_votes = [int(v) for v in values if v is not None]
        if not valid_votes:
            return

        avg_energy = round(sum(valid_votes) / len(valid_votes), 2)
        stmt = (
            select(PlayHistory)
            .where(PlayHistory.track_id == track_id)
            .order_by(desc(PlayHistory.played_at), desc(PlayHistory.id))
            .limit(1)
        )
        res = await session.execute(stmt)
        history_entry = res.scalars().first()
        if history_entry:
            history_entry.target_energy = avg_energy
            history_entry.total_votes = len(valid_votes)
            session.add(history_entry)
    except Exception as err:
        logger.warning(f"[Liquidsoap API] Consolidation des votes ignorée : {err}")


@router.get("/next", response_class=PlainTextResponse)
async def get_next_track(
    x_api_token: str | None = Header(None),
    session: AsyncSession = Depends(get_db_session),
    redis: aioredis.Redis = Depends(get_redis),
):
    """
    Endpoint T-30 appelé de façon asynchrone par Liquidsoap via request.dynamic.
    1. Valide le token de sécurité interne (si configuré).
    2. Exécute l'Algorithme de Scoring V1 (BPM +-10, Style, Rareté -20).
    3. Persiste le choix dans PostgreSQL et met à jour l'ID actif dans Redis.
    4. Retourne le chemin absolu du fichier audio pour lecture par Liquidsoap.
    """
    # 1. Vérification du token d'authentification interne
    if settings.LIQUIDSOAP_API_TOKEN and x_api_token != settings.LIQUIDSOAP_API_TOKEN:
        logger.warning("[Liquidsoap API] Tentative d'accès non autorisée avec token invalide.")
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Token d'authentification Liquidsoap invalide.",
        )

    emergency_path = os.path.join(settings.MEDIA_ROOT, "jingles", "emergency.mp3")

    try:
        # 2. Consolidation des votes Redis de la piste sortante dans play_history
        await _consolidate_outgoing_votes(session, redis)

        # 3. Exécution du moteur Arc X=3 (Prochain Son)
        arc_selection = await select_next_track_arc(session)
        selected_track = arc_selection[0] if arc_selection else None
        arc_res = arc_selection[1] if arc_selection else None

        if not selected_track or not selected_track.path:
            logger.warning(
                f"[Liquidsoap API] Aucun morceau valide sélectionné par l'algorithme. Renvoi de secours : {emergency_path}"
            )
            return f"{emergency_path}\n"

        # 3. Synchronisation clé Redis de la piste en cours
        try:
            await redis.set("current_track_id", str(selected_track.id))
        except Exception as redis_err:
            logger.warning(f"[Liquidsoap API] Erreur lors de la mise à jour Redis : {redis_err}")

        # 4. Diffusion temps réel vers les clients WebSocket (UI minimale)
        try:
            now_playing = await get_now_playing_data(session)
            await manager.broadcast({"event": "now_playing", **now_playing})
        except Exception as ws_err:
            logger.warning(f"[Liquidsoap API] Erreur lors du broadcast WebSocket : {ws_err}")

        logger.info(
            f"[Liquidsoap API] Piste sélectionnée (Arc X=3) : ID={selected_track.id} | Titre='{selected_track.titre}' "
            f"| Chemin='{selected_track.path}' | Score={arc_res.score if arc_res else 0.0} "
            f"| Fallback={arc_res.fallback_level if arc_res else 0} | HardCut={arc_res.hard_cut_fx if arc_res else False}"
        )
        return f"{selected_track.path}\n"

    except Exception as e:
        logger.error(f"[Liquidsoap API] Erreur critique lors de la sélection de la piste : {e}", exc_info=True)
        return f"{emergency_path}\n"
