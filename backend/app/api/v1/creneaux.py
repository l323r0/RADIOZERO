"""
API Créneaux Dédiés & Capability URL (Lot 9).
Source : docs/MANIFESTE_v2.md & docs/ALGORITHMES_v2.md.
"""
from datetime import datetime, timedelta, timezone
import secrets
from typing import List, Optional
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
import redis.asyncio as aioredis

from app.core.database import get_db_session, get_redis
from app.models.track import Creneau, Track
from app.services.selection_context import (
    ALPHA_CRENEAU,
    ALPHA_DERIVE,
    calc_alpha,
    get_active_creneau as load_active_creneau,
)

router = APIRouter(prefix="/creneaux", tags=["Créneaux Dédiés"])

PARIS_TZ = ZoneInfo("Europe/Paris")
CHECKIN_FENETRE_SEC = 3600
MAX_DUREE_SEC = 7200  # 2h max
MAX_HORIZON_DAYS = 7
MAX_CREATIONS_PER_DAY = 3
MIN_TRACKS_PER_HOUR = 20
MIN_TRACKS_ABSOLUTE = 15


class CreneauCreate(BaseModel):
    debut: datetime
    fin: datetime
    pseudo: str = Field(..., min_length=1, max_length=150)
    raison: str = Field(..., min_length=1, max_length=255)
    tags_focus: List[str] = Field(default_factory=list)
    contact: Optional[str] = Field(default=None, max_length=255)


def _to_utc_naive(dt: datetime) -> datetime:
    if dt.tzinfo is not None:
        return dt.astimezone(timezone.utc).replace(tzinfo=None)
    return dt


def _validate_paris_window(debut_utc: datetime, fin_utc: datetime, now_utc: datetime) -> None:
    if debut_utc < now_utc - timedelta(minutes=2):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Le créneau doit débuter dans le futur.",
        )
    if fin_utc > now_utc + timedelta(days=MAX_HORIZON_DAYS):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Réservation limitée à 7 jours maximum.",
        )
    d_local = debut_utc.replace(tzinfo=timezone.utc).astimezone(PARIS_TZ)
    f_local = fin_utc.replace(tzinfo=timezone.utc).astimezone(PARIS_TZ)
    if d_local.hour < 12:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Créneaux ouverts uniquement entre 12h00 et 00h00 (heure locale).",
        )
    same_day = f_local.date() == d_local.date()
    exact_midnight = (
        f_local.date() == d_local.date() + timedelta(days=1)
        and f_local.hour == 0
        and f_local.minute == 0
        and f_local.second == 0
        and f_local.microsecond == 0
    )
    if not (same_day or exact_midnight):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Créneaux ouverts uniquement entre 12h00 et 00h00 (heure locale).",
        )


