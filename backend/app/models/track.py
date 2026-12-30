from datetime import datetime
from sqlalchemy import Boolean, Column, DateTime, Float, ForeignKey, Integer, JSON, String, Text
from app.core.database import Base


class TagRef(Base):
    """Table de référence des 21 tags autorisés pour le pipeline d'ingestion."""
    __tablename__ = "tags_ref"

    id = Column(Integer, primary_key=True, index=True)
    tag = Column(String(50), nullable=False, unique=True, index=True)
    category = Column(String(50), default="default")
    description = Column(String(255), nullable=True)


class Track(Base):
    """Modèle représentant un morceau musical de la bibliothèque."""
    __tablename__ = "tracks"

    id = Column(Integer, primary_key=True, index=True)
    # Données manuelles / DA
    titre = Column(String(255), nullable=False, index=True)
    artiste = Column(String(255), nullable=False, index=True)
    style = Column(String(100), nullable=False, index=True)
    tags = Column(String(255), nullable=True)
    bpm = Column(Float, nullable=False, index=True)
    nationalite = Column(String(100), nullable=True)
    scene = Column(String(50), nullable=True)  # 'indé' | 'établi' | 'live'
    energie = Column(Integer, nullable=False, default=3, index=True)  # 1 à 5
    annee = Column(Integer, nullable=True)
    propose_par = Column(String(150), nullable=True)

    # Descripteurs Essentia globaux
    beats_confidence = Column(Float, nullable=True)
    ticks = Column(JSON, nullable=True)
    key_note = Column(String(20), nullable=True)   # Ex: "A minor", "C major"
    camelot = Column(String(5), nullable=True, index=True)  # Ex: "8A", "8B"
    key_strength = Column(Float, nullable=True)
    danceabilite = Column(Float, nullable=True)    # Score objectif 0.0-1.0 (essentia)
    dynamic_complexity = Column(Float, nullable=True)
    dissonance = Column(Float, nullable=True)

    # Descripteurs Essentia de bordure (fenêtre 4 mesures)
    rms_edge_in = Column(Float, nullable=True)
    rms_edge_out = Column(Float, nullable=True)
    onset_rate_in = Column(Float, nullable=True)
    onset_rate_out = Column(Float, nullable=True)
    centroid_in = Column(Float, nullable=True)
    centroid_out = Column(Float, nullable=True)
    intro_cue_sec = Column(Float, nullable=True)
    outro_cue_sec = Column(Float, nullable=True)
    intro_calme = Column(Boolean, default=False, nullable=False)

    # Provenance & déduplication
    audio_hash = Column(String(64), nullable=True)
    source_type = Column(String(20), default="local", nullable=False)
    source_id = Column(String(100), nullable=True)

    # Métadonnées automatiques & disponibilité
    path = Column(Text, nullable=False, unique=True)
    duration = Column(Float, nullable=False)
    add_date = Column(DateTime, default=datetime.utcnow, nullable=False)
    last_played_date = Column(DateTime, nullable=True, index=True)
    play_count = Column(Integer, default=0, nullable=False)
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
    tags = Column(String(255), nullable=True)
    key_camelot = Column(String(5), nullable=True)
    spectral_centroid = Column(Float, nullable=True)
    is_spoken = Column(Boolean, default=False, nullable=False)
    has_music = Column(Boolean, default=False, nullable=False)
    last_played_date = Column(DateTime, nullable=True)
    activ = Column(Boolean, default=True, nullable=False)
    is_available = Column(Boolean, default=True, nullable=False, index=True)
    disabled_reason = Column(String(100), nullable=True)
    last_checked_at = Column(DateTime, nullable=True)


class FX(Base):
    """Modèle représentant les effets sonores (transitions Live / In / Out / FX)."""
    __tablename__ = "fx"

    id = Column(Integer, primary_key=True, index=True)
    name = Column(String(100), nullable=False, unique=True)
    path = Column(Text, nullable=False)
    duration = Column(Float, nullable=False)
    event_type = Column(String(50), nullable=False)
    key_camelot = Column(String(5), nullable=True)
    spectral_centroid = Column(Float, nullable=True)
    is_spoken = Column(Boolean, default=False, nullable=False)
    has_music = Column(Boolean, default=False, nullable=False)
    is_available = Column(Boolean, default=True, nullable=False, index=True)
    disabled_reason = Column(String(100), nullable=True)
    last_checked_at = Column(DateTime, nullable=True)


class Creneau(Base):
    """Modèle représentant un créneau dédié réservé par Capability URL."""
    __tablename__ = "creneaux"

    id = Column(Integer, primary_key=True, index=True)
    debut = Column(DateTime, nullable=False, index=True)
    fin = Column(DateTime, nullable=False, index=True)
    pseudo = Column(String(150), nullable=False)
    raison = Column(Text, nullable=False)
    tags_focus = Column(String(255), nullable=True)
    contact = Column(String(255), nullable=True)
    secret_token = Column(String(128), nullable=False, unique=True)
    checkin_ok = Column(Boolean, default=False, nullable=False)
    checkin_at = Column(DateTime, nullable=True)
    memo_vocal_path = Column(Text, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)


class PlayHistory(Base):
    """Modèle représentant l'historique des diffusions."""
    __tablename__ = "play_history"

    id = Column(Integer, primary_key=True, index=True)
    track_id = Column(Integer, ForeignKey("tracks.id", ondelete="SET NULL"), nullable=True)
    played_at = Column(DateTime, default=datetime.utcnow, nullable=False, index=True)
    target_energy = Column(Float, nullable=True)
    total_votes = Column(Integer, default=0)


class TrackSuggestion(Base):
    """Propositions de morceaux soumises par le public (validation manuelle dans /admin)."""
    __tablename__ = "track_suggestions"

    id = Column(Integer, primary_key=True, index=True)
    youtube_url = Column(Text, nullable=False)
    youtube_video_id = Column(String(32), nullable=True)
    tags = Column(String(255), nullable=True)
    status = Column(String(20), default="pending", nullable=False, index=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False, index=True)
