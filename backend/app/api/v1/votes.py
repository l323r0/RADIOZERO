from fastapi import APIRouter, Depends, HTTPException, Request, status
import redis.asyncio as aioredis
from app.core.database import get_redis
from app.schemas.vote import VoteInput, VoteSummary

router = APIRouter(prefix="/votes", tags=["Votes"])


@router.post("", response_model=VoteSummary)
async def submit_vote(
    vote_data: VoteInput,
    request: Request,
    redis: aioredis.Redis = Depends(get_redis),
):
    """
    Enregistre un vote pour la piste active avec restriction par IP.
    Utilise Redis comme tampon haute performance.
    """
    client_ip = request.client.host if request.client else "unknown"

    # Récupération de l'identifiant de la piste active
    current_track_id = await redis.get("current_track_id")
    track_id = int(current_track_id) if current_track_id else 0

    vote_key = f"vote:{track_id}:{client_ip}"
    votes_set_key = f"track_votes:{track_id}"

    # Enregistrement du vote dans Redis (avec TTL de sécurité de 3600s)
    await redis.set(vote_key, vote_data.energie, ex=3600)
    await redis.sadd(votes_set_key, client_ip)

    # Calcul de la moyenne/médiane en mémoire
    voter_ips = await redis.smembers(votes_set_key)
    if voter_ips:
        pipe = redis.pipeline()
        for ip in voter_ips:
            pipe.get(f"vote:{track_id}:{ip}")
        values = await pipe.execute()
        valid_votes = [int(v) for v in values if v is not None]
        avg_energy = sum(valid_votes) / len(valid_votes) if valid_votes else float(vote_data.energie)
        total = len(valid_votes)
    else:
        avg_energy = float(vote_data.energie)
        total = 1

    return VoteSummary(
        track_id=track_id,
        target_energy=round(avg_energy, 2),
        total_votes=total,
    )

