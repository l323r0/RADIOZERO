"""
Endpoints Console Maître (Lot 5).
Protégés par ADMIN_TOKEN (cookie HttpOnly ou header X-Api-Token) et rate-limités.
"""
import asyncio
import hashlib
import hmac
import json
import logging
import random
import secrets
from typing import Literal, Optional
import urllib.request
from fastapi import APIRouter, Depends, Header, HTTPException, Request, Response, status
from pydantic import BaseModel
from sqlalchemy import desc, func, or_, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession
import redis.asyncio as aioredis

from app.core.config import settings
from app.api.v1.radio import _normalize_suggestion_tags
from app.core.database import get_db_session, get_redis
from app.models.track import Creneau, FX, Track, TrackSuggestion
from app.services.catalog_sync import sync_catalog_availability
from app.services.match_matrix import match_matrix
from app.services.liquidsoap_control import is_fx_file_available, request_liquidsoap_skip
from app.services.selection_context import get_selection_context, read_active_vote_breakdown

logger = logging.getLogger("radio.api.master")

router = APIRouter(prefix="/master", tags=["Console Maître"])

ADMIN_COOKIE_NAME = "radio_admin_session"
ADMIN_LOGIN_MAX_FAILS = 5
ADMIN_LOGIN_WINDOW_SEC = 900

CANONICAL_TAGS = {
    "afro",
    "jazz",
    "fusion",
    "rock",
    "freestyle",
    "rap",
    "g-funk",
    "hyperpop",
    "reggae",
    "funk",
    "disco",
    "pop",
    "dnb",
    "breakbeat",
    "house",
    "techno",
    "sample",
    "typebeat",
    "acoustic",
    "drumless",
    "fouronthefloor",
}


def _expected_admin_token() -> str:
    return (settings.ADMIN_TOKEN or settings.LIQUIDSOAP_API_TOKEN or "").strip()


def _admin_cookie_token(expected: str) -> str:
    return hmac.new(
        settings.SECRET_KEY.encode("utf-8"),
        f"admin-session:{expected}".encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()[:32]


def _verify_master_token(
    x_api_token: str | None,
    request: Optional[Request] = None,
) -> None:
    expected = _expected_admin_token()
    if not expected:
        return
    if x_api_token and secrets.compare_digest(x_api_token, expected):
        return
    if request is not None:
        cookie_val = request.cookies.get(ADMIN_COOKIE_NAME)
        if cookie_val and secrets.compare_digest(cookie_val, _admin_cookie_token(expected)):
            return
    raise HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Authentification Console Maître requise.",
    )


class AdminLoginInput(BaseModel):
    token: str


@router.post("/login")
async def admin_login(
    payload: AdminLoginInput,
    request: Request,
    response: Response,
    redis: aioredis.Redis = Depends(get_redis),
):
    """Authentifie la Console Maître et pose un cookie HttpOnly."""
    client_ip = (
        request.headers.get("X-Real-IP")
        or (request.client.host if request.client else None)
        or "unknown"
    )
    fail_key = f"admin_login_fail:{client_ip}"
    fails_raw = await redis.get(fail_key)
    if fails_raw and int(fails_raw) >= ADMIN_LOGIN_MAX_FAILS:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Trop de tentatives. Réessaie dans 15 minutes.",
        )

    expected = _expected_admin_token()
    if expected and not secrets.compare_digest(payload.token.strip(), expected):
        cnt = await redis.incr(fail_key)
        if cnt == 1:
            await redis.expire(fail_key, ADMIN_LOGIN_WINDOW_SEC)
        logger.warning("[Admin] Échec de connexion depuis %s (%s/%s)", client_ip, cnt, ADMIN_LOGIN_MAX_FAILS)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Token Maître invalide.",
        )

    await redis.delete(fail_key)
    is_https = request.headers.get("X-Forwarded-Proto") == "https" or request.url.scheme == "https"
    response.set_cookie(
        key=ADMIN_COOKIE_NAME,
        value=_admin_cookie_token(expected) if expected else "open",
        httponly=True,
        samesite="strict",
        secure=is_https,
        max_age=7 * 86400,
        path="/api/v1/master",
    )
    logger.info("[Admin] Session ouverte depuis %s", client_ip)
    return {"authenticated": True}


@router.post("/logout")
async def admin_logout(response: Response):
    response.delete_cookie(key=ADMIN_COOKIE_NAME, path="/api/v1/master")
    return {"authenticated": False}


@router.get("/session")
async def admin_session(
    request: Request,
    x_api_token: str | None = Header(None),
):
    _verify_master_token(x_api_token, request)
    return {"authenticated": True}


