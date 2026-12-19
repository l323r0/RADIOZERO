"""
Algorithmes Prochaine Transition & Prochain Jingle (Lot 6).
Source : docs/ALGORITHMES.md (§2 & §3).
"""
from dataclasses import dataclass
from datetime import datetime, timedelta
import random
from typing import Optional, Sequence

PROBA_JINGLE = 1.0 / 3.0
COOLDOWN_JINGLE = timedelta(minutes=20)
DEFAULT_TRANSITION_BARS = 2


@dataclass
class TransitionPlan:
    mode: str  # 'FX_TRANSITION' | 'HARD_CUT_FX' | 'CROSSFADE_SIMPLE'
    duration_sec: float
    fx_path: Optional[str] = None
    fx_name: Optional[str] = None


@dataclass
class JinglePlan:
    jingle_id: Optional[int] = None
    jingle_path: Optional[str] = None
    placement: Optional[str] = None  # 'BETWEEN_A_B1' | 'DUCKING_B1'


def _two_bars_duration(bpm: Optional[float]) -> float:
    eff_bpm = float(bpm) if bpm and 40.0 < float(bpm) < 250.0 else 120.0
    return round((60.0 / eff_bpm) * 8.0, 3)


def algo_prochaine_transition(
    track_a: Optional[object],
    track_b: object,
    fx_samples: Sequence[object],
    hard_cut: bool = False,
) -> TransitionPlan:
    """
    Sélectionne la transition entre A et B1 (fenêtre dynamique 2 mesures).
    Fallback systématique : CROSSFADE_SIMPLE.
    """
    bpm_ref = getattr(track_a, "bpm", None) if track_a is not None else getattr(track_b, "bpm", 120.0)
    dur_sec = min(8.0, max(1.5, _two_bars_duration(bpm_ref)))
    available_fx = [fx for fx in fx_samples if getattr(fx, "is_available", True)]

    if hard_cut and available_fx:
        chosen = random.choice(available_fx)
        return TransitionPlan(
            mode="HARD_CUT_FX",
            duration_sec=float(getattr(chosen, "duration", 2.0) or 2.0),
            fx_path=getattr(chosen, "path", None),
            fx_name=getattr(chosen, "name", None),
        )

    if available_fx and random.random() < 0.5:
        chosen = random.choice(available_fx)
        return TransitionPlan(
            mode="FX_TRANSITION",
            duration_sec=dur_sec,
            fx_path=getattr(chosen, "path", None),
            fx_name=getattr(chosen, "name", None),
        )

    return TransitionPlan(mode="CROSSFADE_SIMPLE", duration_sec=dur_sec)


def algo_prochain_jingle(
    track_b: object,
    jingles: Sequence[object],
    now: Optional[datetime] = None,
) -> JinglePlan:
    """
    Sélectionne optionnellement 1 jingle pour la jonction A -> B1
    (indépendant de la programmation, proba ~1/3, respecte COOLDOWN_JINGLE).
    Placement : DUCKING_B1 si B1.intro_calme == True, sinon BETWEEN_A_B1.
    """
    if random.random() > PROBA_JINGLE:
        return JinglePlan()

    now = now or datetime.utcnow()
    eligible = []
    for j in jingles:
        if not getattr(j, "activ", True) or not getattr(j, "is_available", True):
            continue
        last_played = getattr(j, "last_played_date", None)
        if last_played is not None and (now - last_played) < COOLDOWN_JINGLE:
            continue
        eligible.append(j)

    if not eligible:
        return JinglePlan()

    chosen = random.choice(eligible)
    intro_calme = bool(getattr(track_b, "intro_calme", False))
    placement = "DUCKING_B1" if intro_calme else "BETWEEN_A_B1"
    return JinglePlan(
        jingle_id=getattr(chosen, "id", None),
        jingle_path=getattr(chosen, "path", None),
        placement=placement,
    )
