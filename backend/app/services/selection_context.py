"""Chargement des préférences du public et du créneau pour la sélection Arc."""
import logging
from datetime import datetime
from typing import Dict, List, Optional, Set, Tuple, Union

from sqlalchemy import desc, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.track import Creneau, PlayHistory
from app.services.arc_engine import ALPHA_CRENEAU, ALPHA_DERIVE

logger = logging.getLogger("radio.selection_context")

RAMPE_SORTIE_SEC = 600


def calc_alpha(now: datetime, creneau: Optional[Creneau]) -> float:
    """Calcule le poids du créneau avec rampes d'entrée et de sortie."""
    if creneau is None or not creneau.checkin_ok or creneau.checkin_at is None:
        return ALPHA_DERIVE

    if creneau.checkin_at <= now < creneau.debut:
        duration = max(1.0, (creneau.debut - creneau.checkin_at).total_seconds())
        ratio = (now - creneau.checkin_at).total_seconds() / duration
        return round(ALPHA_DERIVE + (ALPHA_CRENEAU - ALPHA_DERIVE) * ratio, 4)

    if creneau.debut <= now < creneau.fin:
        remaining = (creneau.fin - now).total_seconds()
        if remaining < RAMPE_SORTIE_SEC:
            ratio = max(0.0, remaining / float(RAMPE_SORTIE_SEC))
            return round(ALPHA_DERIVE + (ALPHA_CRENEAU - ALPHA_DERIVE) * ratio, 4)
        return ALPHA_CRENEAU

    return ALPHA_DERIVE


async def get_active_creneau(
    session: AsyncSession,
    now: datetime,
) -> Optional[Creneau]:
    result = await session.execute(
        select(Creneau)
        .where(Creneau.fin >= now, Creneau.checkin_ok.is_(True))
        .order_by(Creneau.debut.asc())
        .limit(1)
    )
    return result.scalars().first()


VOTE_TTL_SEC = 600
ACTIVE_VOTERS_KEY = "active_voters"


async def read_active_vote_breakdown(
    redis,
    base_energy: Optional[int] = None,
) -> Tuple[List[int], List[dict], List[int], int]:
    """
    Lit les votes par tags actifs (TTL 10 min) depuis Redis avec les comptes par tag.
    Ignore les anciens votes énergie éventuellement encore présents en Redis.
    Retourne ([], [{"tag": str, "count": int}], [], voter_count).
    """
    voter_ids = await redis.smembers(ACTIVE_VOTERS_KEY)
    if not voter_ids:
        return [], [], [], 0

    voter_list = list(voter_ids)
    pipe = redis.pipeline()
    for sid in voter_list:
        pipe.get(f"active_vote_tags:{sid}")
    values = await pipe.execute()

    tag_counts = {}
    voter_count = 0
    expired_sids = []

    for index, sid in enumerate(voter_list):
        raw_tags = values[index]
        session_tags = [
            tag.strip().lower()
            for tag in str(raw_tags or "").split(",")
            if tag.strip()
        ]
        if not session_tags:
            expired_sids.append(sid)
            continue

        voter_count += 1
        for tag in session_tags:
            tag_counts[tag] = tag_counts.get(tag, 0) + 1

    if expired_sids and hasattr(redis, "srem"):
        try:
            await redis.srem(ACTIVE_VOTERS_KEY, *expired_sids)
        except Exception:
            pass

    sorted_tags = sorted(tag_counts, key=lambda tag: (-tag_counts[tag], tag))[:5]
    tag_items = [{"tag": tag, "count": tag_counts[tag]} for tag in sorted_tags]
    return [], tag_items, [], voter_count


async def read_active_votes_from_redis(
    redis,
    base_energy: Optional[int] = None,
) -> Tuple[List[int], List[str], List[int], int]:
    """
    Lit les votes par tags actifs (TTL 10 min) depuis Redis.
    Retourne ([], top_tags, [], voter_count).
    """
    energies, tag_items, deltas, voter_count = await read_active_vote_breakdown(
        redis, base_energy=base_energy
    )
    return energies, [item["tag"] for item in tag_items], deltas, voter_count


