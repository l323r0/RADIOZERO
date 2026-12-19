from typing import Optional
from pydantic import BaseModel, Field


class VoteInput(BaseModel):
    """Payload d'un vote d'auditeur pour ajuster l'énergie cible."""
    energie: int = Field(ge=1, le=5, description="Niveau d'énergie souhaité entre 1 et 5")


class VoteSummary(BaseModel):
    """Synthèse des votes en cours pour la piste active."""
    track_id: Optional[int] = None
    target_energy: float
    total_votes: int
