# RADIO-ZERO

Webradio libre, participative et algorithmique (**Liquidsoap**, **Icecast 2**, **FastAPI**, **PostgreSQL 16**, **Redis 7**, **Vue 3**).

## Architecture

```mermaid
flowchart LR
  U[Auditeurice] -->|HTTPS / Tailscale| N[Nginx :3000]
  N -->|UI + Cache| UI[Vue 3 /admin]
  N -->|/api + /ws| API[FastAPI :8080]
  N -->|/live.opus| ICE[Icecast :8000]
  API <--> PG[(PostgreSQL)]
  API <--> RD[(Redis · votes 10m)]
  LS[Liquidsoap :8005] -->|GET /next + annotate| API
  LS -->|POST /started +2s| API
  LS -->|Opus 128k c=6| ICE
```

## Services & Accès

| Service | Rôle | Port |
| :--- | :--- | :--- |
| **Frontend / Nginx** | UI Vue 3 + PWA (`R0`), `/carte` statique, `/admin` (LAN/Tailscale), proxy same-origin | `3000` |
| **FastAPI** | Arc `X=3`, matrice `M[N,N]`, votes TTL 10 min, créneaux UTC, `/master/*` (`ADMIN_TOKEN`) | `127.0.0.1:8080` |
| **Liquidsoap** | `request.dynamic` + `cue_cut`, transitions DJ adaptatives, `emergency_gate` (> 4 s / panne), Harbor | `8005` |
| **Icecast 2** | Diffuseur `/live.opus` (`burst-size=16384`, `queue-size=262144`) + secours `/live.mp3` (192k), config `envsubst` | `8000` |
| **PostgreSQL / Redis** | Catalogue (`tags_ref` 21 tags), historique, votes actifs 600 s | interne |

## Fonctionnement Bêta 2.0

