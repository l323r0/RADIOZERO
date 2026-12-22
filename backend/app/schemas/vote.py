from typing import List, Optional
from pydantic import BaseModel, Field


class VoteInput(BaseModel):
    """Payload d'un vote d'auditeur pour ajuster l'énergie cible."""
    energie: int = Field(ge=2, le=4, description="Ajustement d'énergie limité à -1 (2), neutre (3) ou +1 (4)")
    tags: List[str] = Field(default_factory=list, description="Tags souhaités")


class VoteSummary(BaseModel):
    """Synthèse des votes en cours pour la piste active."""
    track_id: Optional[int] = None
    target_energy: float
    total_votes: int
