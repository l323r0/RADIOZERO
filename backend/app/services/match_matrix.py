"""
Matrice de compatibilité pré-calculée M[N, N] en RAM (float32) — Lot 3.
Source : docs/ALGORITHMES.md (§0 & §1).

Zéro calcul audio au tirage : M[i, j] = Match(Track_i, Track_j) ∈ [0.0, 1.0].
"""
from typing import Dict, List, Optional, Sequence
import math

try:
    import numpy as np
    HAS_NUMPY = True
except ImportError:
    np = None
    HAS_NUMPY = False

W_GLOBAL = 0.65
W_BORDURE = 0.35
KEY_STRENGTH_MIN = 0.65
_MATCH_FIELDS = (
    "bpm",
    "camelot",
    "key_strength",
    "style",
    "danceabilite",
    "rms_edge_out",
    "rms_edge_in",
    "centroid_out",
    "centroid_in",
    "onset_rate_out",
    "onset_rate_in",
)


def _track_match_signature(track: object) -> tuple:
    signature = []
    for field in _MATCH_FIELDS:
        value = getattr(track, field, None)
        if isinstance(value, float) and math.isnan(value):
            value = ("nan",)
        signature.append(value)
    return tuple(signature)


def _mean(values: Sequence[float]) -> float:
    return sum(values) / len(values) if values else 0.5


def _clamp01(value: float) -> float:
    return max(0.0, min(1.0, value))


def compat_bpm(bpm_a: Optional[float], bpm_b: Optional[float]) -> float:
    """Compatibilité BPM reconnaissant 1x, 2x et 0.5x."""
    if not bpm_a or not bpm_b or bpm_a <= 0 or bpm_b <= 0:
        return 0.5
    ratios = (1.0, 2.0, 0.5)
    best_diff = min(abs((bpm_a * r) - bpm_b) / bpm_b for r in ratios)
    return _clamp01(1.0 - (best_diff / 0.25))


def _parse_camelot(code: Optional[str]) -> Optional[tuple[int, str]]:
    if not code or len(code) < 2:
        return None
    suffix = code[-1].upper()
    num_part = code[:-1]
    if suffix not in ("A", "B") or not num_part.isdigit():
        return None
    num = int(num_part)
    if not (1 <= num <= 12):
        return None
    return num, suffix


def compat_camelot(track_a, track_b) -> float:
    """Compatibilité harmonique Camelot Wheel."""
    str_a = getattr(track_a, "key_strength", None) or 0.0
    str_b = getattr(track_b, "key_strength", None) or 0.0
    if str_a <= KEY_STRENGTH_MIN or str_b <= KEY_STRENGTH_MIN:
        return 0.5

    ca = _parse_camelot(getattr(track_a, "camelot", None))
    cb = _parse_camelot(getattr(track_b, "camelot", None))
    if ca is None or cb is None:
        return 0.5

    num_a, mode_a = ca
    num_b, mode_b = cb
    dist = min(abs(num_a - num_b), 12 - abs(num_a - num_b))
    if dist == 0 and mode_a == mode_b:
        return 1.0
    if dist == 0 and mode_a != mode_b:
        return 0.9
    if dist == 1 and mode_a == mode_b:
        return 0.85
    if dist == 2 and mode_a == mode_b:
        return 0.6
    return 0.25


def _prox_num(val_a: Optional[float], val_b: Optional[float], scale: float) -> float:
    if val_a is None or val_b is None or scale <= 0:
        return 0.5
    return _clamp01(1.0 - (abs(float(val_a) - float(val_b)) / scale))


def _prox_style(style_a: Optional[str], style_b: Optional[str]) -> float:
    if not style_a or not style_b:
        return 0.5
    return 1.0 if style_a.strip().lower() == style_b.strip().lower() else 0.35


def compute_match(track_a, track_b) -> float:
    """Calcule M[A, B] = 0.65 * s_global + 0.35 * s_bordure ∈ [0.0, 1.0]."""
    s_bpm = compat_bpm(getattr(track_a, "bpm", None), getattr(track_b, "bpm", None))
    s_camelot = compat_camelot(track_a, track_b)
    s_style = _prox_style(getattr(track_a, "style", None), getattr(track_b, "style", None))
    s_dance = _prox_num(getattr(track_a, "danceabilite", None), getattr(track_b, "danceabilite", None), 1.0)
    s_global = _mean((s_bpm, s_camelot, s_style, s_dance))

    s_rms = _prox_num(getattr(track_a, "rms_edge_out", None), getattr(track_b, "rms_edge_in", None), 0.5)
    s_cent = _prox_num(getattr(track_a, "centroid_out", None), getattr(track_b, "centroid_in", None), 4000.0)
    s_onset = _prox_num(getattr(track_a, "onset_rate_out", None), getattr(track_b, "onset_rate_in", None), 10.0)
    s_bordure = _mean((s_rms, s_cent, s_onset))

    score = W_GLOBAL * s_global + W_BORDURE * s_bordure
    if math.isnan(score):
        return 0.5
    return _clamp01(score)


