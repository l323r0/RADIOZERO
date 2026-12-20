from typing import List, Optional
from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy import desc, select
from sqlalchemy.ext.asyncio import AsyncSession
import redis.asyncio as aioredis

from app.core.database import get_db_session, get_redis
from app.models.track import PlayHistory, Track

router = APIRouter(tags=["Radio"])


class NowPlayingTrack(BaseModel):
    id: int
    titre: str
    artiste: str
    style: str
    bpm: float
    tags: Optional[str] = None
    propose_par: Optional[str] = None
    played_at: Optional[str] = None


class NowPlayingResponse(BaseModel):
    """État de diffusion : piste en cours et historique des 3 pistes précédentes."""
    current: Optional[NowPlayingTrack] = None
    history: List[NowPlayingTrack] = []


async def get_now_playing_data(
    session: AsyncSession,
    redis: Optional[aioredis.Redis] = None,
) -> dict:
    """
    Récupère la piste réellement en cours depuis Redis (current_track_id)
    et l'historique des 3 pistes précédentes depuis play_history.
    """
    current_id: Optional[int] = None
    if redis is not None:
        try:
            raw_id = await redis.get("current_track_id")
            if raw_id is not None:
                current_id = int(raw_id)
        except Exception:
            current_id = None

    stmt = (
        select(Track, PlayHistory.played_at)
        .join(PlayHistory, PlayHistory.track_id == Track.id)
        .order_by(desc(PlayHistory.played_at), desc(PlayHistory.id))
        .limit(6)
    )
    result = await session.execute(stmt)
    rows = result.all()

    items = [
        NowPlayingTrack(
            id=track.id,
            titre=track.titre,
            artiste=track.artiste,
            style=track.style,
            bpm=track.bpm,
            tags=track.tags,
            propose_par=track.propose_par,
            played_at=played_at.isoformat() if played_at else None,
        ).model_dump()
        for track, played_at in rows
    ]

    if current_id is not None:
        current_item = next((it for it in items if it["id"] == current_id), None)
        if current_item is None:
            res_cur = await session.execute(select(Track).where(Track.id == current_id).limit(1))
            track = res_cur.scalars().first()
            if track:
                current_item = NowPlayingTrack(
            id=track.id,
            titre=track.titre,
            artiste=track.artiste,
            style=track.style,
            bpm=track.bpm,
            tags=track.tags,
            propose_par=track.propose_par,
            played_at=played_at.isoformat() if played_at else None,
        ).model_dump()
        if current_item is not None:
            history = [it for it in items if it["id"] != current_id][:3]
            return {"current": current_item, "history": history}

    return {
        "current": items[0] if items else None,
        "history": items[1:4] if len(items) > 1 else [],
    }


@router.get("/now-playing", response_model=NowPlayingResponse)
async def get_now_playing(
    session: AsyncSession = Depends(get_db_session),
    redis: aioredis.Redis = Depends(get_redis),
):
    """Retourne le titre en cours de diffusion et l'historique des 3 pistes précédentes."""
    return await get_now_playing_data(session, redis)