from datetime import datetime
from typing import Optional
from pydantic import BaseModel, Field


class TrackBase(BaseModel):
    titre: str
    artiste: str
    style: str
    bpm: float
    nationalite: Optional[str] = None
    energie: int = Field(ge=1, le=5)
    annee: Optional[int] = None
    propose_par: Optional[str] = None
    path: str
    duration: float
    activ: bool = True


class TrackCreate(TrackBase):
    pass


class TrackOut(TrackBase):
    id: int
    add_date: datetime
    last_played_date: Optional[datetime] = None

    class Config:
        from_attributes = True

