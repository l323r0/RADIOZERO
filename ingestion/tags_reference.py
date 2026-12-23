"""
Référentiel canonique des 21 tags autorisés pour le projet RADIO-ZERO.
Source : Manifeste RADIO (liste unique plate, sans sous-catégorie).
Tous les tags sont stockés et comparés en minuscules.
"""
from typing import List, Set

CANONICAL_TAGS: List[str] = [
    "afro",
    "jazz",
    "fusion",
    "rock",
    "freestyle",
    "rap",
    "g-funk",
    "hyperpop",
    "reggae",
    "funk",
    "disco",
    "pop",
    "dnb",
    "breakbeat",
    "house",
    "techno",
    "sample",
    "typebeat",
    "acoustic",
    "drumless",
    "fouronthefloor",
    "dub",
]

ALL_ALLOWED_TAGS: Set[str] = {tag.strip().lower() for tag in CANONICAL_TAGS}