def _fetch_icecast_stats_sync() -> dict:
    url = f"http://{settings.ICECAST_HOST}:{settings.ICECAST_PORT}/status-json.xsl"
    try:
        with urllib.request.urlopen(url, timeout=2) as resp:
            raw = json.loads(resp.read().decode("utf-8"))
        sources = raw.get("icestats", {}).get("source", [])
        if isinstance(sources, dict):
            sources = [sources]
        mounts = {}
        total = 0
        for src in sources:
            listenurl = str(src.get("listenurl") or "")
            mount = "/" + listenurl.rsplit("/", 1)[-1] if "/" in listenurl else listenurl
            listeners = int(src.get("listeners") or 0)
            mounts[mount] = listeners
            total += listeners
        return {"online": True, "listeners_total": total, "mounts": mounts}
    except Exception:
        return {"online": False, "listeners_total": 0, "mounts": {}}


@router.get("/status")
async def get_master_status(
    request: Request = None,
    x_api_token: str | None = Header(None),
    session: AsyncSession = Depends(get_db_session),
    redis: aioredis.Redis = Depends(get_redis),
):
    """État synthétique pour la vue /admin (monitoring mobile & desktop)."""
    _verify_master_token(x_api_token, request)
    current_track_id_raw = await redis.get("current_track_id")
    current_track_id = int(current_track_id_raw) if current_track_id_raw else None

    tracks_total = (await session.execute(select(func.count(Track.id)))).scalar() or 0
    tracks_available = (
        await session.execute(select(func.count(Track.id)).where(Track.is_available.is_(True)))
    ).scalar() or 0

    current_track = None
    if current_track_id is not None:
        res_t = await session.execute(select(Track).where(Track.id == current_track_id).limit(1))
        t = res_t.scalars().first()
        if t:
            current_track = {
                "id": t.id,
                "titre": t.titre,
                "artiste": t.artiste,
                "tags": t.tags,
                "bpm": round(float(t.bpm), 1) if t.bpm else None,
            }

    alpha, _target_energy, target_tags, slot_tags = await get_selection_context(session, redis)
    _energies, _tag_counts, _energy_deltas, active_votes = await read_active_vote_breakdown(redis)
    arc_raw = await redis.get("arc_projection_tags")
    arc_tags = [x for x in (arc_raw or "").split(",") if x] if isinstance(arc_raw, str) else []

    icecast = await asyncio.to_thread(_fetch_icecast_stats_sync)

    return {
        "status": "ok",
        "matrix_size": match_matrix.size,
        "tracks_total": int(tracks_total),
        "tracks_available": int(tracks_available),
        "current_track_id": current_track_id,
        "current_track": current_track,
        "icecast": icecast,
        "selection": {
            "alpha": round(float(alpha), 2),
            "active_votes": int(active_votes),
            "target_tags": sorted(target_tags),
            "slot_tags": sorted(slot_tags),
            "arc_tags": arc_tags,
        },
    }


@router.post("/catalog-sync")
async def trigger_master_catalog_sync(
    request: Request = None,
    x_api_token: str | None = Header(None),
    session: AsyncSession = Depends(get_db_session),
):
    """Ré-audite les fichiers et reconstruit la MatchMatrix depuis /admin."""
    _verify_master_token(x_api_token, request)
    stats = await sync_catalog_availability(session)
    res = await session.execute(select(Track).where(Track.is_available.is_(True)))
    tracks = list(res.scalars().all())
    match_matrix.build(tracks)
    logger.info("[Admin] Catalog sync exécuté : matrix_size=%s", match_matrix.size)
    return {"status": "success", "synced": stats, "matrix_size": match_matrix.size}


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
    request: Request = None,
    x_api_token: str | None = Header(None),
    session: AsyncSession = Depends(get_db_session),
):
    _verify_master_token(x_api_token, request)
    logger.info("[Admin] Skip demandé")
    return await execute_skip_with_fx(session)


@router.post("/fx/{fx_id}")
async def trigger_fx(
    fx_id: int,
    request: Request = None,
    x_api_token: str | None = Header(None),
):
    """Les FX sont réservés aux demandes de skip."""
    _verify_master_token(x_api_token, request)
    raise HTTPException(
        status_code=status.HTTP_410_GONE,
        detail=f"Le FX {fx_id} ne peut être déclenché que par une demande de skip.",
    )


@router.post("/jingle/{jingle_id}")
async def trigger_jingle(
    jingle_id: int,
    request: Request = None,
    x_api_token: str | None = Header(None),
):
    """Déclenchement manuel d'un jingle non encore câblé à Liquidsoap (Lot 6)."""
    _verify_master_token(x_api_token, request)
    raise HTTPException(
        status_code=status.HTTP_501_NOT_IMPLEMENTED,
        detail=f"Le déclenchement du jingle {jingle_id} n'est pas encore câblé à Liquidsoap.",
    )


class SuggestionStatusUpdate(BaseModel):
    status: Literal["pending", "approved", "rejected"]


