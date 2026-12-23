from datetime import datetime
import secrets
from typing import List, Optional
from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from pydantic import BaseModel
from sqlalchemy import desc, select
from sqlalchemy.ext.asyncio import AsyncSession
import redis.asyncio as aioredis

from app.core.config import settings
from app.core.database import get_db_session, get_redis
from app.models.track import PlayHistory, Track
from app.services.selection_context import (
    calc_alpha,
    get_active_creneau,
    read_active_vote_breakdown,
    read_track_votes_from_redis,
)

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


class CreneauActifInfo(BaseModel):
    actif: bool = False
    raison: str = ""
    focus_tags: List[str] = []


class TagVoteCount(BaseModel):
    tag: str
    count: int


class NowPlayingResponse(BaseModel):
    """État de diffusion : piste en cours et historique des 3 pistes précédentes."""
    current: Optional[NowPlayingTrack] = None
    history: List[NowPlayingTrack] = []
    votes_consideres: int = 0
    projection_tags: List[str] = []
    arc_tags: List[str] = []
    audience_tags: List[str] = []
    audience_tag_counts: List[TagVoteCount] = []
    audience_energy_delta: Optional[float] = None
    energy_up_count: int = 0
    energy_down_count: int = 0
    creneau_actif: Optional[CreneauActifInfo] = None


async def _load_live_metadata(
    session: AsyncSession,
    redis: Optional[aioredis.Redis],
    track_id: Optional[int],
) -> dict:
    votes_consideres = 0
    audience_tags: List[str] = []
    audience_tag_counts: List[dict] = []
    audience_energy_delta: Optional[float] = None
    energy_up_count = 0
    energy_down_count = 0
    arc_tags: List[str] = []

    if redis is not None:
        try:
            _energies, audience_tag_counts, deltas, votes_consideres = await read_active_vote_breakdown(
                redis
            )
            audience_tags = [item["tag"] for item in audience_tag_counts]
            if deltas:
                audience_energy_delta = round(sum(deltas) / len(deltas), 2)
                energy_up_count = sum(1 for d in deltas if d > 0)
                energy_down_count = sum(1 for d in deltas if d < 0)
        except Exception:
            pass

        if votes_consideres == 0 and track_id is not None:
            try:
                _energies, audience_tags, votes_consideres = await read_track_votes_from_redis(
                    redis, track_id
                )
                audience_tag_counts = [{"tag": tag, "count": 1} for tag in audience_tags]
            except Exception:
                pass

        try:
            raw_projected = await redis.get("next_projection_tags")
            if raw_projected:
                arc_tags = [
                    t.strip().lower()
                    for t in str(raw_projected).split(",")
                    if t.strip()
                ][:3]
        except Exception:
            pass

    creneau_actif = None
    try:
        now = datetime.utcnow()
        creneau = await get_active_creneau(session, now)
        if creneau is not None and calc_alpha(now, creneau) > 0:
            focus_tags = [
                t.strip().lower()
                for t in str(creneau.tags_focus or "").split(",")
                if t.strip()
            ]
            creneau_actif = CreneauActifInfo(
                actif=True,
                raison=creneau.raison or "",
                focus_tags=focus_tags,
            ).model_dump()
    except Exception:
        pass

    return {
        "votes_consideres": votes_consideres,
        "projection_tags": audience_tags or arc_tags,
        "arc_tags": arc_tags,
        "audience_tags": audience_tags,
        "audience_tag_counts": audience_tag_counts,
        "audience_energy_delta": audience_energy_delta,
        "energy_up_count": energy_up_count,
        "energy_down_count": energy_down_count,
        "creneau_actif": creneau_actif,
    }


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
            ).model_dump()
        if current_item is not None:
            history = [it for it in items if it["id"] != current_id][:3]
            live_meta = await _load_live_metadata(session, redis, current_id)
            return {"current": current_item, "history": history, **live_meta}

    fallback_id = items[0]["id"] if items else None
    live_meta = await _load_live_metadata(session, redis, fallback_id)
    return {
        "current": items[0] if items else None,
        "history": items[1:4] if len(items) > 1 else [],
        **live_meta,
    }


@router.get("/now-playing", response_model=NowPlayingResponse)
async def get_now_playing(
    session: AsyncSession = Depends(get_db_session),
    redis: aioredis.Redis = Depends(get_redis),
):
    """Retourne le titre en cours de diffusion et l'historique des 3 pistes précédentes."""
    return await get_now_playing_data(session, redis)


class BetaUnlockInput(BaseModel):
    password: str


def _beta_cookie_token(password: str) -> str:
    import hashlib
    return hashlib.sha256(f"{settings.SECRET_KEY}:{password}".encode("utf-8")).hexdigest()[:32]


@router.get("/beta/status")
async def get_beta_status(request: Request):
    expected = (settings.BETA_ACCESS_PASSWORD or "").strip()
    if not expected:
        return {"required": False, "unlocked": True}
    cookie_val = request.cookies.get("radio_beta", "")
    unlocked = secrets.compare_digest(cookie_val, _beta_cookie_token(expected))
    return {"required": not unlocked, "unlocked": unlocked}


@router.post("/beta/unlock")
async def unlock_beta(payload: BetaUnlockInput, response: Response):
    expected = (settings.BETA_ACCESS_PASSWORD or "").strip()
    if not expected:
        return {"unlocked": True}
    if not secrets.compare_digest(payload.password.strip(), expected):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Mot de passe incorrect.",
        )
    response.set_cookie(
        key="radio_beta",
        value=_beta_cookie_token(expected),
        httponly=True,
        samesite="lax",
        max_age=86400 * 30,
    )
    return {"unlocked": True}