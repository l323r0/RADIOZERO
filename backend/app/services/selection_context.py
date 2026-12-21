"""Chargement des préférences du public et du créneau pour la sélection Arc."""
import logging
from datetime import datetime
from typing import Optional, Set, Tuple

from sqlalchemy import desc, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.track import Creneau, PlayHistory

logger = logging.getLogger("radio.selection_context")

ALPHA_DERIVE = 0.0
ALPHA_CRENEAU = 0.7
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


async def _consolidate_current_votes(
    session: AsyncSession,
    redis,
    track_id: int,
) -> Tuple[Optional[float], Set[str]]:
    voter_ids = await redis.smembers(f"track_votes:{track_id}")
    if not voter_ids:
        return None, set()

    pipe = redis.pipeline()
    for voter_id in voter_ids:
        pipe.get(f"vote:{track_id}:{voter_id}")
        pipe.get(f"vote_tags:{track_id}:{voter_id}")
    values = await pipe.execute()

    energies = []
    tag_counts = {}
    for index in range(len(voter_ids)):
        energy = values[index * 2]
        if energy is None:
            continue
        energies.append(int(energy))
        raw_tags = values[index * 2 + 1]
        for tag in str(raw_tags or "").split(","):
            normalized = tag.strip().lower()
            if normalized:
                tag_counts[normalized] = tag_counts.get(normalized, 0) + 1

    if not energies:
        return None, set()

    target_energy = sum(energies) / len(energies)
    target_tags = set(sorted(tag_counts, key=lambda tag: (-tag_counts[tag], tag))[:3])
    history_result = await session.execute(
        select(PlayHistory)
        .where(PlayHistory.track_id == track_id)
        .order_by(desc(PlayHistory.played_at), desc(PlayHistory.id))
        .limit(1)
    )
    history_entry = history_result.scalars().first()
    if history_entry:
        history_entry.target_energy = round(target_energy, 2)
        history_entry.total_votes = len(energies)
        session.add(history_entry)

    return target_energy, target_tags


async def get_selection_context(
    session: AsyncSession,
    redis,
    now: Optional[datetime] = None,
) -> Tuple[float, Optional[float], Set[str], Set[str]]:
    """Retourne (alpha, énergie public, tags public, tags créneau)."""
    now = now or datetime.utcnow()
    target_energy, target_tags = await consolidate_outgoing_votes(session, redis)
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
        if current_track_id:
            return await _consolidate_current_votes(session, redis, int(current_track_id))
    except Exception as err:
        logger.warning("[Sélection] Consolidation des votes ignorée : %s", err)
    return None, set()