- **Sélection (`Arc X=3`)** : Beam Search (`X=3`, `W=8`) + matrice `M[N,N]` (BPM, Camelot, style, danceabilité et bordures audio, sans énergie) + exclusion du dernier titre (`/next` sans écriture SQL).
- **Votes (TTL 10 min)** : cookie `HttpOnly` (`radio_sid`), tags illimités modifiables (sans vote d'énergie), priorisation des tags connexes du catalogue dans `INFLUENCER` (avec accès complet `+ TOUS LES TAGS`), affichage `VOTE(S) : tag xN`.
- **Propositions YouTube** : formulaire dans `MENU` (lien YouTube + tags facultatifs), file privée dans `/admin` sans téléchargement automatique.
- **Créneaux dédiés (`Capability URL`)** : réservation dans `MENU` (`12h–00h` `Europe/Paris`, max `2h`, horizon `7 jours`, stock `>= 15 titres/h`, anti-abus Redis), page `/res/<token>` pour check-in (`T-60 min`) et annulation, modération dans `/admin`.
- **Skip public conditionnel** : `POST /api/v1/skip` accessible au public uniquement lorsque le morceau actif possède `typebeat` et (`rap` ou `freestyle`) (verrou par morceau + cooldown anti-chaîne) ; `/master/skip` reste réservé à `/admin`.
- **Transitions DJ** : fenêtre `2.5 s` (`8.0 s` en électronique : `house`, `techno`, `dnb`, `breakbeat`, `fouronthefloor`), Bass Swap `320 Hz`, phrasé 4 mesures (`16 * beat`), adoucissement de brillance et passe-haut doux `35→180 Hz` (`centroid_in`/`out`), densité rythmique (`onset_rate_in`/`out`), *delay freeze* sur fins sèches, fondus asymétriques, limiteur doux `-1.5 dBFS`, calage sur la grille rythmique (`ticks` pour `liq_cue_in`/`liq_cue_out` + `cue_cut`, avec anticipation de sortie dans les 20 derniers % `[80%..90%]` et entrée dans les 10 premiers % en électronique), règles `mix_electro_long`, `intro_calme`, `anti_galop` (0.5x/1x/2x + cut propre et écho calé au BPM), `mix_dj` (BPM/Camelot), genre (`acoustique` / `club`).
- **Interface Swiss Style × 8-bit & PWA** : barre de progression graphique sans texte à 8 variantes déterministes synchronisée sur la durée utile (`cue_out - cue_in`), polices auto-hébergées (`Space Grotesk`, `IBM Plex Mono`, `Silkscreen`), cartouche `R0`, PWA installable (`manifest.webmanifest`, `sw.js` *audio-safe*, bulle d'invitation après clic sur `LECTURE`), et carte interactive statique **`/carte`** (10 Archipels, Ponts, Hubs, Historique réel).
- **Console `/admin` mobile-first & sécurisée** : isolée au LAN/Tailscale via Nginx, authentifiée par `ADMIN_TOKEN` + cookie `HttpOnly` HMAC + rate-limiting Redis, avec monitoring live (Icecast, auditeurs, `α`, votes), modération des propositions/créneaux, `SYNC MATRIX` à chaud et micro-curation du catalogue (tags cliquables + désactivation réversible).
- **Tonalité affichée** : note majeure (`A`) ou mineure (`Am`), uniquement si elle est renseignée et que sa confiance dépasse le seuil utilisé pour la compatibilité harmonique ; il s'agit d'une estimation.
- **FX & Secours** : FX uniquement sur `SKIP` ; `emergency.mp3` uniquement sur panne API ou absence > 4 s.
- **Accès bêta** : porte 1 champ (`BETA_ACCESS_PASSWORD` dans `.env`, ou `?k=...`), `tailscale funnel --bg 3000`.

## Commandes essentielles

```bash
cp .env.example .env
docker compose up -d --build                 # Démarrer la stack
docker compose --profile youtube up -d       # Miroir YouTube RTMP (optionnel)
docker compose ps                            # État des conteneurs
```

À la prochaine création du conteneur frontend, la configuration Nginx sera
montée depuis `frontend/nginx.conf`. Après modification, vérifier avec
`docker compose exec frontend nginx -t`, puis recharger avec
`docker compose exec frontend nginx -s reload`.

### Variables Liquidsoap (`.env` ou override)
- `ADAPTIVE_CROSSFADE=true|false` : active/coupe les fondus adaptatifs (`true` via Compose).
- `FREQUENCY_TRANSITIONS=true|false` : active/coupe le Bass Swap `320 Hz` (`true` via Compose).
- `STARTED_NOTIFY_DELAY_SEC=3.0` : cale `/started` sur la latence Icecast/client.
- `ADMIN_TOKEN` : secret dédié à la Console Maître `/admin` (distinct de `LIQUIDSOAP_API_TOKEN`).

### Ingestion, Migration Laptop → Pi & Sauvegardes
```bash
# Workflow automatisé depuis le laptop :
bash scripts/laptop_ingest.sh      # git pull, alignement ID, YouTube + propositions approved, prepare & review
bash scripts/laptop_push_to_pi.sh  # rsync audio, import SQL, catchup_descriptors, /catalog/sync à chaud, /carte, backup

# Sur le Raspberry Pi :
bash scripts/backup_db.sh          # Dump PostgreSQL compressé dans backups/ (rotation 5 max)
docker compose exec -T backend python3 - --stdout < scripts/export_catalog_graph.py > catalog_graph.html
```
21 tags : `afro`, `jazz`, `fusion`, `rock`, `freestyle`, `rap`, `g-funk`, `hyperpop`, `reggae`, `funk`, `disco`, `pop`, `dnb`, `breakbeat`, `house`, `techno`, `sample`, `typebeat`, `acoustic`, `drumless`, `fouronthefloor`.

## Tests & Stats

```bash
docker compose exec -T -e LIQUIDSOAP_API_TOKEN="" -e ADMIN_TOKEN="" backend python3 tests/test_scoring.py
# Ou par module : tests/test_arc.py · tests/test_liquidsoap_api.py · tests/test_radio_master.py
```
CI GitHub Actions (`.github/workflows/ci.yml`) : exécute `tests/test_scoring.py` et `npm run build` à chaque push/PR sur `main`.

Simulation hors antenne : `scripts/stats_on_current_algorithm.py`, `scripts/compare_algorithm_stats.py`, `scripts/analyze_transition_coherence.py`, `scripts/analyze_public_direction.py`.

## Documentation
- V1 (figée) : [`docs/MANIFESTE.md`](docs/MANIFESTE.md) · [`docs/ALGORITHMES.md`](docs/ALGORITHMES.md) · [`docs/LOTS.md`](docs/LOTS.md)
- V2 (actuelle) : [`docs/MANIFESTE_v2.md`](docs/MANIFESTE_v2.md) · [`docs/ALGORITHMES_v2.md`](docs/ALGORITHMES_v2.md) · [`docs/LOTS_v2.md`](docs/LOTS_v2.md)
