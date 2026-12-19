# 📻 RADIO-ZERO

Webradio automatisée basée sur **Liquidsoap**, **Icecast 2**, **FastAPI**, **PostgreSQL 16**, **Redis 7**, **FFmpeg** et **Vue 3**, avec pipeline d'ingestion audio local/YouTube et déduplication en base.

## Architecture & Services

| Service           | Conteneur             | Port Hôte | Rôle                                                              |
| :---------------- | :-------------------- | :-------- | :---------------------------------------------------------------- |
| **Icecast 2**     | `radio-icecast`       | `8000`    | Point de diffusion audio web (`/live.opus`)                       |
| **FastAPI**       | `radio-backend`       | `8080`    | Scoring T-30, WebSocket `/ws`, votes, audit catalogue             |
| **Liquidsoap**    | `radio-liquidsoap`    | `8005`    | Moteur audio (`request.dynamic`), entrée Harbor Live DJ (`/live`) |
| **Frontend**      | `radio-frontend`      | `3000`    | Interface web Vue 3 + Nginx                                       |
| **PostgreSQL 16** | `radio-postgres`      | _Interne_ | Catalogue (`tracks`, `jingles`, `fx`), `tags_ref`, `play_history` |
| **Redis 7**       | `radio-redis`         | _Interne_ | Piste active (`current_track_id`) et tampon de votes auditeurs    |
| **FFmpeg**        | `radio-ffmpeg-stream` | _Interne_ | Transcodage vidéo et push RTMP vers YouTube Live                  |

## Structure du Dépôt