async def read_track_votes_from_redis(
    redis,
    track_id: int,
) -> Tuple[List[int], List[str], int]:
    """Lit les votes par tags d'une piste depuis Redis : ([], top_tags, voter_count)."""
    voter_ids = await redis.smembers(f"track_votes:{track_id}")
    if not voter_ids:
        return [], [], 0

    pipe = redis.pipeline()
    for voter_id in voter_ids:
        pipe.get(f"vote_tags:{track_id}:{voter_id}")
    values = await pipe.execute()

    tag_counts = {}
    voter_count = 0
    for index in range(len(voter_ids)):
        raw_tags = values[index]
        session_tags = [
            tag.strip().lower()
            for tag in str(raw_tags or "").split(",")
            if tag.strip()
        ]
        for tag in session_tags:
            tag_counts[tag] = tag_counts.get(tag, 0) + 1
        if session_tags:
            voter_count += 1

    top_tags = sorted(tag_counts, key=lambda tag: (-tag_counts[tag], tag))[:5]
    return [], top_tags, voter_count


async def _consolidate_current_votes(
    session: AsyncSession,
    redis,
    track_id: int,
) -> Tuple[Optional[float], Set[str]]:
    _energies, top_tags, voter_count = await read_track_votes_from_redis(redis, track_id)
    if voter_count == 0:
        return None, set()

    target_tags = set(top_tags)
    history_result = await session.execute(
        select(PlayHistory)
        .where(PlayHistory.track_id == track_id)
        .order_by(desc(PlayHistory.played_at), desc(PlayHistory.id))
        .limit(1)
    )
    history_entry = history_result.scalars().first()
    if history_entry:
        history_entry.total_votes = voter_count
        session.add(history_entry)

    return None, target_tags


async def read_current_vote_intent(redis) -> Tuple[Optional[float], Union[Set[str], Dict[str, float]]]:
    """Lit l'intention de vote courante depuis Redis (votes par tags actifs 10 min, sinon repli par piste) sans écriture SQL."""
    try:
        _energies, tag_items, _deltas, voter_count = await read_active_vote_breakdown(redis)
        if voter_count > 0:
            tag_weights = {item["tag"]: float(item["count"]) for item in tag_items}
            return None, tag_weights

        current_track_id = await redis.get("current_track_id")
        if not current_track_id:
            return None, set()
        _energies, top_tags, voter_count = await read_track_votes_from_redis(
            redis, int(current_track_id)
        )
        if voter_count == 0:
            return None, set()
        return None, set(top_tags)
    except Exception as err:
        logger.warning("[Sélection] Lecture des votes ignorée : %s", err)
        return None, set()


async def get_selection_context(
    session: AsyncSession,
    redis,
    now: Optional[datetime] = None,
) -> Tuple[float, Optional[float], Union[Set[str], Dict[str, float]], Set[str]]:
    """Retourne (alpha, None, tags public, tags créneau)."""
    now = now or datetime.utcnow()
    target_energy, target_tags = await read_current_vote_intent(redis)
    creneau = await get_active_creneau(session, now)
    slot_tags = {
        tag.strip().lower()
        for tag in (creneau.tags_focus or "").split(",")
        if tag.strip()
    } if creneau else set()
    return calc_alpha(now, creneau), target_energy, target_tags, slot_tags


async def consolidate_outgoing_votes(
    session: AsyncSession,
    redis,
) -> Tuple[Optional[float], Set[str]]:
    """Enregistre les votes de la piste sortante et retourne leur intention."""
    try:
        current_track_id = await redis.get("current_track_id")
        if not current_track_id:
            return None, set()
        track_id = int(current_track_id)

        _energies, top_tags, _deltas, voter_count = await read_active_votes_from_redis(redis)
        if voter_count > 0:
            history_result = await session.execute(
                select(PlayHistory)
                .where(PlayHistory.track_id == track_id)
                .order_by(desc(PlayHistory.played_at), desc(PlayHistory.id))
                .limit(1)
            )
            history_entry = history_result.scalars().first()
            if history_entry:
                history_entry.total_votes = voter_count
                session.add(history_entry)
            return None, set(top_tags)

        return await _consolidate_current_votes(session, redis, track_id)
    except Exception as err:
        logger.warning("[Sélection] Consolidation des votes ignorée : %s", err)
    return None, set()
