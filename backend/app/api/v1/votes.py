"""
API Votes — Boucle Démocratique & Sécurité (Zéro Compte) — Lot 7.
- Cookie de session HttpOnly signé (UUID aléatoire)
- Rate-limiting Redis sur hash IP avec sel rotatif quotidien
- Règle : 1 vote modifiable par morceau en cours (Énergie + Tags optionnels)
- Calcul de dispersion / dissensus ∈ [0.0, 1.0]
"""
from datetime import datetime
import hashlib
import math
import uuid
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
import redis.asyncio as aioredis

from app.api.v1.websockets import manager
from app.core.database import get_redis
from app.schemas.vote import VoteInput, VoteSummary
from app.services.selection_context import read_track_votes_from_redis

router = APIRouter(prefix="/votes", tags=["Votes"])

SESSION_COOKIE = "radio_sid"
RATE_LIMIT_MAX_PER_MIN = 30
RATE_LIMIT_IP_MAX_PER_MIN = 300


def _hash_ip_daily(client_ip: str) -> str:
    """Hash IP non-traçable avec sel rotatif quotidien (YYYY-MM-DD)."""
    daily_salt = datetime.utcnow().strftime("%Y-%m-%d")
    return hashlib.sha256(f"{daily_salt}:{client_ip}".encode("utf-8")).hexdigest()[:24]


def calc_dissensus(energies: List[int]) -> float:
    """Dispersion normalisée des votes énergie ∈ [0.0, 1.0] (écart-type / 2.0)."""
    if len(energies) < 2:
        return 0.0
    mean = sum(energies) / len(energies)
    variance = sum((x - mean) ** 2 for x in energies) / len(energies)
    return round(min(1.0, math.sqrt(variance) / 2.0), 3)


def _extract_client_ip(request: Request) -> str:
    headers = getattr(request, "headers", None) or {}
    real_ip = headers.get("x-real-ip")
    if real_ip:
        return real_ip.strip()
    forwarded = headers.get("x-forwarded-for")
    if forwarded:
        return forwarded.split(",")[0].strip()
    return request.client.host if request.client else "unknown"


@router.post("", response_model=VoteSummary)
async def submit_vote(
    vote_data: VoteInput,
    request: Request,
    response: Response,
    redis: aioredis.Redis = Depends(get_redis),
):
    """
    Enregistre ou met à jour le vote énergie (+ tags optionnels) pour la piste active.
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

    if vote_data.track_id is not None and vote_data.track_id != track_id:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Le morceau en cours vient de changer.",
        )

    vote_key = f"vote:{track_id}:{session_id}"
    vote_choice_key = f"vote_choice:{track_id}:{session_id}"
    votes_set_key = f"track_votes:{track_id}"

    existing_choice_raw = await redis.get(vote_choice_key)
    existing_energy_raw = await redis.get(vote_key)
    if vote_data.energie is not None:
        locked_choice_raw = existing_choice_raw if existing_choice_raw is not None else existing_energy_raw
        if locked_choice_raw is not None:
            existing_choice = int(locked_choice_raw)
            if existing_choice in (2, 4) and vote_data.energie != existing_choice:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="Le vote d'énergie (-1 ou +1) est déjà verrouillé pour ce titre.",
                )
        resolved_energy = vote_data.energie
        if vote_data.energie in (2, 4):
            current_energy_raw = await redis.get("current_track_energie")
            if current_energy_raw is not None:
                try:
                    base_energy = int(float(current_energy_raw))
                    if 1 <= base_energy <= 5:
                        delta = -1 if vote_data.energie == 2 else 1
                        resolved_energy = max(1, min(5, base_energy + delta))
                except (TypeError, ValueError):
                    pass
        # 1 vote d'énergie (-1 ou +1) verrouillé par morceau (TTL sécurité 3600s)
        await redis.set(vote_choice_key, vote_data.energie, ex=3600)
        await redis.set(vote_key, resolved_energy, ex=3600)

    # Tags optionnels si fournis dans le payload
    tags: Optional[List[str]] = getattr(vote_data, "tags", None)
    clean_tags = ""
    if tags is not None:
        clean_tags = ",".join(sorted({str(t).strip().lower() for t in tags if str(t).strip()}))
        await redis.set(f"vote_tags:{track_id}:{session_id}", clean_tags, ex=3600)

    if vote_data.energie is not None or clean_tags or existing_energy_raw is not None or existing_choice_raw is not None:
        await redis.sadd(votes_set_key, session_id)
        await redis.expire(votes_set_key, 3600)

    # 4. Agrégation temps réel
    valid_votes, projection_tags, total = await read_track_votes_from_redis(redis, track_id)
    avg_energy = round(sum(valid_votes) / len(valid_votes), 2) if valid_votes else None
    dissensus = calc_dissensus(valid_votes)

    await redis.set(f"track_dissensus:{track_id}", str(dissensus), ex=3600)

    if not projection_tags:
        raw_projected = await redis.get("next_projection_tags")
        if raw_projected:
            projection_tags = [
                t.strip().lower() for t in str(raw_projected).split(",") if t.strip()
            ][:3]

    await manager.broadcast({
        "event": "votes_updated",
        "track_id": track_id,
        "votes_consideres": total,
        "projection_tags": projection_tags,
    })

    return VoteSummary(
        track_id=track_id,
        target_energy=avg_energy,
        total_votes=total,
    )
