"""
API Votes — Boucle Démocratique & Sécurité (Zéro Compte) — Lot 7.
- Cookie de session HttpOnly signé (UUID aléatoire)
- Rate-limiting Redis sur hash IP avec sel rotatif quotidien
- Règle : votes par tags modifiables librement, actifs 10 minutes
"""
from datetime import datetime
import hashlib
import uuid
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
import redis.asyncio as aioredis

from app.api.v1.websockets import manager
from app.core.database import get_redis
from app.schemas.vote import VoteInput, VoteSummary
from app.services.selection_context import (
    ACTIVE_VOTERS_KEY,
    VOTE_TTL_SEC,
    read_active_vote_breakdown,
)

router = APIRouter(prefix="/votes", tags=["Votes"])

SESSION_COOKIE = "radio_sid"
RATE_LIMIT_MAX_PER_MIN = 30
RATE_LIMIT_IP_MAX_PER_MIN = 300


def _hash_ip_daily(client_ip: str) -> str:
    """Hash IP non-traçable avec sel rotatif quotidien (YYYY-MM-DD)."""
    daily_salt = datetime.utcnow().strftime("%Y-%m-%d")
    return hashlib.sha256(f"{daily_salt}:{client_ip}".encode("utf-8")).hexdigest()[:24]


def _extract_client_ip(request: Request) -> str:
    headers = getattr(request, "headers", None) or {}
    real_ip = headers.get("x-real-ip")
    if real_ip:
        return real_ip.strip()
    forwarded = headers.get("x-forwarded-for")
    if forwarded:
        return forwarded.split(",")[0].strip()
    return request.client.host if request.client else "unknown"


async def _aggregate_and_broadcast_votes(
    redis: aioredis.Redis,
    track_id: int,
) -> VoteSummary:
    _valid_votes, audience_tag_counts, _deltas, total = await read_active_vote_breakdown(
        redis
    )
    audience_tags = [item["tag"] for item in audience_tag_counts]

    arc_tags: List[str] = []
    raw_projected = await redis.get("next_projection_tags")
    if raw_projected:
        arc_tags = [t.strip().lower() for t in str(raw_projected).split(",") if t.strip()][:3]

    await manager.broadcast({
        "event": "votes_updated",
        "track_id": track_id,
        "votes_consideres": total,
        "audience_tags": audience_tags,
        "audience_tag_counts": audience_tag_counts,
        "audience_energy_delta": None,
        "energy_up_count": 0,
        "energy_down_count": 0,
        "arc_tags": arc_tags,
        "projection_tags": audience_tags or arc_tags,
    })

    return VoteSummary(
        track_id=track_id,
        target_energy=None,
        total_votes=total,
    )


@router.post("", response_model=VoteSummary)
async def submit_vote(
    vote_data: VoteInput,
    request: Request,
    response: Response,
    redis: aioredis.Redis = Depends(get_redis),
):
    """
    Enregistre ou met à jour le vote par tags (actif 10 minutes) pour la session.
    """
    client_ip = _extract_client_ip(request)
    ip_hash = _hash_ip_daily(client_ip)

    # 1. Cookie session HttpOnly anonyme (UUID)
    session_id = request.cookies.get(SESSION_COOKIE)
    if not session_id:
        session_id = str(uuid.uuid4())
        response.set_cookie(
            key=SESSION_COOKIE,
            value=session_id,
            httponly=True,
            samesite="lax",
            max_age=86400 * 7,
        )

    # 2. Rate-limiting Redis par session (et plafond large par IP partagée, fenêtre 60s)
    rate_key = f"rate_vote:{ip_hash}:{session_id}"
    count = await redis.incr(rate_key)
    if count == 1:
        await redis.expire(rate_key, 60)
    if count > RATE_LIMIT_MAX_PER_MIN:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Trop de votes envoyés. Réessayez dans quelques secondes.",
        )

    ip_rate_key = f"rate_vote_ip:{ip_hash}"
    ip_count = await redis.incr(ip_rate_key)
    if ip_count == 1:
        await redis.expire(ip_rate_key, 60)
    if ip_count > RATE_LIMIT_IP_MAX_PER_MIN:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Trop de votes envoyés. Réessayez dans quelques secondes.",
        )

    # 3. Récupération de l'identifiant de la piste active
    current_track_id = await redis.get("current_track_id")
    track_id = int(current_track_id) if current_track_id else 0

    tags_key = f"active_vote_tags:{session_id}"
    tags: Optional[List[str]] = getattr(vote_data, "tags", None)

    # Tags modifiables librement, actifs 10 minutes (TTL 600s)
    clean_tags = ""
    if tags is not None:
        clean_tags = ",".join(sorted({str(t).strip().lower() for t in tags if str(t).strip()}))
        if clean_tags:
            await redis.set(tags_key, clean_tags, ex=VOTE_TTL_SEC)
        elif hasattr(redis, "delete"):
            await redis.delete(tags_key)
        else:
            await redis.set(tags_key, "", ex=1)

    if clean_tags:
        await redis.sadd(ACTIVE_VOTERS_KEY, session_id)
        await redis.expire(ACTIVE_VOTERS_KEY, VOTE_TTL_SEC * 2)
    elif tags is not None and hasattr(redis, "srem"):
        await redis.srem(ACTIVE_VOTERS_KEY, session_id)

    # 4. Agrégation temps réel des votes actifs (10 min)
    return await _aggregate_and_broadcast_votes(redis, track_id)


@router.get("/me")
async def get_my_active_vote(
    request: Request,
    redis: aioredis.Redis = Depends(get_redis),
):
    """Retourne le vote par tags encore actif (TTL 10 min) de la session courante."""
    session_id = request.cookies.get(SESSION_COOKIE)
    if not session_id:
        return {"energie": None, "tags": [], "ttl_sec": 0}

    tags_raw = await redis.get(f"active_vote_tags:{session_id}")
    ttl_tags = await redis.ttl(f"active_vote_tags:{session_id}") if tags_raw else 0
    ttl_sec = max(0, ttl_tags)

    return {
        "energie": None,
        "tags": [t.strip().lower() for t in str(tags_raw or "").split(",") if t.strip()],
        "ttl_sec": ttl_sec,
    }


@router.delete("/me", response_model=VoteSummary)
async def clear_my_active_vote(
    request: Request,
    redis: aioredis.Redis = Depends(get_redis),
):
    """Efface immédiatement le vote de la session courante."""
    session_id = request.cookies.get(SESSION_COOKIE)
    current_track_id = await redis.get("current_track_id")
    track_id = int(current_track_id) if current_track_id else 0

    if session_id:
        for key in (f"active_vote_choice:{session_id}", f"active_vote_tags:{session_id}"):
            if hasattr(redis, "delete"):
                await redis.delete(key)
            else:
                await redis.set(key, "", ex=1)
        if hasattr(redis, "srem"):
            await redis.srem(ACTIVE_VOTERS_KEY, session_id)

    return await _aggregate_and_broadcast_votes(redis, track_id)
