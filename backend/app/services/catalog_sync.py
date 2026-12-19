from datetime import datetime
import logging
from typing import Dict, Tuple, Type
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.track import FX, Jingle, Track
from app.services.scoring import check_track_file_exists

logger = logging.getLogger("radio.catalog_sync")


async def _audit_entity_model(
    session: AsyncSession,
    model_cls: Type,
    label: str,
    checked_at: datetime,
) -> Tuple[int, int, int]:
    """
    Audite une table d'entités audio (Track, Jingle ou FX) et met à jour
    is_available, disabled_reason et last_checked_at selon la présence sur disque.
    Retourne (total, disponibles, manquants).
    """
    stmt = select(model_cls)
    res = await session.execute(stmt)
    items = list(res.scalars().all())

    total = len(items)
    available = 0

    for item in items:
        file_present = check_track_file_exists(item.path)
        item_label = getattr(item, "titre", None) or getattr(item, "name", f"ID={item.id}")
        changed = item.is_available != file_present

        item.last_checked_at = checked_at
        if not file_present:
            item.is_available = False
            item.disabled_reason = "file_missing"
        else:
            item.is_available = True
            if item.disabled_reason == "file_missing":
                item.disabled_reason = None

        session.add(item)

        if changed:
            status_msg = "rétabli" if file_present else "manquant"
            log_fn = logger.info if file_present else logger.warning
            log_fn(f"[Audit Catalogue] {label} {status_msg} ID={item.id} '{item_label}' -> {item.path}")

        if file_present:
            available += 1

    return total, available, total - available


async def sync_catalog_availability(session: AsyncSession) -> Dict[str, int]:
    """
    Scanne l'ensemble du catalogue (musiques, jingles et FX) et met à jour
    'is_available', 'disabled_reason' et 'last_checked_at' selon le disque.
    """
    now_naive = datetime.utcnow()
    t_total, t_avail, t_miss = await _audit_entity_model(session, Track, "Morceau", now_naive)
    j_total, j_avail, j_miss = await _audit_entity_model(session, Jingle, "Jingle", now_naive)
    f_total, f_avail, f_miss = await _audit_entity_model(session, FX, "FX", now_naive)

    await session.commit()

    logger.info(
        f"[Audit Catalogue] Terminé : Musiques ({t_avail}/{t_total} dispo, {t_miss} manquantes) | "
        f"Jingles ({j_avail}/{j_total} dispo, {j_miss} manquants) | "
        f"FX ({f_avail}/{f_total} dispo, {f_miss} manquants)"
    )

    return {
        "tracks_total": t_total,
        "tracks_available": t_avail,
        "tracks_missing": t_miss,
        "jingles_total": j_total,
        "jingles_available": j_avail,
        "jingles_missing": j_miss,
        "fx_total": f_total,
        "fx_available": f_avail,
        "fx_missing": f_miss,
    }
