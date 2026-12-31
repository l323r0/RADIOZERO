"""
Moteur Prochain Son — Arc X=3 (Lot 4).
Source : docs/ALGORITHMES.md (§1).

Calcule une trajectoire [B1, B2, B3] via Beam Search (X=3, W=8, top_k=40),
applique les bonus/malus (écart culturel, nouveauté, fatigue des tags, hard-cut),
gère le repli 3 niveaux et tire B1 via Softmax Top-3.
"""
from dataclasses import dataclass, field
from datetime import datetime, timedelta
import math
import random
from typing import Dict, List, Mapping, Optional, Sequence, Set, Tuple, Union

from app.services.match_matrix import MatchMatrix, match_matrix as default_matrix

HORIZON_X = 3
BEAM_WIDTH = 8
TOP_K = 40
SOFTMAX_TOP_N = 3
MIN_BRANCHES_OK = 5

SEUIL_HARD_CUT = 0.35
PENALITE_HARD_CUT = -0.25

ACCOSTAGE: Tuple[Tuple[float, float], ...] = (
    (0.65, 0.35),  # A -> B1
    (0.50, 0.50),  # B1 -> B2
    (0.35, 0.65),  # B2 -> B3
)

ACCOSTAGE_CRENEAU: Tuple[Tuple[float, float], ...] = (
    (0.50, 0.50),  # A -> B1
    (0.45, 0.55),  # B1 -> B2
    (0.35, 0.65),  # B2 -> B3
)

COOLDOWN_TITRE = timedelta(hours=4)
MAX_ARTISTE_HIST = (2, 15)  # Max 2 occurrences sur 15 derniers titres

ALPHA_DERIVE = 0.0
ALPHA_CRENEAU = 0.8

BONUS_ECART_CULT = 0.20
BONUS_NOUVEAUTE = 0.20
MALUS_FATIGUE_TAG = -0.15


@dataclass
class ArcResult:
    """Résultat du moteur Arc X=3."""
    trajectoire: List[object] = field(default_factory=list)
    score: float = 0.0
    fallback_level: int = 0
    hard_cut_fx: bool = False
    alpha: float = ALPHA_DERIVE
    t_calc_sec: Optional[float] = None


def compute_t_calc_sec(track_a: object) -> float:
    """Ancrage T_calc sur A.outro_cue_sec - 30s (ou outro_cue_sec / 2)."""
    outro = getattr(track_a, "outro_cue_sec", None) or getattr(track_a, "duration", 0.0) or 0.0
    outro = float(outro)
    if outro <= 0.0:
        return 0.0
    return max(0.0, outro - 30.0) if outro > 60.0 else outro / 2.0


def _parse_tags(track: object) -> Set[str]:
    raw = getattr(track, "tags", None)
    if not raw:
        return set()
    if isinstance(raw, (list, tuple, set)):
        return {str(t).strip().lower() for t in raw if t}
    return {t.strip().lower() for t in str(raw).split(",") if t.strip()}


def _is_eligible(
    candidate: object,
    now: datetime,
    recent_artists: Dict[str, int],
    fallback_level: int,
    exclude_ids: Set[int],
    recent_artists_short: Optional[Dict[str, int]] = None,
) -> bool:
    cid = int(getattr(candidate, "id"))
    if cid in exclude_ids:
        return False

    if fallback_level < 2:
        last_played = getattr(candidate, "last_played_date", None)
        cooldown = COOLDOWN_TITRE if fallback_level == 0 else COOLDOWN_TITRE / 2
        if last_played is not None and (now - last_played) < cooldown:
            return False

    if fallback_level < 1:
        artiste = str(getattr(candidate, "artiste", "") or "").strip().lower()
        if artiste and artiste != "inconnu" and recent_artists.get(artiste, 0) >= MAX_ARTISTE_HIST[0]:
            return False
    elif fallback_level == 1:
        artiste = str(getattr(candidate, "artiste", "") or "").strip().lower()
        artist_history = recent_artists_short if recent_artists_short is not None else recent_artists
        if artiste and artiste != "inconnu" and artist_history.get(artiste, 0) >= MAX_ARTISTE_HIST[0]:
            return False

    return True


def _tag_keys(tags: Optional[Union[Set[str], Mapping[str, float]]]) -> Set[str]:
    if not tags:
        return set()
    if isinstance(tags, Mapping):
        return {str(k).strip().lower() for k, v in tags.items() if str(k).strip() and float(v) > 0}
    return {str(t).strip().lower() for t in tags if str(t).strip()}