def _build_tag_cooccurrence(tracks: Sequence[object]) -> Dict[str, Dict[str, int]]:
    cooccurrence: Dict[str, Dict[str, int]] = {}
    for track in tracks:
        raw = getattr(track, "tags", None)
        if not raw:
            continue
        track_tags = sorted({
            t.strip().lower()
            for t in str(raw).split(",")
            if t.strip()
        })
        for tag_a in track_tags:
            row = cooccurrence.setdefault(tag_a, {})
            for tag_b in track_tags:
                if tag_a != tag_b:
                    row[tag_b] = row.get(tag_b, 0) + 1
    return cooccurrence


class MatchMatrix:
    """Stocke la matrice M[N, N] en RAM (float32) avec lookup O(1) (< 1 ms)."""

    def __init__(self) -> None:
        self._id_to_idx: Dict[int, int] = {}
        self._tracks: List[object] = []
        self._signatures: Dict[int, tuple] = {}
        self._tag_cooccurrence: Dict[str, Dict[str, int]] = {}
        self._matrix = np.zeros((0, 0), dtype=np.float32) if HAS_NUMPY else []

    @property
    def size(self) -> int:
        return len(self._tracks)

    def build(self, tracks: Sequence[object]) -> None:
        """Construit intégralement M[N, N] à partir d'une liste de pistes."""
        new_tracks = list(tracks)
        new_id_to_idx = {
            int(getattr(track, "id")): idx for idx, track in enumerate(new_tracks)
        }
        new_signatures = {
            int(getattr(track, "id")): _track_match_signature(track)
            for track in new_tracks
        }
        n = len(new_tracks)

        if HAS_NUMPY:
            new_matrix = np.zeros((n, n), dtype=np.float32)
            for i in range(n):
                ti = new_tracks[i]
                for j in range(n):
                    new_matrix[i, j] = (
                        0.0 if i == j else compute_match(ti, new_tracks[j])
                    )
        else:
            new_matrix = [
                [
                    0.0 if i == j else compute_match(new_tracks[i], new_tracks[j])
                    for j in range(n)
                ]
                for i in range(n)
            ]

        self._tracks = new_tracks
        self._id_to_idx = new_id_to_idx
        self._signatures = new_signatures
        self._tag_cooccurrence = _build_tag_cooccurrence(new_tracks)
        self._matrix = new_matrix

    def get_related_tags(self, raw_tags: Optional[str], limit: int = 8) -> List[str]:
        """Retourne les tags les plus associés aux tags donnés dans le catalogue actif."""
        if not raw_tags or limit <= 0:
            return []
        seed_tags = [
            t.strip().lower()
            for t in str(raw_tags).split(",")
            if t.strip()
        ]
        if not seed_tags:
            return []
        seed_set = set(seed_tags)
        scores: Dict[str, int] = {}
        for seed in seed_tags:
            for neighbor, count in self._tag_cooccurrence.get(seed, {}).items():
                if neighbor not in seed_set:
                    scores[neighbor] = scores.get(neighbor, 0) + count
        return sorted(scores, key=lambda tag: (-scores[tag], tag))[:limit]

    def matches_catalog(self, tracks: Sequence[object]) -> bool:
        """Indique si les pistes et attributs de compatibilité correspondent à la matrice."""
        signatures = {
            int(getattr(track, "id")): _track_match_signature(track)
            for track in tracks
        }
        return signatures == self._signatures

    def add_or_update(self, track: object) -> None:
        """Mise à jour incrémentale de M lors d'un INSERT ou UPDATE de piste."""
        track_id = int(getattr(track, "id"))
        if track_id in self._id_to_idx:
            idx = self._id_to_idx[track_id]
            self._tracks[idx] = track
            n = len(self._tracks)
            for j in range(n):
                if j == idx:
                    self._matrix[idx][j] = 0.0
                else:
                    self._matrix[idx][j] = compute_match(track, self._tracks[j])
                    self._matrix[j][idx] = compute_match(self._tracks[j], track)
            self._signatures[track_id] = _track_match_signature(track)
            return

        old_n = len(self._tracks)
        new_n = old_n + 1
        self._tracks.append(track)
        self._id_to_idx[track_id] = old_n

        if HAS_NUMPY:
            new_mat = np.zeros((new_n, new_n), dtype=np.float32)
            if old_n > 0:
                new_mat[:old_n, :old_n] = self._matrix
            for i in range(old_n):
                new_mat[old_n, i] = compute_match(track, self._tracks[i])
                new_mat[i, old_n] = compute_match(self._tracks[i], track)
            self._matrix = new_mat
        else:
            for i in range(old_n):
                self._matrix[i].append(compute_match(self._tracks[i], track))
            new_row = [compute_match(track, self._tracks[i]) for i in range(old_n)] + [0.0]
            self._matrix.append(new_row)
        self._signatures[track_id] = _track_match_signature(track)

    def get(self, track_a_id: int, track_b_id: int) -> float:
        """Retourne M[i, j] en O(1)."""
        i = self._id_to_idx.get(int(track_a_id))
        j = self._id_to_idx.get(int(track_b_id))
        if i is None or j is None:
            return 0.5
        return float(self._matrix[i][j])


match_matrix = MatchMatrix()