@router.post("", status_code=status.HTTP_201_CREATED)
async def create_creneau(
    payload: CreneauCreate,
    request: Request = None,
    response: Response = None,
    session: AsyncSession = Depends(get_db_session),
    redis: Optional[aioredis.Redis] = Depends(get_redis),
):
    """Réserve un créneau dédié (2h max, 12h–00h Paris, J+7 max, contrôle stock) et génère un Lien Secret."""
    now_utc = datetime.utcnow()
    debut = _to_utc_naive(payload.debut)
    fin = _to_utc_naive(payload.fin)
    duree_sec = (fin - debut).total_seconds()
    if duree_sec <= 0 or duree_sec > MAX_DUREE_SEC:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Durée invalide (minimum > 0, maximum 2h).",
        )
    _validate_paris_window(debut, fin, now_utc)

    session_id = None
    if request is not None and redis is not None:
        from app.api.v1.votes import SESSION_COOKIE, _extract_client_ip, _hash_ip_daily
        import uuid

        client_ip = _extract_client_ip(request)
        ip_hash = _hash_ip_daily(client_ip)
        rate_key = f"rate_creneau_ip:{ip_hash}"
        count = await redis.incr(rate_key)
        if count == 1:
            await redis.expire(rate_key, 86400)
        if count > MAX_CREATIONS_PER_DAY:
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail="Limite quotidienne de réservations atteinte pour aujourd'hui.",
            )

        session_id = request.cookies.get(SESSION_COOKIE)
        if not session_id:
            session_id = str(uuid.uuid4())
            if response is not None:
                response.set_cookie(
                    key=SESSION_COOKIE,
                    value=session_id,
                    httponly=True,
                    samesite="lax",
                    max_age=86400 * 7,
                )
        existing_id_raw = await redis.get(f"creneau_session:{session_id}")
        if existing_id_raw:
            try:
                existing_res = await session.execute(
                    select(Creneau)
                    .where(Creneau.id == int(existing_id_raw), Creneau.fin > now_utc)
                    .limit(1)
                )
                if existing_res.scalars().first() is not None:
                    raise HTTPException(
                        status_code=status.HTTP_409_CONFLICT,
                        detail="Vous avez déjà une réservation active à venir. Annulez-la avant d'en créer une autre.",
                    )
            except HTTPException:
                raise
            except (TypeError, ValueError):
                pass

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
        required = max(MIN_TRACKS_ABSOLUTE, int((duree_sec / 3600.0) * MIN_TRACKS_PER_HOUR))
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
        contact=payload.contact.strip() if payload.contact else None,
        secret_token=token,
    )
    session.add(creneau)
    await session.commit()
    await session.refresh(creneau)

    if session_id and redis is not None:
        ttl = max(60, int((fin - now_utc).total_seconds()))
        await redis.set(f"creneau_session:{session_id}", str(creneau.id), ex=ttl)

    return {
        "id": creneau.id,
        "capability_url": f"/res/{token}",
        "token": token,
        "debut": creneau.debut.isoformat() + "Z",
        "fin": creneau.fin.isoformat() + "Z",
        "tags_focus": sorted(tags_norm),
    }


@router.get("/upcoming")
async def get_upcoming_creneaux(session: AsyncSession = Depends(get_db_session)):
    """Liste publique des créneaux à venir (sans token secret ni contact)."""
    now = datetime.utcnow()
    res = await session.execute(
        select(Creneau)
        .where(Creneau.fin > now)
        .order_by(Creneau.debut.asc())
        .limit(50)
    )
    rows = res.scalars().all()
    return [
        {
            "id": item.id,
            "debut": item.debut.isoformat() + "Z",
            "fin": item.fin.isoformat() + "Z",
            "pseudo": item.pseudo,
            "raison": item.raison,
            "tags_focus": [t for t in (item.tags_focus or "").split(",") if t],
            "checkin_ok": bool(item.checkin_ok),
        }
        for item in rows
    ]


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
            "debut": creneau.debut.isoformat() + "Z",
            "fin": creneau.fin.isoformat() + "Z",
        },
        "alpha": calc_alpha(now, creneau),
    }


@router.get("/{token}")
async def get_creneau_by_token(
    token: str,
    session: AsyncSession = Depends(get_db_session),
):
    """Retourne les détails d'un créneau via son Lien Secret."""
    res = await session.execute(select(Creneau).where(Creneau.secret_token == token))
    creneau = res.scalars().first()
    if not creneau:
        raise HTTPException(status_code=404, detail="Créneau introuvable.")

    now = datetime.utcnow()
    window_start = creneau.debut - timedelta(seconds=CHECKIN_FENETRE_SEC)
    checkin_open = (not creneau.checkin_ok) and (window_start <= now <= creneau.fin)
    return {
        "id": creneau.id,
        "debut": creneau.debut.isoformat() + "Z",
        "fin": creneau.fin.isoformat() + "Z",
        "pseudo": creneau.pseudo,
        "raison": creneau.raison,
        "tags_focus": [t for t in (creneau.tags_focus or "").split(",") if t],
        "checkin_ok": bool(creneau.checkin_ok),
        "checkin_at": creneau.checkin_at.isoformat() + "Z" if creneau.checkin_at else None,
        "checkin_open": checkin_open,
        "expired": now > creneau.fin,
        "alpha": calc_alpha(now, creneau),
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
