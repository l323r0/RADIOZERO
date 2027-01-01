from datetime import datetime, timedelta, timezone
import re
import secrets
from typing import List, Optional
from urllib.parse import parse_qs, urlparse
from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from pydantic import BaseModel, Field
from sqlalchemy import desc, select
from sqlalchemy.ext.asyncio import AsyncSession
import redis.asyncio as aioredis

from app.core.config import settings
from app.core.database import get_db_session, get_redis
from app.models.track import PlayHistory, Track, TrackSuggestion
from app.services.match_matrix import KEY_STRENGTH_MIN, match_matrix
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
    musical_key: Optional[str] = None
    tags: Optional[str] = None
    propose_par: Optional[str] = None
    played_at: Optional[str] = None
    duration: Optional[float] = None
    can_public_skip: bool = False


class CreneauActifInfo(BaseModel):
    actif: bool = False
    en_cours: bool = False
    debut: Optional[str] = None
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
    related_tags: List[str] = []
    audience_tags: List[str] = []
    audience_tag_counts: List[TagVoteCount] = []
    audience_energy_delta: Optional[float] = None
    energy_up_count: int = 0
    energy_down_count: int = 0
    creneau_actif: Optional[CreneauActifInfo] = None
    server_time: Optional[str] = None


_PUBLIC_SKIP_CONTEXT_TAGS = {"rap", "freestyle"}
PUBLIC_SKIP_COOLDOWN_SEC = 10
PUBLIC_SKIP_TRACK_LOCK_SEC = 30


def _is_public_skip_eligible(raw_tags: Optional[str]) -> bool:
    if not raw_tags:
        return False
    track_tags = {t.strip().lower() for t in str(raw_tags).split(",") if t.strip()}
    return "typebeat" in track_tags and bool(track_tags & _PUBLIC_SKIP_CONTEXT_TAGS)


def _display_musical_key(track: Track) -> Optional[str]:
    if track.key_strength is None or not KEY_STRENGTH_MIN < track.key_strength <= 1:
        return None
    match = re.fullmatch(r"([A-G](?:#|b)?)\s+(major|minor)", (track.key_note or "").strip())
    if not match:
        return None
    return match.group(1) + ("m" if match.group(2) == "minor" else "")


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
            _energies, audience_tag_counts, _deltas, votes_consideres = await read_active_vote_breakdown(
                redis
            )
            audience_tags = [item["tag"] for item in audience_tag_counts]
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
            if now >= creneau.debut or (creneau.debut - now) <= timedelta(minutes=10):
                focus_tags = [
                    t.strip().lower()
                    for t in str(creneau.tags_focus or "").split(",")
                    if t.strip()
                ]
                creneau_actif = CreneauActifInfo(
                    actif=True,
                    en_cours=now >= creneau.debut,
                    debut=creneau.debut.isoformat() + "Z",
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


def _iso_utc(dt: Optional[datetime]) -> Optional[str]:
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc).isoformat()
    return dt.astimezone(timezone.utc).isoformat()