@router.get("/suggestions")
async def list_suggestions(
    request: Request = None,
    x_api_token: str | None = Header(None),
    session: AsyncSession = Depends(get_db_session),
):
    """Liste privée des propositions YouTube soumises par le public."""
    _verify_master_token(x_api_token, request)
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
    request: Request = None,
    x_api_token: str | None = Header(None),
    session: AsyncSession = Depends(get_db_session),
):
    _verify_master_token(x_api_token, request)
    result = await session.execute(
        select(TrackSuggestion).where(TrackSuggestion.id == suggestion_id).limit(1)
    )
    item = result.scalars().first()
    if not item:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Proposition introuvable.")
    item.status = payload.status
    session.add(item)
    await session.commit()
    logger.info("[Admin] Proposition %s -> %s", suggestion_id, payload.status)
    return {"id": item.id, "status": item.status}


@router.delete("/suggestions/{suggestion_id}")
async def delete_suggestion(
    suggestion_id: int,
    request: Request = None,
    x_api_token: str | None = Header(None),
    session: AsyncSession = Depends(get_db_session),
):
    _verify_master_token(x_api_token, request)
    result = await session.execute(
        select(TrackSuggestion).where(TrackSuggestion.id == suggestion_id).limit(1)
    )
    item = result.scalars().first()
    if not item:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Proposition introuvable.")
    await session.delete(item)
    await session.commit()
    logger.info("[Admin] Proposition %s supprimée", suggestion_id)
    return {"deleted": True, "id": suggestion_id}


@router.get("/creneaux")
async def list_master_creneaux(
    request: Request = None,
    x_api_token: str | None = Header(None),
    session: AsyncSession = Depends(get_db_session),
):
    """Liste privée des créneaux à venir pour modération dans /admin."""
    _verify_master_token(x_api_token, request)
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
    request: Request = None,
    x_api_token: str | None = Header(None),
    session: AsyncSession = Depends(get_db_session),
):
    _verify_master_token(x_api_token, request)
    result = await session.execute(
        select(Creneau).where(Creneau.id == creneau_id).limit(1)
    )
    item = result.scalars().first()
    if not item:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Créneau introuvable.")
    await session.delete(item)
    await session.commit()
    logger.info("[Admin] Créneau %s supprimé", creneau_id)
    return {"deleted": True, "id": creneau_id}


class MasterTrackUpdate(BaseModel):
    tags: Optional[str] = None
    is_available: Optional[bool] = None


@router.get("/tracks")
async def list_master_tracks(
    q: str = "",
    limit: int = 30,
    request: Request = None,
    x_api_token: str | None = Header(None),
    session: AsyncSession = Depends(get_db_session),
):
    """Recherche rapide de morceaux pour micro-curation depuis /admin."""
    _verify_master_token(x_api_token, request)
    safe_limit = max(1, min(limit, 50))
    query = select(Track)
    term = q.strip()
    if term:
        pattern = f"%{term}%"
        conds = [
            Track.titre.ilike(pattern),
            Track.artiste.ilike(pattern),
            Track.tags.ilike(pattern),
        ]
        if term.isdigit():
            conds.append(Track.id == int(term))
        query = query.where(or_(*conds))
    result = await session.execute(
        query.order_by(desc(Track.is_available), desc(Track.id)).limit(safe_limit)
    )
    rows = result.scalars().all()
    return [
        {
            "id": t.id,
            "titre": t.titre,
            "artiste": t.artiste,
            "tags": t.tags or "",
            "bpm": round(float(t.bpm), 1) if t.bpm else None,
            "is_available": bool(t.is_available),
            "play_count": int(t.play_count or 0),
        }
        for t in rows
    ]


@router.patch("/tracks/{track_id}")
async def update_master_track(
    track_id: int,
    payload: MasterTrackUpdate,
    request: Request = None,
    x_api_token: str | None = Header(None),
    session: AsyncSession = Depends(get_db_session),
):
    """Met à jour les tags ou la disponibilité d'un morceau et reconstruit la MatchMatrix."""
    _verify_master_token(x_api_token, request)
    result = await session.execute(select(Track).where(Track.id == track_id).limit(1))
    track = result.scalars().first()
    if not track:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Morceau introuvable.")

    if payload.tags is not None:
        normalized = _normalize_suggestion_tags(payload.tags)
        if not normalized:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Au moins un tag est requis.")
        invalid = [tg for tg in normalized.split(",") if tg not in CANONICAL_TAGS]
        if invalid:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Tag(s) invalide(s) : {', '.join(invalid)}",
            )
        track.tags = normalized

    if payload.is_available is not None:
        track.is_available = bool(payload.is_available)

    session.add(track)
    await session.commit()

    res_all = await session.execute(select(Track).where(Track.is_available.is_(True)))
    match_matrix.build(list(res_all.scalars().all()))
    logger.info("[Admin] Track %s mis à jour : tags=%s is_available=%s", track.id, track.tags, track.is_available)

    return {
        "id": track.id,
        "titre": track.titre,
        "artiste": track.artiste,
        "tags": track.tags or "",
        "bpm": round(float(track.bpm), 1) if track.bpm else None,
        "is_available": bool(track.is_available),
        "play_count": int(track.play_count or 0),
        "matrix_size": match_matrix.size,
    }

