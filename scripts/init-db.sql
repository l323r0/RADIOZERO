-- =============================================================================
-- PROJET RADIO-ZERO - INITIALISATION & SEED POSTGRESQL (LOT 2)
-- =============================================================================

-- Table de référence des 21 tags autorisés (liste plate, minuscules)
CREATE TABLE IF NOT EXISTS tags_ref (
    id SERIAL PRIMARY KEY,
    tag VARCHAR(50) NOT NULL UNIQUE,
    category VARCHAR(50) DEFAULT 'default',
    description VARCHAR(255)
);

CREATE TABLE IF NOT EXISTS tracks (
    id SERIAL PRIMARY KEY,
    -- Données manuelles / DA
    titre VARCHAR(255) NOT NULL,
    artiste VARCHAR(255) NOT NULL,
    style VARCHAR(100) NOT NULL,
    tags VARCHAR(255),
    bpm DOUBLE PRECISION NOT NULL,
    nationalite VARCHAR(100),
    scene VARCHAR(50),                 -- 'indé' | 'établi' | 'live'
    energie INTEGER NOT NULL CHECK (energie BETWEEN 1 AND 5),
    annee INTEGER,
    propose_par VARCHAR(150),

    -- Descripteurs Essentia globaux
    beats_confidence DOUBLE PRECISION,
    ticks JSONB,                       -- Timestamps exacts des temps
    key_note VARCHAR(20),              -- Ex: "A minor", "C major"
    camelot VARCHAR(5),                -- Ex: "8A", "8B" (Camelot Wheel)
    key_strength DOUBLE PRECISION,
    danceabilite DOUBLE PRECISION,     -- Score objectif 0.0-1.0 (essentia.Danceability)
    dynamic_complexity DOUBLE PRECISION,
    dissonance DOUBLE PRECISION,

    -- Descripteurs Essentia de bordure (fenêtre 4 mesures)
    rms_edge_in DOUBLE PRECISION,
    rms_edge_out DOUBLE PRECISION,
    onset_rate_in DOUBLE PRECISION,
    onset_rate_out DOUBLE PRECISION,
    centroid_in DOUBLE PRECISION,
    centroid_out DOUBLE PRECISION,
    intro_cue_sec DOUBLE PRECISION,    -- Point d'entrée utile (-30 dBFS)
    outro_cue_sec DOUBLE PRECISION,    -- Point de coupe pré-fade (-24 dBFS)
    intro_calme BOOLEAN DEFAULT FALSE NOT NULL,

    -- Provenance & déduplication
    audio_hash VARCHAR(64),            -- Empreinte SHA-256 du flux audio normalisé
    source_type VARCHAR(20) DEFAULT 'local' NOT NULL,
    source_id VARCHAR(100),

    -- Métadonnées automatiques & disponibilité
    path TEXT NOT NULL UNIQUE,
    duration DOUBLE PRECISION NOT NULL,
    add_date TIMESTAMP WITHOUT TIME ZONE DEFAULT (NOW() AT TIME ZONE 'UTC') NOT NULL,
    last_played_date TIMESTAMP WITHOUT TIME ZONE,
    play_count INTEGER DEFAULT 0 NOT NULL,
    activ BOOLEAN DEFAULT TRUE NOT NULL,
    is_available BOOLEAN DEFAULT TRUE NOT NULL,
    disabled_reason VARCHAR(100),
    last_checked_at TIMESTAMP WITHOUT TIME ZONE
);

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
    tags VARCHAR(255),
    key_camelot VARCHAR(5),
    spectral_centroid DOUBLE PRECISION,
    is_spoken BOOLEAN DEFAULT FALSE NOT NULL,
    has_music BOOLEAN DEFAULT FALSE NOT NULL,
    last_played_date TIMESTAMP WITHOUT TIME ZONE,
    activ BOOLEAN DEFAULT TRUE NOT NULL,
    is_available BOOLEAN DEFAULT TRUE NOT NULL,
    disabled_reason VARCHAR(100),
    last_checked_at TIMESTAMP WITHOUT TIME ZONE
);

CREATE INDEX IF NOT EXISTS idx_jingles_is_available ON jingles(is_available);

CREATE TABLE IF NOT EXISTS fx (
    id SERIAL PRIMARY KEY,
    name VARCHAR(100) NOT NULL UNIQUE,
    path TEXT NOT NULL,
    duration DOUBLE PRECISION NOT NULL,
    event_type VARCHAR(50) NOT NULL,
    key_camelot VARCHAR(5),
    spectral_centroid DOUBLE PRECISION,
    is_spoken BOOLEAN DEFAULT FALSE NOT NULL,
    has_music BOOLEAN DEFAULT FALSE NOT NULL,
    is_available BOOLEAN DEFAULT TRUE NOT NULL,
    disabled_reason VARCHAR(100),
    last_checked_at TIMESTAMP WITHOUT TIME ZONE
);

