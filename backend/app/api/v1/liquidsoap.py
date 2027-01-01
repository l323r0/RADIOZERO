import asyncio
import logging
from datetime import datetime, timezone
from typing import Optional
from fastapi import APIRouter, Depends, Header, HTTPException, status
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
import redis.asyncio as aioredis

from app.api.v1.radio import get_now_playing_data
from app.api.v1.websockets import manager
from app.core.config import settings
from app.core.database import get_db_session, get_redis
from app.models.track import PlayHistory, Track
from app.services.selection_context import (
    consolidate_outgoing_votes as _consolidate_outgoing_votes,
    get_selection_context,
)
from app.services.scoring import check_track_file_exists, select_next_track_arc

logger = logging.getLogger("radio.api.liquidsoap")

router = APIRouter(prefix="/liquidsoap", tags=["Liquidsoap"])
LAST_RETURNED_TRACK_ID_KEY = "last_returned_track_id"
LAST_RETURNED_TRACK_TTL_SEC = 300
NEXT_PROJECTION_TAGS_KEY = "next_projection_tags"
CURRENT_TRACK_STARTED_AT_KEY = "current_track_started_at"
_next_selection_lock = asyncio.Lock()


def _compute_arc_projection_tags(tracks) -> list[str]:
    tag_counts: dict[str, int] = {}
    for step_track in tracks:
        seen_in_track = set()
        for raw_tag in str(getattr(step_track, "tags", "") or "").split(","):
            normalized = raw_tag.strip().lower()
            if normalized and normalized not in seen_in_track:
                seen_in_track.add(normalized)
                tag_counts[normalized] = tag_counts.get(normalized, 0) + 1
    return sorted(tag_counts, key=lambda tag: (-tag_counts[tag], tag))[:3]


def _escape_annotate_value(value: str) -> str:
    return value.replace("\\", "\\\\").replace('"', '\\"').replace("\n", " ").replace("\r", " ")


_ELECTRONIC_TAGS = {"house", "techno", "dnb", "breakbeat", "fouronthefloor"}


def _snap_to_downbeat(target: float, ticks, max_offset: float = 0.5) -> float:
    if not isinstance(ticks, (list, tuple)) or not ticks:
        return target
    downbeats = [float(t) for idx, t in enumerate(ticks) if idx % 4 == 0]
    candidates = downbeats or [float(t) for t in ticks]
    in_window = [t for t in candidates if abs(t - target) <= max_offset]
    if not in_window:
        return target
    return min(in_window, key=lambda t: (abs(t - target), t))


def compute_effective_cues(track) -> tuple[Optional[float], Optional[float]]:
    """
    Calcule (cue_in, cue_out) en secondes.
    Pour les morceaux électroniques >= 150 s :
    - entrée dans les 10 premiers % (plafonnée à 22 s) calée sur un downbeat ;
    - sortie anticipée dans les 20 derniers % (cible ~85 % ou outro_cue_sec si dans [80%..96%])
      calée sur un downbeat pour un enchaînement DJ dynamique.
    Les autres styles conservent le comportement prudent existant.
    """
    duration = getattr(track, "duration", None)
    if duration is None or float(duration) <= 0.0:
        return (None, None)

    dur_val = float(duration)
    ticks = getattr(track, "ticks", None)
    intro_cue = getattr(track, "intro_cue_sec", None)
    outro_cue = getattr(track, "outro_cue_sec", None)
    tags = getattr(track, "tags", None) or ""
    tag_set = {t.strip().lower() for t in str(tags).split(",") if t.strip()}
    is_electronic = bool(tag_set & _ELECTRONIC_TAGS)

    cue_in: Optional[float] = None
    max_in = min(22.0, dur_val * 0.10) if (is_electronic and dur_val >= 150.0) else 15.0
    if intro_cue is not None and 0.5 < float(intro_cue) <= max_in:
        snapped_in = _snap_to_downbeat(float(intro_cue), ticks)
        if 0.1 < snapped_in <= max_in and dur_val > snapped_in + 15.0:
            cue_in = round(snapped_in, 2)
    elif ticks:
        snapped_in = _snap_to_downbeat(0.0, ticks)
        if 0.1 < snapped_in <= 0.5 and dur_val > snapped_in + 15.0:
            cue_in = round(snapped_in, 2)

    cue_out: Optional[float] = None
    if is_electronic and dur_val >= 150.0:
        win_start = dur_val * 0.80
        win_end = min(dur_val - 2.0, dur_val * 0.96)
        if outro_cue is not None and win_start <= float(outro_cue) <= win_end:
            raw_out = float(outro_cue)
        else:
            raw_out = dur_val * 0.85
        snapped_out = _snap_to_downbeat(raw_out, ticks, max_offset=1.5)
        snapped_out = max(win_start, min(dur_val - 2.0, snapped_out))
        if snapped_out > (cue_in or 0.0) + 30.0:
            cue_out = round(snapped_out, 2)
    elif outro_cue is not None:
        outro_val = float(outro_cue)
        if outro_val > 10.0 and outro_val < dur_val - 3.0:
            raw_out = min(dur_val, outro_val + 2.5)
            cue_out = round(min(dur_val, _snap_to_downbeat(raw_out, ticks)), 2)

    return (cue_in, cue_out)


