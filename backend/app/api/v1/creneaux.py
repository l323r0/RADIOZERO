"""
API Créneaux Dédiés & Capability URL (Lot 9).
Source : docs/MANIFESTE.md (§4) & docs/ALGORITHMES.md (§1).
"""
from datetime import datetime, timedelta, timezone
import secrets
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db_session
from app.models.track import Creneau, Track
from app.services.selection_context import (
    ALPHA_CRENEAU,
    ALPHA_DERIVE,
    calc_alpha,
    get_active_creneau as load_active_creneau,
)

router = APIRouter(prefix="/creneaux", tags=["Créneaux Dédiés"])

CHECKIN_FENETRE_SEC = 3600
MAX_DUREE_SEC = 7200  # 2h max
MIN_TRACKS_PER_HOUR = 15


class CreneauCreate(BaseModel):
    debut: datetime
    fin: datetime
    pseudo: str = Field(..., min_length=1, max_length=150)
    raison: str = Field(..., min_length=1)
    tags_focus: List[str] = Field(default_factory=list)
    contact: Optional[str] = None


def _to_utc_naive(dt: datetime) -> datetime:
    if dt.tzinfo is not None:
        return dt.astimezone(timezone.utc).replace(tzinfo=None)
    return dt


@router.post("", status_code=status.HTTP_201_CREATED)
async def create_creneau(
    payload: CreneauCreate,
    session: AsyncSession = Depends(get_db_session),
):
    """Réserve un créneau dédié (2h max, contrôle stock compatible) et génère un Lien Secret."""
    debut = _to_utc_naive(payload.debut)
    fin = _to_utc_naive(payload.fin)
    duree_sec = (fin - debut).total_seconds()
    if duree_sec <= 0 or duree_sec > MAX_DUREE_SEC:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Durée invalide (minimum > 0, maximum 2h).",
        )

    overlap_res = await session.execute(
        select(Creneau)
        .where(Creneau.debut < fin, Creneau.fin > debut)
        .limit(1)
    )
    if overlap_res.scalars().first() is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Un créneau existe déjà sur cette plage horaire.",
        )

    tags_norm = {t.strip().lower() for t in payload.tags_focus if t.strip()}
    if tags_norm:
        res = await session.execute(select(Track).where(Track.activ.is_(True), Track.is_available.is_(True)))
        compatible = 0
        for tr in res.scalars().all():
            tr_tags = {t.strip().lower() for t in str(tr.tags or "").split(",") if t.strip()}
            if tr_tags & tags_norm:
                compatible += 1
        required = max(1, int((duree_sec / 3600.0) * MIN_TRACKS_PER_HOUR))
        if compatible < required:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Stock insuffisant ({compatible}/{required} titres compatibles) — ajoutez des tags ou réduisez la durée.",
            )

    token = secrets.token_urlsafe(24)
    creneau = Creneau(
        debut=debut,
        fin=fin,
        pseudo=payload.pseudo.strip(),
        raison=payload.raison.strip(),
        tags_focus=",".join(sorted(tags_norm)),
        contact=payload.contact,
        secret_token=token,
    )
    session.add(creneau)
    await session.commit()
    await session.refresh(creneau)

    return {
        "id": creneau.id,
        "capability_url": f"/res/{token}",
        "token": token,
        "debut": creneau.debut.isoformat(),
        "fin": creneau.fin.isoformat(),
        "tags_focus": sorted(tags_norm),
    }


@router.post("/{token}/checkin")
async def checkin_creneau(
    token: str,
    session: AsyncSession = Depends(get_db_session),
):
    """Valide le check-in dans la fenêtre [T-60 min, T-0]."""
    res = await session.execute(select(Creneau).where(Creneau.secret_token == token))
    creneau = res.scalars().first()
    if not creneau:
        raise HTTPException(status_code=404, detail="Créneau introuvable.")

    now = datetime.utcnow()
    window_start = creneau.debut - timedelta(seconds=CHECKIN_FENETRE_SEC)
    if now < window_start or now > creneau.fin:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Check-in autorisé uniquement entre T-60 min et la fin du créneau.",
        )

    creneau.checkin_ok = True
    creneau.checkin_at = now
    session.add(creneau)
    await session.commit()

    return {
        "status": "checked_in",
        "alpha": calc_alpha(now, creneau),
        "debut": creneau.debut.isoformat(),
        "fin": creneau.fin.isoformat(),
    }


@router.delete("/{token}")
async def cancel_creneau(
    token: str,
    session: AsyncSession = Depends(get_db_session),
):
    """Annule un créneau via son Lien Secret."""
    res = await session.execute(select(Creneau).where(Creneau.secret_token == token))
    creneau = res.scalars().first()
    if not creneau:
        raise HTTPException(status_code=404, detail="Créneau introuvable.")

    await session.delete(creneau)
    await session.commit()
    return {"status": "cancelled"}


@router.get("/active")
async def get_active_creneau(session: AsyncSession = Depends(get_db_session)):
    """Retourne le créneau actif ou imminent (check-in effectué) et l'alpha courant."""
    now = datetime.utcnow()
    creneau = await load_active_creneau(session, now)
    if not creneau:
        return {"creneau_actif": None, "alpha": ALPHA_DERIVE}

    return {
        "creneau_actif": {
            "pseudo": creneau.pseudo,
            "raison": creneau.raison,
            "tags_focus": [t for t in (creneau.tags_focus or "").split(",") if t],
            "debut": creneau.debut.isoformat(),
            "fin": creneau.fin.isoformat(),
        },
        "alpha": calc_alpha(now, creneau),
    }