def _effective_duration(track: Track) -> Optional[float]:
    from app.api.v1.liquidsoap import compute_effective_cues

    dur = getattr(track, "duration", None)
    if dur is None or dur <= 0:
        return None
    cue_in, cue_out = compute_effective_cues(track)
    start = float(cue_in or 0.0)
    end = float(cue_out) if cue_out is not None else float(dur)
    if end > start:
        return round(min(float(dur), end - start), 2)
    return round(float(dur), 2)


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
            musical_key=_display_musical_key(track),
            tags=track.tags,
            propose_par=track.propose_par,
            played_at=_iso_utc(played_at),
            duration=_effective_duration(track),
            can_public_skip=_is_public_skip_eligible(track.tags),
        ).model_dump()
        for track, played_at in rows
    ]

    now_iso = datetime.now(timezone.utc).isoformat()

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
                    musical_key=_display_musical_key(track),
                    tags=track.tags,
                    propose_par=track.propose_par,
                    duration=_effective_duration(track),
                    can_public_skip=_is_public_skip_eligible(track.tags),
                ).model_dump()
        if current_item is not None:
            history = [it for it in items if it["id"] != current_id][:3]
            live_meta = await _load_live_metadata(session, redis, current_id)
            related_tags = match_matrix.get_related_tags(current_item.get("tags"), limit=8)
            return {"current": current_item, "history": history, "related_tags": related_tags, "server_time": now_iso, **live_meta}

    fallback_id = items[0]["id"] if items else None
    live_meta = await _load_live_metadata(session, redis, fallback_id)
    fallback_tags = items[0].get("tags") if items else None
    return {
        "current": items[0] if items else None,
        "history": items[1:4] if len(items) > 1 else [],
        "related_tags": match_matrix.get_related_tags(fallback_tags, limit=8),
        "server_time": now_iso,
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


_YOUTUBE_HOSTS = {
    "youtube.com",
    "www.youtube.com",
    "m.youtube.com",
    "music.youtube.com",
    "youtu.be",
    "www.youtu.be",
}
_YOUTUBE_ID_RE = re.compile(r"^[A-Za-z0-9_-]{11}$")


def _parse_youtube_url(raw_url: str) -> tuple[str, str]:
    url = str(raw_url or "").strip()
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https"):
        raise ValueError("Le lien doit commencer par http:// ou https://.")
    host = (parsed.hostname or "").lower()
    if host not in _YOUTUBE_HOSTS:
        raise ValueError("Seuls les liens YouTube sont acceptés.")

    video_id = ""
    path_parts = [p for p in parsed.path.split("/") if p]
    if host in ("youtu.be", "www.youtu.be"):
        if path_parts:
            video_id = path_parts[0]
    else:
        if parsed.path == "/watch":
            video_id = (parse_qs(parsed.query).get("v") or [""])[0]
        elif len(path_parts) >= 2 and path_parts[0] in ("shorts", "embed", "live"):
            video_id = path_parts[1]

    if not _YOUTUBE_ID_RE.fullmatch(video_id):
        raise ValueError("Lien vidéo YouTube invalide ou incomplet.")

    return f"https://www.youtube.com/watch?v={video_id}", video_id


def _normalize_suggestion_tags(raw_tags: Optional[str]) -> Optional[str]:
    if not raw_tags:
        return None
    parts = [
        re.sub(r"\s+", " ", part.strip().lower())
        for part in str(raw_tags).split(",")
        if part.strip()
    ]
    unique = list(dict.fromkeys(parts))
    joined = ",".join(unique)
    return joined[:255] if joined else None


class TrackSuggestionInput(BaseModel):
    youtube_url: str = Field(min_length=8, max_length=500)
    tags: Optional[str] = Field(default=None, max_length=255)


@router.post("/suggestions", status_code=status.HTTP_201_CREATED)
async def submit_track_suggestion(
    payload: TrackSuggestionInput,
    request: Request,
    session: AsyncSession = Depends(get_db_session),
    redis: aioredis.Redis = Depends(get_redis),
):
    """Enregistre une proposition YouTube dans la file privée (/admin) sans téléchargement automatique."""
    from app.api.v1.votes import _extract_client_ip, _hash_ip_daily

    try:
        canonical_url, video_id = _parse_youtube_url(payload.youtube_url)
    except ValueError as err:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(err),
        ) from err

    if redis is not None:
        ip_hash = _hash_ip_daily(_extract_client_ip(request))
        rate_key = f"rate_suggest:{ip_hash}"
        count = await redis.incr(rate_key)
        if count == 1:
            await redis.expire(rate_key, 3600)
        if count > 10:
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail="Trop de propositions envoyées. Réessayez plus tard.",
            )

    clean_tags = _normalize_suggestion_tags(payload.tags)
    suggestion = TrackSuggestion(
        youtube_url=canonical_url,
        youtube_video_id=video_id,
        tags=clean_tags,
        status="pending",
    )
    session.add(suggestion)
    await session.commit()
    await session.refresh(suggestion)
    return {
        "ok": True,
        "id": suggestion.id,
        "youtube_url": suggestion.youtube_url,
        "tags": suggestion.tags,
    }


@router.post("/skip")
async def public_skip(
    session: AsyncSession = Depends(get_db_session),
    redis: aioredis.Redis = Depends(get_redis),
):
    """Skip public autorisé uniquement si le morceau actif possède à la fois 'rap' et 'typebeat'."""
    from app.api.v1.master import execute_skip_with_fx

    track = None
    current_raw = await redis.get("current_track_id") if redis is not None else None
    if current_raw is not None:
        try:
            res = await session.execute(select(Track).where(Track.id == int(current_raw)).limit(1))
            track = res.scalars().first()
        except (TypeError, ValueError):
            track = None

    if track is None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Aucune piste active disponible pour le skip.",
        )

    if not _is_public_skip_eligible(track.tags):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Le skip public est réservé aux morceaux typebeat + (rap ou freestyle).",
        )

    cooldown_key = "public_skip_cooldown"
    track_lock_key = f"public_skip_track:{track.id}"
    if redis is not None:
        cooldown_acquired = await redis.set(cooldown_key, "1", ex=PUBLIC_SKIP_COOLDOWN_SEC, nx=True)
        if not cooldown_acquired:
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail="Un skip vient d'être déclenché, patientez quelques secondes.",
            )
        track_acquired = await redis.set(track_lock_key, "1", ex=PUBLIC_SKIP_TRACK_LOCK_SEC, nx=True)
        if not track_acquired:
            if hasattr(redis, "delete"):
                await redis.delete(cooldown_key)
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Skip déjà déclenché pour ce titre.",
            )

    try:
        return await execute_skip_with_fx(session)
    except Exception:
        if redis is not None and hasattr(redis, "delete"):
            await redis.delete(track_lock_key)
            await redis.delete(cooldown_key)
        raise