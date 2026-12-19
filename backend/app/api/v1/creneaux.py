"""
API Créneaux Dédiés & Capability URL (Lot 9).
Source : docs/MANIFESTE.md (§4) & docs/ALGORITHMES.md (§1).
"""
from datetime import datetime, timedelta
import secrets
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db_session
from app.models.track import Creneau, Track

router = APIRouter(prefix="/creneaux", tags=["Créneaux Dédiés"])

ALPHA_DERIVE = 0.0
ALPHA_CRENEAU = 0.7
CHECKIN_FENETRE_SEC = 3600
RAMPE_SORTIE_SEC = 600
MAX_DUREE_SEC = 7200  # 2h max
MIN_TRACKS_PER_HOUR = 15


class CreneauCreate(BaseModel):
    debut: datetime
    fin: datetime
    pseudo: str = Field(..., min_length=1, max_length=150)
    raison: str = Field(..., min_length=1)
    tags_focus: List[str] = Field(default_factory=list)
    contact: Optional[str] = None


def calc_alpha(now: datetime, creneau: Optional[Creneau]) -> float:
    """Calcule la pondération alpha ∈ [0.0, 0.7] avec rampes d'entrée/sortie."""
    if creneau is None or not creneau.checkin_ok or creneau.checkin_at is None:
        return ALPHA_DERIVE

    if creneau.checkin_at <= now < creneau.debut:
        duree = max(1.0, (creneau.debut - creneau.checkin_at).total_seconds())
        ratio = (now - creneau.checkin_at).total_seconds() / duree
        return round(ALPHA_DERIVE + (ALPHA_CRENEAU - ALPHA_DERIVE) * ratio, 4)

    if creneau.debut <= now < creneau.fin:
        restant = (creneau.fin - now).total_seconds()
        if restant < RAMPE_SORTIE_SEC:
            ratio = max(0.0, restant / float(RAMPE_SORTIE_SEC))
            return round(ALPHA_DERIVE + (ALPHA_CRENEAU - ALPHA_DERIVE) * ratio, 4)
        return ALPHA_CRENEAU

    return ALPHA_DERIVE


@router.post("", status_code=status.HTTP_201_CREATED)
async def create_creneau(
    payload: CreneauCreate,
    session: AsyncSession = Depends(get_db_session),
):
    """Réserve un créneau dédié (2h max, contrôle stock compatible) et génère un Lien Secret."""
    debut = payload.debut.replace(tzinfo=None)
    fin = payload.fin.replace(tzinfo=None)
    duree_sec = (fin - debut).total_seconds()
    if duree_sec <= 0 or duree_sec > MAX_DUREE_SEC:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Durée invalide (minimum > 0, maximum 2h).",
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
    res = await session.execute(
        select(Creneau)
        .where(Creneau.fin >= now, Creneau.checkin_ok.is_(True))
        .order_by(Creneau.debut.asc())
        .limit(1)
    )
    creneau = res.scalars().first()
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
