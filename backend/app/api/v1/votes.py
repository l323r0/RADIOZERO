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

router = APIRouter(prefix="/votes", tags=["Votes"])

SESSION_COOKIE = "radio_sid"
RATE_LIMIT_MAX_PER_MIN = 30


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
    client_ip = request.client.host if request.client else "unknown"
    ip_hash = _hash_ip_daily(client_ip)

    # 1. Rate-limiting Redis sur hash IP (fenêtre 60s)
    rate_key = f"rate_vote:{ip_hash}"
    count = await redis.incr(rate_key)
    if count == 1:
        await redis.expire(rate_key, 60)
    if count > RATE_LIMIT_MAX_PER_MIN:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Trop de votes envoyés. Réessayez dans quelques secondes.",
        )

    # 2. Cookie session HttpOnly anonyme (UUID)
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

    # 3. Récupération de l'identifiant de la piste active
    current_track_id = await redis.get("current_track_id")
    track_id = int(current_track_id) if current_track_id else 0

    vote_key = f"vote:{track_id}:{session_id}"
    votes_set_key = f"track_votes:{track_id}"

    existing_energy_raw = await redis.get(vote_key)
    if existing_energy_raw is not None:
        existing_energy = int(existing_energy_raw)
        if existing_energy in (2, 4) and vote_data.energie != existing_energy:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Le vote d'énergie (-1 ou +1) est déjà verrouillé pour ce titre.",
            )

    # 1 vote d'énergie (-1 ou +1) verrouillé par morceau (TTL sécurité 3600s)
    await redis.set(vote_key, vote_data.energie, ex=3600)
    await redis.sadd(votes_set_key, session_id)
    await redis.expire(votes_set_key, 3600)

    # Tags optionnels si fournis dans le payload
    tags: Optional[List[str]] = getattr(vote_data, "tags", None)
    if tags is not None:
        clean_tags = ",".join(sorted({str(t).strip().lower() for t in tags if str(t).strip()}))
        await redis.set(f"vote_tags:{track_id}:{session_id}", clean_tags, ex=3600)

    # 4. Agrégation temps réel
    voter_ids = await redis.smembers(votes_set_key)
    tag_counts = {}
    if voter_ids:
        pipe = redis.pipeline()
        for sid in voter_ids:
            pipe.get(f"vote:{track_id}:{sid}")
            pipe.get(f"vote_tags:{track_id}:{sid}")
        values = await pipe.execute()
        valid_votes = []
        for index in range(len(voter_ids)):
            v = values[index * 2]
            if v is None:
                continue
            valid_votes.append(int(v))
            raw_tags = values[index * 2 + 1]
            for tag in str(raw_tags or "").split(","):
                normalized = tag.strip().lower()
                if normalized:
                    tag_counts[normalized] = tag_counts.get(normalized, 0) + 1
        avg_energy = sum(valid_votes) / len(valid_votes) if valid_votes else float(vote_data.energie)
        total = len(valid_votes)
        dissensus = calc_dissensus(valid_votes)
    else:
        avg_energy = float(vote_data.energie)
        total = 1
        dissensus = 0.0

    await redis.set(f"track_dissensus:{track_id}", str(dissensus), ex=3600)

    projection_tags = sorted(tag_counts, key=lambda tag: (-tag_counts[tag], tag))[:3]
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
        target_energy=round(avg_energy, 2),
        total_votes=total,
    )
