"""
Référentiel canonique des tags autorisés pour le projet RADIO.
Source : Manifeste RADIO (genres et qualifiers).
Tous les tags sont stockés et comparés en minuscules.
"""
from typing import Dict, List, Set

CANONICAL_TAGS: Dict[str, List[str]] = {
    "genres": [
        "afro",
        "jazz",
        "fusion",
        "hardrock",
        "metal",
        "rap",
        "freestyle",
        "g-funk",
        "funk",
        "disco",
        "hyperpop",
        "pop",
        "reggae",
        "lofi",
        "house",
        "techno",
        "dnb",
        "breakbeat",
    ],
    "qualifiers": [
        "sample",
        "acoustic",
        "instrumental",
        "fouronthefloor",
    ],
}

ALL_ALLOWED_TAGS: Set[str] = {
    tag.strip().lower()
    for category_tags in CANONICAL_TAGS.values()
    for tag in category_tags
}