def _branch_score_multiplier(
    branch: Sequence[object],
    exempt_tags: Optional[Union[Set[str], Mapping[str, float]]] = None,
) -> float:
    multiplier = 1.0
    styles = {str(getattr(t, "style", "") or "").strip().lower() for t in branch if getattr(t, "style", None)}
    nats = {str(getattr(t, "nationalite", "") or "").strip().lower() for t in branch if getattr(t, "nationalite", None)}
    if len(styles) >= 3 or len(nats) >= 2:
        multiplier += BONUS_ECART_CULT

    # Bonus nouveauté : au moins un titre faiblement joué dans la branche
    if any((getattr(t, "play_count", 0) or 0) <= 2 for t in branch):
        multiplier += BONUS_NOUVEAUTE

    active_tags = _tag_keys(exempt_tags)
    tag_track_counts: Dict[str, int] = {}
    for track in branch:
        for tag in _parse_tags(track) - active_tags:
            tag_track_counts[tag] = tag_track_counts.get(tag, 0) + 1
    if any(count >= 2 for count in tag_track_counts.values()):
        multiplier += MALUS_FATIGUE_TAG

    return multiplier


def _intent_score(
    candidate: object,
    target_energy: Optional[float] = None,
    target_tags: Optional[Union[Set[str], Mapping[str, float]]] = None,
) -> float:
    """Proximité entre un candidat et l'intention (tags votés / créneau)."""
    parts: List[float] = []
    if target_tags:
        cand_tags = _parse_tags(candidate)
        if isinstance(target_tags, Mapping):
            weights = {
                str(k).strip().lower(): max(0.0, float(v))
                for k, v in target_tags.items()
                if str(k).strip() and float(v) > 0
            }
            total_w = sum(weights.values())
            if total_w > 0:
                matched_w = sum(w for t, w in weights.items() if t in cand_tags)
                parts.append(min(1.0, matched_w / total_w))
        else:
            if cand_tags:
                overlap = len(cand_tags & target_tags) / max(1, len(target_tags))
                parts.append(min(1.0, overlap))
            else:
                parts.append(0.0)
    return sum(parts) / len(parts) if parts else 0.5


def _blended_intent_score(
    candidate: object,
    alpha: float,
    target_energy: Optional[float],
    target_tags: Optional[Union[Set[str], Mapping[str, float]]],
    slot_tags: Optional[Set[str]],
) -> float:
    audience_score = _intent_score(candidate, target_energy, target_tags)
    slot_weight = max(0.0, min(1.0, alpha))
    if not slot_tags or slot_weight == 0.0:
        return audience_score

    slot_score = _intent_score(candidate, target_tags=slot_tags)
    return ((1.0 - slot_weight) * audience_score) + (slot_weight * slot_score)


def _softmax_pick(scored_branches: List[Tuple[float, List[object]]], top_n: int = SOFTMAX_TOP_N) -> Tuple[float, List[object]]:
    pool = scored_branches[: max(1, min(top_n, len(scored_branches)))]
    if len(pool) == 1:
        return pool[0]
    max_s = max(s for s, _ in pool)
    weights = [math.exp((s - max_s) * 4.0) for s, _ in pool]
    return random.choices(pool, weights=weights, k=1)[0]