CREATE INDEX IF NOT EXISTS idx_fx_is_available ON fx(is_available);

CREATE TABLE IF NOT EXISTS creneaux (
    id SERIAL PRIMARY KEY,
    debut TIMESTAMP WITHOUT TIME ZONE NOT NULL,
    fin TIMESTAMP WITHOUT TIME ZONE NOT NULL,
    pseudo VARCHAR(150) NOT NULL,
    raison TEXT NOT NULL,
    tags_focus VARCHAR(255),
    contact VARCHAR(255),
    secret_token VARCHAR(128) NOT NULL UNIQUE,
    checkin_ok BOOLEAN DEFAULT FALSE NOT NULL,
    checkin_at TIMESTAMP WITHOUT TIME ZONE,
    memo_vocal_path TEXT,
    created_at TIMESTAMP WITHOUT TIME ZONE DEFAULT (NOW() AT TIME ZONE 'UTC') NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_creneaux_debut_fin ON creneaux(debut, fin);

CREATE TABLE IF NOT EXISTS play_history (
    id SERIAL PRIMARY KEY,
    track_id INTEGER REFERENCES tracks(id) ON DELETE SET NULL,
    played_at TIMESTAMP WITHOUT TIME ZONE DEFAULT (NOW() AT TIME ZONE 'UTC') NOT NULL,
    target_energy DOUBLE PRECISION,
    total_votes INTEGER DEFAULT 0
);

CREATE INDEX IF NOT EXISTS idx_play_history_played_at ON play_history(played_at);

CREATE TABLE IF NOT EXISTS track_suggestions (
    id SERIAL PRIMARY KEY,
    youtube_url TEXT NOT NULL,
    youtube_video_id VARCHAR(32),
    tags VARCHAR(255),
    status VARCHAR(20) DEFAULT 'pending' NOT NULL,
    created_at TIMESTAMP WITHOUT TIME ZONE DEFAULT (NOW() AT TIME ZONE 'UTC') NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_track_suggestions_status_created ON track_suggestions(status, created_at DESC);

-- =============================================================================
-- DICTIONNAIRE INITIAL DES TAGS AUTORISÉS (tags_ref) — 21 tags
-- Source : manifeste RADIO — section "Tags" (liste plate, minuscules)
-- =============================================================================

TRUNCATE TABLE tags_ref RESTART IDENTITY;
INSERT INTO tags_ref (tag, category) VALUES
('afro',          'default'),
('jazz',          'default'),
('fusion',        'default'),
('rock',          'default'),
('freestyle',     'default'),
('rap',           'default'),
('g-funk',        'default'),
('hyperpop',      'default'),
('reggae',        'default'),
('funk',          'default'),
('disco',         'default'),
('pop',           'default'),
('dnb',           'default'),
('breakbeat',     'default'),
('house',         'default'),
('techno',        'default'),
('sample',        'default'),
('typebeat',      'default'),
('acoustic',      'default'),
('drumless',      'default'),
('fouronthefloor','default'),
('dub',           'default')
ON CONFLICT (tag) DO NOTHING;

-- =============================================================================
-- CATALOGUE DE DÉMONSTRATION & SEED D'AMORÇAGE
-- =============================================================================

INSERT INTO tracks (titre, artiste, style, tags, bpm, nationalite, energie, annee, propose_par, path, duration, activ) VALUES
('Alpha Pulse',   'CyberLab',    'Techno',   'techno,fouronthefloor',  124.0, 'France',  4, 2026, 'Maitre',    '/media/music/track_01_electro_124bpm.mp3',  15.0, true),
('Neon Driver',   'CyberLab',    'House',    'house,fouronthefloor',   128.0, 'France',  4, 2026, 'Maitre',    '/media/music/track_02_electro_128bpm.mp3',  15.0, true),
('Retro Sunset',  'Kavinsky Fan','Funk',     'funk,disco',             120.0, 'USA',     3, 2025, 'Maitre',    '/media/music/track_03_synthwave_120bpm.mp3', 15.0, true),
('Deep Space',    'Cosmo',       'Jazz',     'jazz,acoustic',           90.0, 'France',  1, 2024, 'Auditeur',  '/media/music/track_04_ambient_90bpm.mp3',   20.0, true),
('Midnight Drive','Outrun',      'Breakbeat','breakbeat,sample',       122.0, 'France',  3, 2026, 'Maitre',    '/media/music/track_05_synthwave_122bpm.mp3', 15.0, true)
ON CONFLICT (path) DO NOTHING;

INSERT INTO jingles (titre, path, duration, trigger_type, target_value, activ) VALUES
('Emergency Jingle', '/media/jingles/emergency.mp3', 5.0, 'emergency', 'emergency', true)
ON CONFLICT (path) DO NOTHING;
