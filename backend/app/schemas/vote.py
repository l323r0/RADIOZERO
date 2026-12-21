from typing import List, Optional
from pydantic import BaseModel, Field


class VoteInput(BaseModel):
    """Payload d'un vote d'auditeur pour ajuster l'énergie cible."""
    energie: int = Field(ge=1, le=5, description="Niveau d'énergie souhaité entre 1 et 5")
    tags: List[str] = Field(default_factory=list, max_length=3, description="Jusqu'à 3 tags souhaités")


class VoteSummary(BaseModel):
    """Synthèse des votes en cours pour la piste active."""
    track_id: Optional[int] = None
    target_energy: float
    total_votes: int
