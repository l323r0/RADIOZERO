from typing import List, Optional
from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy import desc, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db_session
from app.models.track import PlayHistory, Track

router = APIRouter(tags=["Radio"])


class NowPlayingTrack(BaseModel):
    """Représentation minimale d'une piste diffusée pour l'interface web (Lot 1)."""
    id: int
    titre: str
    artiste: str
    style: str
    bpm: float
    played_at: Optional[str] = None


class NowPlayingResponse(BaseModel):
    """État de diffusion : piste en cours et historique des 3 pistes précédentes."""
    current: Optional[NowPlayingTrack] = None
    history: List[NowPlayingTrack] = []


async def get_now_playing_data(session: AsyncSession) -> dict:
    """
    Récupère la piste la plus récemment diffusée et les 3 précédentes depuis play_history.
    """
    stmt = (
        select(Track, PlayHistory.played_at)
        .join(PlayHistory, PlayHistory.track_id == Track.id)
        .order_by(desc(PlayHistory.played_at), desc(PlayHistory.id))
        .limit(4)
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
            played_at=played_at.isoformat() if played_at else None,
        ).model_dump()
        for track, played_at in rows
    ]

    return {
        "current": items[0] if items else None,
        "history": items[1:4] if len(items) > 1 else [],
    }


@router.get("/now-playing", response_model=NowPlayingResponse)
async def get_now_playing(session: AsyncSession = Depends(get_db_session)):
    """Retourne le titre en cours de diffusion et l'historique des 3 pistes précédentes."""
    return await get_now_playing_data(session)