def _format_liquidsoap_uri(track) -> str:
    annotations = []
    bpm = getattr(track, "bpm", None)
    if bpm is not None:
        annotations.append(f'radio_bpm="{_escape_annotate_value(str(round(float(bpm), 2)))}"')
    camelot = getattr(track, "camelot", None)
    if camelot:
        annotations.append(f'radio_camelot="{_escape_annotate_value(str(camelot).strip())}"')
    intro_calme = getattr(track, "intro_calme", None)
    if intro_calme is not None:
        annotations.append(f'radio_intro_calme="{"true" if intro_calme else "false"}"')
    tags = getattr(track, "tags", None)
    if tags:
        annotations.append(f'radio_tags="{_escape_annotate_value(str(tags).strip())}"')
        track_tag_set = {t.strip().lower() for t in str(tags).split(",") if t.strip()}
        if track_tag_set & _ELECTRONIC_TAGS:
            annotations.append('liq_cross_duration="8.0"')
    centroid_in = getattr(track, "centroid_in", None)
    if centroid_in is not None and float(centroid_in) > 0.0:
        annotations.append(f'radio_centroid_in="{round(float(centroid_in), 1)}"')
    centroid_out = getattr(track, "centroid_out", None)
    if centroid_out is not None and float(centroid_out) > 0.0:
        annotations.append(f'radio_centroid_out="{round(float(centroid_out), 1)}"')
    onset_in = getattr(track, "onset_rate_in", None)
    if onset_in is not None and float(onset_in) > 0.0:
        annotations.append(f'radio_onset_in="{round(float(onset_in), 2)}"')
    onset_out = getattr(track, "onset_rate_out", None)
    if onset_out is not None and float(onset_out) > 0.0:
        annotations.append(f'radio_onset_out="{round(float(onset_out), 2)}"')
    cue_in, cue_out = compute_effective_cues(track)
    if cue_in is not None:
        annotations.append(f'liq_cue_in="{cue_in}"')
    if cue_out is not None:
        annotations.append(f'liq_cue_out="{cue_out}"')
    if not annotations:
        return track.path
    return f"annotate:{','.join(annotations)}:{track.path}"

_RECORD_STARTED_TRACK = """
local incoming_started_at = tonumber(ARGV[2])
local current_started_at = tonumber(redis.call("GET", KEYS[2]))
if current_started_at == nil or incoming_started_at >= current_started_at then
  redis.call("SET", KEYS[1], ARGV[1])
  redis.call("SET", KEYS[2], ARGV[2])
end
return 1
"""