- [`backend/app/`](file:///d:/radio/RADIO/backend/app/main.py) : API FastAPI (`api/v1/`), modèles ORM (`models/track.py`), services (`scoring.py`, `catalog_sync.py`).
- [`ingestion/`](file:///d:/radio/RADIO/ingestion/ingest.py) : pipeline CLI (`ingest.py`), traitement FFmpeg/BPM/Camelot (`audio_processing.py`), préécoute (`audition.py`), YouTube (`youtube_downloader.py`), référentiel (`tags_reference.py`).
- [`docker/`](file:///d:/radio/RADIO/docker-compose.yml) : Dockerfiles et configs (`icecast/icecast.xml`, `liquidsoap/radio.liq`, `ffmpeg/entrypoint.sh`).
- [`frontend/`](file:///d:/radio/RADIO/frontend/src/App.vue) : application web Vue 3 servie par Nginx.
- [`media/`](file:///d:/radio/RADIO/media) : stockage local (`incoming/`, `music/`, `jingles/`, `fx/`, `duplicates/`, `quarantine/`, `visuals/`).
- [`scripts/`](file:///d:/radio/RADIO/scripts/init-db.sql) : schéma SQL (`init-db.sql`), seed (`seed_database.py`, `generate_seed_media.py`), audit CLI (`sync_catalog.py`).
- [`tests/`](file:///d:/radio/RADIO/tests/smoke_test.py) : suite de non-régression globale (`smoke_test.py`) + tests unitaires (`backend/tests/`, `ingestion/tests/`).

## Base de Données & API

- **`tracks`** : métadonnées (`titre`, `artiste`, `style`, `tags`, `bpm`, `energie`, `annee`, `key_note`, `camelot`), empreinte `audio_hash`, provenance `(source_type, source_id)`, disponibilité (`activ`, `is_available`, `disabled_reason`, `last_checked_at`), `last_played_date`.
- **`jingles`** : `trigger_type` (`style`, `nationalite`, `energie`, `hourly`, `emergency`, `transition`), `target_value`, `last_played_date`, `is_available`.
- **`fx`** : transitions (`harbor_in`, `harbor_out`, `transition_up`, `transition_down`, `energie_up`, `energie_down`, `custom`), `is_available`.
- **`play_history`** & **`tags_ref`** : historique des diffusions (`target_energy`, `total_votes`) et dictionnaire des 23 tags autorisés.
- **Endpoints REST/WS** : `GET /health`, `GET /api/v1/liquidsoap/next` (protégé par `X-Api-Token`), `GET /api/v1/now-playing`, `POST /api/v1/votes`, `POST /api/v1/catalog/sync`, `WS /ws`.

## Diffusion, Scoring & Ingestion

- **Scoring T-30s** : filtre `activ = true AND is_available = true`, exclut la piste en cours et calcule :
  `Score = BPM (±10 → +5) + Style (identique → +3) + Rareté (<2h → -20) + Anti-répétition artiste (3 derniers titres → -10)`
- **Garde-fou Just-In-Time** : vérifie l'existence physique avant envoi ; si absent, marque `is_available = false` (`disabled_reason = 'file_missing'`) et passe au suivant.
- **Votes & Historique** : les votes Redis (`vote:{track_id}:{ip}`) sont consolidés dans `play_history` au changement de titre.
- **Live DJ & Secours** : connexion Harbor `:8005/live` avec fondu FX (`in_live`/`out_live`) ; fallback `/media/jingles/emergency.mp3` si l'API échoue.
- **Pipeline d'ingestion** : suppression silences (`< -50 dB`), `44.1 kHz` stéréo, normalisation **EBU R128 (`-23 LUFS / -1 dBTP`)**, détection BPM/Camelot, préécoute 5s, déduplication (`source_id`, `audio_hash`, `(artiste, titre, durée ±3s)`) vers `media/duplicates`, erreurs vers `media/quarantine`.
- **Stockage dédié** : chemins virtuels `/media/...` en base ; monter un disque externe sur `/media:ro` dans [`docker-compose.yml`](file:///d:/radio/RADIO/docker-compose.yml) sans modifier la base.

---

## Répertoire des Commandes Clés

### 1. Initialisation & Stack Docker

```bash
cp .env.example .env                                             # Créer la config locale (.env)
python scripts/generate_seed_media.py                            # Générer les médias de démarrage (seed)
docker compose up -d --build                                     # Construire et démarrer toute la stack
docker compose up -d                                             # Démarrer la stack sans rebuild
docker compose ps                                                # État et healthchecks des conteneurs
docker compose logs -f backend liquidsoap                        # Logs temps réel API + moteur audio
docker compose logs -f icecast ffmpeg-stream                     # Logs diffusion web + push YouTube RTMP
docker compose restart backend liquidsoap                        # Redémarrer après reconnexion d'un disque média
docker compose stop                                              # Mettre en pause les conteneurs
docker compose down                                              # Arrêter et supprimer les conteneurs (volumes gardés)
```

### 2. API, Monitoring & Flux Audio

```bash
curl -s http://localhost:8080/health                             # Santé API + stats catalogue (tracks/jingles/fx)
curl -s http://localhost:8080/api/v1/now-playing                 # Titre en cours et 3 précédents
curl -s -X POST http://localhost:8080/api/v1/catalog/sync        # Ré-auditer le disque à chaud
curl -s -H "X-Api-Token: $LIQUIDSOAP_API_TOKEN" http://localhost:8080/api/v1/liquidsoap/next  # Simuler un appel T-30
curl -s -X POST http://localhost:8080/api/v1/votes -H "Content-Type: application/json" -d '{"energie":4}'
ffplay -nodisp http://localhost:8000/live.opus                   # Écouter le flux Opus Icecast en local
# Interface Web : http://localhost:3000 | Flux Web : http://localhost:8000/live.opus
# Live DJ Harbor (OBS / Mixxx / Butt) : <IP>:8005 | Montage : /live | Auth : LIQUIDSOAP_HARBOR_USER / PASSWORD (.env)
```

### 3. Ingestion Audio & Téléchargement YouTube

```bash
pip install -r ingestion/requirements.txt                        # Installer les dépendances d'ingestion
python ingestion/ingest.py --mode musique                        # Ingérer les musiques depuis media/incoming
python ingestion/ingest.py --mode jingle                         # Ingérer les jingles (hourly, style, etc.)
python ingestion/ingest.py --mode fx                             # Ingérer les FX (harbor_in, harbor_out, etc.)
python ingestion/ingest.py -m musique -s ./media/incoming -d ./media/music -q ./media/quarantine --duplicates-dir ./media/duplicates
python ingestion/ingest.py -m musique -y "URL_PLAYLIST"          # Télécharger playlist YouTube puis ingérer
python ingestion/ingest.py -y "URL_PLAYLIST" --youtube-limit 20 --youtube-archive media/incoming/.yt_archive.txt
python ingestion/youtube_downloader.py "URL_PLAYLIST"            # Télécharger seul dans media/incoming
python ingestion/youtube_downloader.py "URL_PLAYLIST" -o media/incoming -f mp3 -q 320 -l 10 -a media/incoming/.yt_archive.txt
```

### 4. Base de Données PostgreSQL & Redis

```bash
docker exec -i radio-postgres psql -U radio_user -d radio_db < scripts/init-db.sql  # Appliquer schéma/migrations
python scripts/seed_database.py                                  # Insérer/réinitialiser le catalogue de démo
python scripts/sync_catalog.py                                   # Synchroniser disponibilité disque -> DB (CLI)
docker exec radio-postgres pg_dump -U radio_user radio_db > radio_backup.sql       # Sauvegarder la BDD (dump SQL)
docker exec -i radio-postgres psql -U radio_user -d radio_db < radio_backup.sql    # Restaurer la BDD depuis un dump
docker exec -it radio-postgres psql -U radio_user -d radio_db -c "SELECT id, titre, artiste, bpm, activ, is_available FROM tracks ORDER BY id;"
docker exec -it radio-postgres psql -U radio_user -d radio_db -c "SELECT id, titre, path, disabled_reason FROM tracks WHERE is_available = FALSE;"
docker exec -it radio-postgres psql -U radio_user -d radio_db -c "SELECT p.played_at, t.artiste, t.titre, p.target_energy, p.total_votes FROM play_history p LEFT JOIN tracks t ON t.id = p.track_id ORDER BY p.played_at DESC LIMIT 10;"
docker exec -it radio-postgres psql -U radio_user -d radio_db -c "SELECT id, titre, trigger_type, target_value, is_available FROM jingles;"
docker exec -it radio-postgres psql -U radio_user -d radio_db -c "SELECT id, name, event_type, is_available FROM fx;"
docker exec -it radio-redis redis-cli GET current_track_id       # Lire l'ID de la piste en cours dans Redis
docker exec -it radio-redis redis-cli KEYS "track_votes:*"       # Lister les ensembles de votes actifs
```

### 5. Stockage sur Disque Dur Externe Dédié

```bash
# 1. Dans docker-compose.yml (backend, liquidsoap, ffmpeg-stream), remplacer ./media:/media:ro par E:/radio_media:/media:ro
# 2. Télécharger et ingérer directement vers le disque externe :
python ingestion/ingest.py -m musique -y "URL_PLAYLIST" -s E:/radio_media/incoming -d E:/radio_media/music -q E:/radio_media/quarantine --duplicates-dir E:/radio_media/duplicates
# 3. Sauvegarder le dump SQL sur le disque externe :
docker exec radio-postgres pg_dump -U radio_user radio_db > E:/radio_media/radio_db_backup.sql
```

### 6. Tests & Non-Régression

```bash
python backend/tests/test_scoring.py                             # Tests scoring V1, JIT, catalog_sync et votes
python ingestion/tests/test_ingestion.py                         # Tests ingestion, YouTube et déduplication
python tests/smoke_test.py                                       # Smoke test global (imports, ORM, API, Camelot)
python -m py_compile backend/app/main.py backend/app/services/scoring.py backend/app/services/catalog_sync.py ingestion/ingest.py ingestion/youtube_downloader.py
```