def algo_prochain_son(
    current_track: Optional[object],
    candidates: Sequence[object],
    now: Optional[datetime] = None,
    recent_artists: Optional[Dict[str, int]] = None,
    alpha: float = ALPHA_DERIVE,
    target_energy: Optional[float] = None,
    target_tags: Optional[Union[Set[str], Mapping[str, float]]] = None,
    slot_tags: Optional[Set[str]] = None,
    matrix: Optional[MatchMatrix] = None,
    recent_artists_short: Optional[Dict[str, int]] = None,
) -> ArcResult:
    """
    Exécute le Beam Search Arc X=3 et retourne la trajectoire [B1, B2, B3].
    """
    if not candidates:
        return ArcResult(trajectoire=[], alpha=alpha)

    now = now or datetime.utcnow()
    recent_artists = recent_artists or {}
    if recent_artists_short is None:
        recent_artists_short = recent_artists
    mm = matrix or default_matrix
    current_id = int(getattr(current_track, "id")) if current_track is not None else None
    t_calc = compute_t_calc_sec(current_track) if current_track is not None else 0.0

    best_branches: List[Tuple[float, List[object]]] = []
    used_fallback = 0

    for fallback_level, horizon in enumerate((HORIZON_X, 2, 1)):
        used_fallback = fallback_level
        base_exclude = {current_id} if current_id is not None else set()
        eligible = [
            c for c in candidates
            if _is_eligible(
                c,
                now,
                recent_artists,
                fallback_level,
                base_exclude,
                recent_artists_short,
            )
        ]
        if not eligible:
            continue

        if fallback_level == 2:
            match_by_id = {
                int(getattr(candidate, "id")): (
                    mm.get(current_id, int(getattr(candidate, "id")))
                    if current_id is not None
                    else 0.5
                )
                for candidate in eligible
            }
            best_candidate = min(
                eligible,
                key=lambda candidate: (
                    -match_by_id[int(getattr(candidate, "id"))],
                    int(getattr(candidate, "id")),
                ),
            )
            best_branches = [
                (match_by_id[int(getattr(best_candidate, "id"))], [best_candidate])
            ]
            break

        # Initialisation du Beam jusqu'à l'horizon du niveau de repli.
        accostage = ACCOSTAGE_CRENEAU if (slot_tags and alpha >= 0.5) else ACCOSTAGE
        beam: List[Tuple[float, List[object]]] = [(0.0, [])]
        for depth in range(horizon):
            w_match, w_intent = accostage[depth]
            next_beam: List[Tuple[float, List[object]]] = []
            for acc_score, path in beam:
                prev_track = path[-1] if path else current_track
                used_ids = base_exclude | {int(getattr(t, "id")) for t in path}
                step_pool = [c for c in eligible if int(getattr(c, "id")) not in used_ids]
                if not step_pool:
                    next_beam.append((acc_score, path))
                    continue

                # Pré-filtrage TOP_K par score de match, en préservant jusqu'à 10 candidats portant les tags demandés
                if prev_track is not None:
                    prev_id = int(getattr(prev_track, "id"))
                    step_pool.sort(key=lambda c: mm.get(prev_id, int(getattr(c, "id"))), reverse=True)
                wanted_tags = _tag_keys(target_tags) | (set(slot_tags or ()) if alpha > 0.0 else set())
                if wanted_tags and len(step_pool) > TOP_K:
                    top_match = step_pool[:TOP_K]
                    top_ids = {int(getattr(c, "id")) for c in top_match}
                    rare_matches = [
                        c for c in step_pool[TOP_K:]
                        if _parse_tags(c) & wanted_tags
                    ][:10]
                    if rare_matches:
                        keep_count = TOP_K - len(rare_matches)
                        step_pool = [
                            c for c in top_match[:keep_count]
                            if int(getattr(c, "id")) not in {int(getattr(r, "id")) for r in rare_matches}
                        ] + rare_matches
                    else:
                        step_pool = top_match
                else:
                    step_pool = step_pool[:TOP_K]

                for cand in step_pool:
                    m_score = mm.get(int(getattr(prev_track, "id")), int(getattr(cand, "id"))) if prev_track is not None else 0.5
                    i_score = _blended_intent_score(
                        cand,
                        alpha,
                        target_energy,
                        target_tags,
                        slot_tags,
                    )
                    step_score = (w_match * m_score) + (w_intent * i_score)
                    if prev_track is not None and m_score < SEUIL_HARD_CUT:
                        step_score += PENALITE_HARD_CUT
                    next_beam.append((acc_score + step_score, path + [cand]))

            next_beam.sort(key=lambda item: item[0], reverse=True)
            beam = next_beam[:BEAM_WIDTH]

        # Ajout des ajustements de branche (écart culturel, nouveauté, fatigue des tags)
        exempt_tags = _tag_keys(target_tags) | _tag_keys(slot_tags)
        scored = [
            (s * _branch_score_multiplier(path, exempt_tags), path)
            for s, path in beam
            if path
        ]
        scored.sort(key=lambda item: item[0], reverse=True)
        best_branches = scored
        if len(best_branches) >= MIN_BRANCHES_OK or fallback_level == 2:
            break

    if not best_branches:
        return ArcResult(trajectoire=[], fallback_level=used_fallback, alpha=alpha, t_calc_sec=t_calc)

    chosen_score, chosen_path = _softmax_pick(best_branches, SOFTMAX_TOP_N)
    b1 = chosen_path[0]
    first_match = mm.get(current_id, int(getattr(b1, "id"))) if current_id is not None else 1.0
    hard_cut = first_match < SEUIL_HARD_CUT

    return ArcResult(
        trajectoire=chosen_path,
        score=round(chosen_score, 4),
        fallback_level=used_fallback,
        hard_cut_fx=hard_cut,
        alpha=alpha,
        t_calc_sec=t_calc,
    )
