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
| **Frontend / Nginx** | UI Vue 3, proxy same-origin (`/api`, `/ws`, `/live.opus`), porte mot de passe | `3000` |
| **FastAPI** | Arc `X=3`, matrice `M[N,N]`, votes TTL 10 min, créneaux UTC, `/master/skip` | `8080` |
| **Liquidsoap** | `request.dynamic`, transitions DJ adaptatives, `emergency_gate` (> 4 s / panne), Harbor | `8005` |
| **Icecast 2** | Diffuseur `/live.opus` (`burst-size=24576`) + secours `/live.mp3` (192k) | `8000` |
| **PostgreSQL / Redis** | Catalogue (`tags_ref` 21 tags), historique, votes actifs 600 s | interne |

## Fonctionnement Bêta 2.0

- **Sélection (`Arc X=3`)** : Beam Search (`X=3`, `W=8`) + matrice `M[N,N]` (BPM, Camelot, style, danceabilité et bordures audio, sans énergie) + exclusion du dernier titre (`/next` sans écriture SQL).
- **Votes (TTL 10 min)** : cookie `HttpOnly` (`radio_sid`), tags illimités modifiables (sans vote d'énergie), priorisation des tags connexes du catalogue dans `INFLUENCER` (avec accès complet `+ TOUS LES TAGS`), affichage `VOTE(S) : tag xN`.
- **Propositions YouTube** : formulaire dans `MENU` (lien YouTube + tags facultatifs), file privée dans `/admin` sans téléchargement automatique.
- **Créneaux dédiés (`Capability URL`)** : réservation dans `MENU` (`12h–00h` `Europe/Paris`, max `2h`, horizon `7 jours`, stock `>= 15 titres/h`, anti-abus Redis), page `/res/<token>` pour check-in (`T-60 min`) et annulation, modération dans `/admin`.
- **Skip public conditionnel** : `POST /api/v1/skip` accessible au public uniquement lorsque le morceau actif possède `typebeat` et (`rap` ou `freestyle`) (verrou par morceau + cooldown anti-chaîne) ; `/master/skip` reste réservé à `/admin`.
- **Transitions DJ** : fenêtre `2.5 s` (`6.0 s` en électronique : `house`, `techno`, `dub`, `dnb`, `breakbeat`, `fouronthefloor`), Bass Swap `320 Hz`, adoucissement de brillance et passe-haut doux `35→180 Hz` (`centroid_in`/`out`), densité rythmique (`onset_rate_in`/`out`), *delay freeze* sur fins sèches, fondus asymétriques, limiteur doux `-1.5 dBFS`, calage sur la grille rythmique (`ticks` pour `liq_cue_in`/`liq_cue_out`), règles `mix_electro_long`, `intro_calme`, `anti_galop` (0.5x/1x/2x + cut propre et écho calé au BPM), `mix_dj` (BPM/Camelot), genre (`acoustique` / `club`).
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
- `STARTED_NOTIFY_DELAY_SEC=2.0` : cale `/started` sur la latence Icecast/client.

### Ingestion & Tags
```bash
python ingestion/ingest.py --mode musique    # -18 LUFS / -1.5 dBTP, Essentia
python ingestion/ingest.py --mode jingle
python ingestion/ingest.py --mode fx
```
22 tags : `afro`, `jazz`, `fusion`, `rock`, `freestyle`, `rap`, `g-funk`, `hyperpop`, `reggae`, `funk`, `disco`, `pop`, `dnb`, `breakbeat`, `house`, `techno`, `sample`, `typebeat`, `acoustic`, `drumless`, `fouronthefloor`, `dub`.

## Tests & Stats

```bash
python tests/smoke_test.py                                      # Suite globale (140 checks)
sh tests/test_nginx_routing.sh                                  # Routage Nginx (stack active)
python -m unittest -v backend.tests.test_adaptive_crossfade     # Audio + intégration Liquidsoap
docker run --rm --network none -v "$PWD/backend/app:/app/app:ro" \
  -v "$PWD/backend/tests:/tests:ro" -e PYTHONPATH=/app \
  --entrypoint python radio-backend /tests/test_scoring.py      # Scoring, votes, skip, créneaux
```

Simulation hors antenne : `scripts/stats_on_current_algorithm.py`, `scripts/compare_algorithm_stats.py`, `scripts/analyze_transition_coherence.py`, `scripts/analyze_public_direction.py`.

## Documentation
- V1 (figée) : [`docs/MANIFESTE.md`](docs/MANIFESTE.md) · [`docs/ALGORITHMES.md`](docs/ALGORITHMES.md) · [`docs/LOTS.md`](docs/LOTS.md)
- V2 (actuelle) : [`docs/MANIFESTE_v2.md`](docs/MANIFESTE_v2.md) · [`docs/ALGORITHMES_v2.md`](docs/ALGORITHMES_v2.md) · [`docs/LOTS_v2.md`](docs/LOTS_v2.md)