@router.get("/next", response_class=PlainTextResponse)
async def get_next_track(
    x_api_token: str | None = Header(None),
    session: AsyncSession = Depends(get_db_session),
    redis: aioredis.Redis = Depends(get_redis),
):
    """
    Endpoint T-30 appelé de façon asynchrone par Liquidsoap via request.dynamic.
    1. Valide le token de sécurité interne (si configuré).
    2. Exécute le moteur Arc X=3 en excluant le dernier titre déjà renvoyé.
    3. Retourne le chemin du titre sélectionné sans le marquer comme diffusé.
       Une sélection vide renvoie 503; les erreurs inattendues restent des 5xx
       pour que Liquidsoap active son jingle de secours.
    """
    # 1. Vérification du token d'authentification interne
    if settings.LIQUIDSOAP_API_TOKEN and x_api_token != settings.LIQUIDSOAP_API_TOKEN:
        logger.warning("[Liquidsoap API] Tentative d'accès non autorisée avec token invalide.")
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Token d'authentification Liquidsoap invalide.",
        )

    async with _next_selection_lock:
        last_returned_raw = await redis.get(LAST_RETURNED_TRACK_ID_KEY)
        exclude_track_ids = set()
        if last_returned_raw is not None:
            try:
                exclude_track_ids.add(int(last_returned_raw))
            except (TypeError, ValueError):
                pass

        # 2. Consolidation des votes et chargement des préférences du créneau
        alpha, target_energy, target_tags, slot_tags = await get_selection_context(session, redis)

        # 3. Exécution du moteur Arc X=3 (Prochain Son)
        arc_selection = await select_next_track_arc(
            session,
            alpha=alpha,
            target_energy=target_energy,
            target_tags=target_tags,
            slot_tags=slot_tags,
            exclude_track_ids=exclude_track_ids,
        )
        selected_track = arc_selection[0] if arc_selection else None
        arc_res = arc_selection[1] if arc_selection else None

        if not selected_track or not selected_track.path:
            logger.warning("[Liquidsoap API] Aucun morceau valide sélectionné par l'algorithme.")
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Aucun morceau valide disponible pour la sélection.",
            )

        await redis.set(
            LAST_RETURNED_TRACK_ID_KEY,
            str(selected_track.id),
            ex=LAST_RETURNED_TRACK_TTL_SEC,
        )
        projected_tags = _compute_arc_projection_tags(
            getattr(arc_res, "trajectoire", None) or [selected_track]
        )
        await redis.set(
            NEXT_PROJECTION_TAGS_KEY,
            ",".join(projected_tags),
            ex=LAST_RETURNED_TRACK_TTL_SEC,
        )

    arc_ids = [int(t.id) for t in (getattr(arc_res, "trajectoire", None) or [selected_track])]
    votes_str = ",".join(sorted(target_tags.keys() if isinstance(target_tags, dict) else (target_tags or ()))) or "-"
    slot_str = ",".join(sorted(slot_tags)) if slot_tags else "-"
    logger.info(
        f"[Liquidsoap API] Piste sélectionnée (Arc X=3) : ID={selected_track.id} | Titre='{selected_track.titre}' "
        f"| Chemin='{selected_track.path}' | Score={arc_res.score if arc_res else 0.0} "
        f"| Fallback={arc_res.fallback_level if arc_res else 0} | HardCut={arc_res.hard_cut_fx if arc_res else False} "
        f"| Alpha={alpha:.2f} | Votes=[{votes_str}] | Slot=[{slot_str}] | Arc={arc_ids}"
    )
    return f"{_format_liquidsoap_uri(selected_track)}\n"


class TrackStartedPayload(BaseModel):
    path: str
    started_at: float = Field(ge=0, allow_inf_nan=False)


@router.post("/started")
async def track_started(
    payload: TrackStartedPayload,
    x_api_token: str | None = Header(None),
    session: AsyncSession = Depends(get_db_session),
    redis: aioredis.Redis = Depends(get_redis),
):
    if settings.LIQUIDSOAP_API_TOKEN and x_api_token != settings.LIQUIDSOAP_API_TOKEN:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Token d'authentification Liquidsoap invalide.",
        )

    res = await session.execute(
        select(Track)
        .where(Track.path == payload.path)
        .limit(1)
        .with_for_update()
    )
    track = res.scalars().first()
    if not track:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Piste introuvable pour ce chemin.",
        )

    # 1. Consolide les votes de la piste sortante
    await _consolidate_outgoing_votes(session, redis)

    started_at = datetime.fromtimestamp(payload.started_at, timezone.utc).replace(tzinfo=None)
    history_res = await session.execute(
        select(PlayHistory)
        .where(
            PlayHistory.track_id == track.id,
            PlayHistory.played_at == started_at,
        )
        .limit(1)
    )
    existing_start = history_res.scalars().first()

    if existing_start is None:
        track.last_played_date = started_at
        track.play_count = (track.play_count or 0) + 1
        session.add(track)
        session.add(PlayHistory(
            track_id=track.id,
            played_at=started_at,
            target_energy=None,
            total_votes=0,
        ))
    await session.commit()

    # L'ID actif n'est publié qu'après la persistance du démarrage.
    await redis.eval(
        _RECORD_STARTED_TRACK,
        2,
        "current_track_id",
        CURRENT_TRACK_STARTED_AT_KEY,
        str(track.id),
        str(round(payload.started_at * 1_000_000)),
    )
    # 3. Notifie l'UI WebSocket
    now_playing = await get_now_playing_data(session, redis)
    await manager.broadcast({"event": "now_playing", **now_playing})
    return {"ok": True, "track_id": track.id, "titre": track.titre}