from datetime import datetime
from sqlalchemy import Boolean, Column, DateTime, Float, ForeignKey, Integer, String, Text
from app.core.database import Base


class TagRef(Base):
    """Table de référence des tags autorisés pour le pipeline d'ingestion."""
    __tablename__ = "tags_ref"

    id = Column(Integer, primary_key=True, index=True)
    tag = Column(String(50), nullable=False, unique=True, index=True)
    category = Column(String(50), default="genre")
    description = Column(String(255), nullable=True)


class Track(Base):
    """Modèle représentant un morceau musical de la bibliothèque libre de droits."""
    __tablename__ = "tracks"

    id = Column(Integer, primary_key=True, index=True)
    # Données manuelles / DA
    titre = Column(String(255), nullable=False, index=True)
    artiste = Column(String(255), nullable=False, index=True)
    style = Column(String(100), nullable=False, index=True)
    tags = Column(String(255), nullable=True)
    bpm = Column(Float, nullable=False, index=True)
    nationalite = Column(String(100), nullable=True)
    energie = Column(Integer, nullable=False, default=3, index=True)  # 1 à 5
    annee = Column(Integer, nullable=True)
    propose_par = Column(String(150), nullable=True)

    # Clé harmonique (calculée à l'ingestion par essentia/librosa)
    key_note = Column(String(20), nullable=True)   # Ex: "A minor", "C major"
    camelot = Column(String(5), nullable=True)     # Ex: "8A", "8B" (Camelot Wheel)
    danceabilite = Column(Float, nullable=True)    # Score objectif 0.0-1.0 (essentia)
    audio_hash = Column(String(64), nullable=True)
    source_type = Column(String(20), default="local", nullable=False)
    source_id = Column(String(100), nullable=True)

    # Métadonnées automatiques
    path = Column(Text, nullable=False, unique=True)
    duration = Column(Float, nullable=False)
    add_date = Column(DateTime, default=datetime.utcnow, nullable=False)
    last_played_date = Column(DateTime, nullable=True, index=True)
    activ = Column(Boolean, default=True, nullable=False, index=True)
    is_available = Column(Boolean, default=True, nullable=False, index=True)
    disabled_reason = Column(String(100), nullable=True)
    last_checked_at = Column(DateTime, nullable=True)


class Jingle(Base):
    """Modèle représentant les jingles d'antenne."""
    __tablename__ = "jingles"

    id = Column(Integer, primary_key=True, index=True)
    titre = Column(String(255), nullable=False)
    path = Column(Text, nullable=False, unique=True)
    duration = Column(Float, nullable=False)
    trigger_type = Column(String(50), nullable=False, default="hourly")
    target_value = Column(String(100), nullable=True)
    last_played_date = Column(DateTime, nullable=True)
    activ = Column(Boolean, default=True, nullable=False)
    is_available = Column(Boolean, default=True, nullable=False, index=True)
    disabled_reason = Column(String(100), nullable=True)
    last_checked_at = Column(DateTime, nullable=True)


class FX(Base):
    """Modèle représentant les effets sonores (transitions Live / In / Out)."""
    __tablename__ = "fx"

    id = Column(Integer, primary_key=True, index=True)
    name = Column(String(100), nullable=False, unique=True)
    path = Column(Text, nullable=False)
    duration = Column(Float, nullable=False)
    event_type = Column(String(50), nullable=False)  # ex: 'harbor_in', 'harbor_out'
    is_available = Column(Boolean, default=True, nullable=False, index=True)
    disabled_reason = Column(String(100), nullable=True)
    last_checked_at = Column(DateTime, nullable=True)


class PlayHistory(Base):
    """Modèle représentant l'historique des diffusions."""
    __tablename__ = "play_history"

    id = Column(Integer, primary_key=True, index=True)
    track_id = Column(Integer, ForeignKey("tracks.id", ondelete="SET NULL"), nullable=True)
    played_at = Column(DateTime, default=datetime.utcnow, nullable=False, index=True)
    target_energy = Column(Float, nullable=True)
    total_votes = Column(Integer, default=0)
