-- =============================================================================
-- PROJET RADIO - INITIALISATION & SEED POSTGRESQL (LOT 0 & LOT 3)
-- =============================================================================

-- Table de référence des tags autorisés pour le pipeline d'ingestion
CREATE TABLE IF NOT EXISTS tags_ref (
    id SERIAL PRIMARY KEY,
    tag VARCHAR(50) NOT NULL UNIQUE,
    category VARCHAR(50) DEFAULT 'genre',
    description VARCHAR(255)
);

CREATE TABLE IF NOT EXISTS tracks (
    id SERIAL PRIMARY KEY,
    titre VARCHAR(255) NOT NULL,
    artiste VARCHAR(255) NOT NULL,
    style VARCHAR(100) NOT NULL,
    tags VARCHAR(255),
    bpm DOUBLE PRECISION NOT NULL,
    nationalite VARCHAR(100),
    energie INTEGER NOT NULL CHECK (energie BETWEEN 1 AND 5),
    annee INTEGER,
    propose_par VARCHAR(150),
    -- Clé harmonique (calculée à l'ingestion par essentia/librosa)
    key_note VARCHAR(20),     -- Ex: "A minor", "C major"
    camelot VARCHAR(5),       -- Ex: "8A", "8B" (Camelot Wheel pour le scoring)
    danceabilite DOUBLE PRECISION, -- Score objectif 0.0-1.0 (essentia.Danceability)
    audio_hash VARCHAR(64),   -- Empreinte SHA-256 du flux audio normalisé
    source_type VARCHAR(20) DEFAULT 'local' NOT NULL,
    source_id VARCHAR(100),
    path TEXT NOT NULL UNIQUE,
    duration DOUBLE PRECISION NOT NULL,
    add_date TIMESTAMP WITHOUT TIME ZONE DEFAULT (NOW() AT TIME ZONE 'UTC') NOT NULL,
    last_played_date TIMESTAMP WITHOUT TIME ZONE,
    activ BOOLEAN DEFAULT TRUE NOT NULL,
    is_available BOOLEAN DEFAULT TRUE NOT NULL,
    disabled_reason VARCHAR(100),
    last_checked_at TIMESTAMP WITHOUT TIME ZONE
);

-- Migration pour bases existantes : ajout des colonnes si absentes
ALTER TABLE tracks ADD COLUMN IF NOT EXISTS key_note VARCHAR(20);
ALTER TABLE tracks ADD COLUMN IF NOT EXISTS camelot VARCHAR(5);
ALTER TABLE tracks ADD COLUMN IF NOT EXISTS danceabilite DOUBLE PRECISION;
ALTER TABLE tracks ADD COLUMN IF NOT EXISTS audio_hash VARCHAR(64);
ALTER TABLE tracks ADD COLUMN IF NOT EXISTS source_type VARCHAR(20) DEFAULT 'local' NOT NULL;
ALTER TABLE tracks ADD COLUMN IF NOT EXISTS source_id VARCHAR(100);
ALTER TABLE tracks ADD COLUMN IF NOT EXISTS is_available BOOLEAN DEFAULT TRUE NOT NULL;
ALTER TABLE tracks ADD COLUMN IF NOT EXISTS disabled_reason VARCHAR(100);
ALTER TABLE tracks ADD COLUMN IF NOT EXISTS last_checked_at TIMESTAMP WITHOUT TIME ZONE;

CREATE UNIQUE INDEX IF NOT EXISTS idx_tracks_audio_hash ON tracks(audio_hash) WHERE audio_hash IS NOT NULL;
CREATE UNIQUE INDEX IF NOT EXISTS idx_tracks_source ON tracks(source_type, source_id) WHERE source_id IS NOT NULL;
CREATE INDEX IF NOT EXISTS idx_tracks_artiste_lower ON tracks(LOWER(artiste));

CREATE INDEX IF NOT EXISTS idx_tracks_activ ON tracks(activ);
CREATE INDEX IF NOT EXISTS idx_tracks_is_available ON tracks(is_available);
CREATE INDEX IF NOT EXISTS idx_tracks_last_played ON tracks(last_played_date);
CREATE INDEX IF NOT EXISTS idx_tracks_energie ON tracks(energie);
CREATE INDEX IF NOT EXISTS idx_tracks_bpm ON tracks(bpm);
CREATE INDEX IF NOT EXISTS idx_tracks_style ON tracks(style);
CREATE INDEX IF NOT EXISTS idx_tracks_camelot ON tracks(camelot);

CREATE TABLE IF NOT EXISTS jingles (
    id SERIAL PRIMARY KEY,
    titre VARCHAR(255) NOT NULL,
    path TEXT NOT NULL UNIQUE,
    duration DOUBLE PRECISION NOT NULL,
    trigger_type VARCHAR(50) NOT NULL DEFAULT 'hourly',
    target_value VARCHAR(100),
    last_played_date TIMESTAMP WITHOUT TIME ZONE,
    activ BOOLEAN DEFAULT TRUE NOT NULL,
    is_available BOOLEAN DEFAULT TRUE NOT NULL,
    disabled_reason VARCHAR(100),
    last_checked_at TIMESTAMP WITHOUT TIME ZONE
);

ALTER TABLE jingles ADD COLUMN IF NOT EXISTS last_played_date TIMESTAMP WITHOUT TIME ZONE;
ALTER TABLE jingles ADD COLUMN IF NOT EXISTS is_available BOOLEAN DEFAULT TRUE NOT NULL;
ALTER TABLE jingles ADD COLUMN IF NOT EXISTS disabled_reason VARCHAR(100);
ALTER TABLE jingles ADD COLUMN IF NOT EXISTS last_checked_at TIMESTAMP WITHOUT TIME ZONE;
CREATE INDEX IF NOT EXISTS idx_jingles_is_available ON jingles(is_available);

CREATE TABLE IF NOT EXISTS fx (
    id SERIAL PRIMARY KEY,
    name VARCHAR(100) NOT NULL UNIQUE,
    path TEXT NOT NULL,
    duration DOUBLE PRECISION NOT NULL,
    event_type VARCHAR(50) NOT NULL,
    is_available BOOLEAN DEFAULT TRUE NOT NULL,
    disabled_reason VARCHAR(100),
    last_checked_at TIMESTAMP WITHOUT TIME ZONE
);

ALTER TABLE fx ADD COLUMN IF NOT EXISTS is_available BOOLEAN DEFAULT TRUE NOT NULL;
ALTER TABLE fx ADD COLUMN IF NOT EXISTS disabled_reason VARCHAR(100);
ALTER TABLE fx ADD COLUMN IF NOT EXISTS last_checked_at TIMESTAMP WITHOUT TIME ZONE;
CREATE INDEX IF NOT EXISTS idx_fx_is_available ON fx(is_available);

CREATE TABLE IF NOT EXISTS play_history (
    id SERIAL PRIMARY KEY,
    track_id INTEGER REFERENCES tracks(id) ON DELETE SET NULL,
    played_at TIMESTAMP WITHOUT TIME ZONE DEFAULT (NOW() AT TIME ZONE 'UTC') NOT NULL,
    target_energy DOUBLE PRECISION,
    total_votes INTEGER DEFAULT 0
);

CREATE INDEX IF NOT EXISTS idx_play_history_played_at ON play_history(played_at);

-- =============================================================================
-- DICTIONNAIRE INITIAL DES TAGS AUTORISÉS (tags_ref)
-- Source : manifeste RADIO — section "Tags"
-- Catégories : 'genre' (couleur musicale), 'qualifier' (attribut technique/structurel)
-- =============================================================================

TRUNCATE TABLE tags_ref RESTART IDENTITY;
INSERT INTO tags_ref (tag, category) VALUES
-- Genres
('afro',          'genre'),
('jazz',          'genre'),
('fusion',        'genre'),
('hardrock',      'genre'),
('metal',         'genre'),
('rap',           'genre'),
('freestyle',     'genre'),
('g-funk',        'genre'),
('funk',          'genre'),
('disco',         'genre'),
('hyperpop',      'genre'),
('pop',           'genre'),
('reggae',        'genre'),
('lofi',          'genre'),
('house',         'genre'),
('techno',        'genre'),
('dnb',           'genre'),
('breakbeat',     'genre'),
-- Qualifiers (attributs structurels / techniques)
('sample',        'qualifier'),
('acoustic',      'qualifier'),
('instrumental',  'qualifier'),
('fouronthefloor','qualifier')
ON CONFLICT (tag) DO NOTHING;

-- =============================================================================
-- CATALOGUE DE DÉMONSTRATION & SEED D'AMORÇAGE
-- Tags alignés sur le dictionnaire tags_ref du manifeste
-- =============================================================================

INSERT INTO tracks (titre, artiste, style, tags, bpm, nationalite, energie, annee, propose_par, path, duration, activ) VALUES
('Alpha Pulse',   'CyberLab',    'Techno',   'techno,fouronthefloor,bass',  124.0, 'France',  4, 2026, 'Maitre',    '/media/music/track_01_electro_124bpm.mp3',  15.0, true),
('Neon Driver',   'CyberLab',    'House',    'house,fouronthefloor',         128.0, 'France',  4, 2026, 'Maitre',    '/media/music/track_02_electro_128bpm.mp3',  15.0, true),
('Retro Sunset',  'Kavinsky Fan','Funk',     'funk,disco',                   120.0, 'USA',     3, 2025, 'Maitre',    '/media/music/track_03_synthwave_120bpm.mp3', 15.0, true),
('Deep Space',    'Cosmo',       'Lofi',     'lofi,acoustic',                 90.0, 'France',  1, 2024, 'Auditeur',  '/media/music/track_04_ambient_90bpm.mp3',   20.0, true),
('Midnight Drive','Outrun',      'Breakbeat','breakbeat,bass',               122.0, 'France',  3, 2026, 'Maitre',    '/media/music/track_05_synthwave_122bpm.mp3', 15.0, true)
ON CONFLICT (path) DO NOTHING;

INSERT INTO jingles (titre, path, duration, trigger_type, target_value, activ) VALUES
('Emergency Jingle', '/media/jingles/emergency.mp3', 5.0, 'emergency', 'emergency', true)
ON CONFLICT (path) DO NOTHING;

INSERT INTO fx (name, path, duration, event_type) VALUES
('in_live', '/media/fx/in_live.mp3', 2.0, 'harbor_in'),
('out_live', '/media/fx/out_live.mp3', 2.0, 'harbor_out')
ON CONFLICT (name) DO NOTHING;
