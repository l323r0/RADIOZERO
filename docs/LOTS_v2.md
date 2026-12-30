# RADIO-ZERO — Roadmap de Déploiement v2.0 (Lots × Phases)

```text
PHASES : [===== PHASE 1 : BÊTA (Maître seul · RPi + Tailscale) =====][==== PHASE 2 : BÊTA 2.0 (5 profils · Tailscale) ====][=== PHASE 3 : PROD (Public · Cloudflare) ===]
LOTS   :  L1(✔) ─► L2(✔) ─► L3(◐) ─► L4(◐) ─► L5(✔) ─► L6(◐) ──► L7(✔) ─► L8(◐) ─► L9(◐) ─► L10(OptiPlex) ─► L11(WebGL/12-00h) ─► L12(Public) ─► L13(Effet) ─► L14(Live/YT)
```

> Légende : `✔` Acquis / Validé · `◐` Socle code prêt (reste média / intégration / déploiement) · `○` À faire

---

## PHASE 0 — Socle Local (Acquis)

### Lot 1 · Existant (`PC dev WSL`) — `✔`

- **Acquis** : Stack Docker (`Icecast 2`, `Liquidsoap` + Harbor, `FastAPI V1`, `PostgreSQL 16`, `Redis 7`, `Vue 3`, `FFmpeg RTMP`), scoring V1, garde-fou JIT, `ingest.py` + `youtube_downloader.py`, `smoke_test.py` (140/140 ✔).

---

## PHASE 1 — Bêta (1 seul auditeur : Maître · Raspberry Pi + VPN Tailscale)

### Lot 2 · Hygiène BDD & Profils Docker — `✔`

- **Acquis** :
  - `scripts/init-db.sql` & `backend/app/models/track.py` : schéma remis à plat (`scene`, `play_count`, descripteurs 4 mesures, `jingles`, `fx`, `creneaux`).
  - `ingestion/tags_reference.py` & `tags_ref` : alignés sur les **21 tags en minuscules**.
  - `ingestion/audio_processing.py` : normalisation passée à **`-18 LUFS / -1.5 dBTP`**.
  - `docker-compose.yml` : `radio-ffmpeg-stream` isolé sous `profiles: ["youtube"]`.
- **Validation** : `smoke_test.py` 140/140 ✔ ; stack Docker reconstruite sur BDD vierge ✔.

### Lot 3 · Ingestion Essentia (4 Mesures) & Matrice `M[N, N]` — `◐`

- **Acquis** :
  - `ingestion/audio_processing.py` : `extract_essentia_descriptors` (fenêtre 4 mesures, `outro_cue_sec` `< -24 dBFS`, `intro_calme`) + `analyze_short_audio` (`jingles`/`fx`).
  - `backend/app/services/match_matrix.py` : matrice `M[N, N]` (`float32` RAM, lookup `< 1 ms`, mise à jour incrémentale) chargée au démarrage dans `main.py` (`matrix_size` exposé dans `/health`).
- **Reste** : appeler ces extracteurs dans `ingest.py` (sur machine avec Essentia) + ingérer un lot test réel (musique + jingle + fx).

### Lot 4 · Moteur `Prochain Son (Arc X=3)` & Mise en ligne Bêta 1 — `◐`

- **Acquis** :
  - `backend/app/services/arc_engine.py` : `algo_prochain_son` (`Beam Search X=3`, `W=8`, `TOP_K=40`, asymétrie `65/35 → 50/50 → 35/65`, repli 3 niveaux, Softmax Top-3, mode Dérive `alpha=0`); ajustements culturels, nouveauté et fatigue des tags appliqués comme multiplicateur du score.
  - `backend/app/services/scoring.py` : intégration d'Arc, contrôle JIT limité à `B1`, recalcul après disqualification d'un fichier manquant; les préférences votes/créneau alimentent l'intention.
  - `backend/app/api/v1/liquidsoap.py` : `/next` exclut le dernier titre renvoyé (`last_returned_track_id`), transmet les métadonnées (`bpm`, `camelot`, `intro_calme`, `tags`, `liq_cross_duration`, `centroid_in`/`out`, `onset_rate_in`/`out`, `liq_cue_in`/`liq_cue_out` calés sur `ticks`) via `annotate:`, sans écriture SQL nominale ; `/started` déduplique l'historique et protège la piste active.
- **Validation** : déploiement **Raspberry Pi (ARM64)** + Tailscale et écoute continue validée.

### Lot 5 · Console Maître Minimale & `on_master_skip()` — `✔`

- **Acquis** :
  - `backend/app/api/v1/master.py` : `GET /status`, `POST /skip` (protégé par `X-Api-Token`), modération des propositions YouTube et des créneaux. Le déclenchement manuel des FX est désactivé (`HTTP 410`).
  - `backend/app/api/v1/radio.py` : `POST /api/v1/skip` public conditionnel réservé aux titres portant `typebeat` et (`rap` ou `freestyle`), avec cooldown `10 s` et verrou par titre `30 s`.
  - `backend/app/services/liquidsoap_control.py` : contrôle des fichiers FX et accusé de réception de la commande `radio.skip`.
  - `frontend/src/components/AdminConsole.vue` + fallback SPA `frontend/nginx.conf` (`/admin` accessible).
- **Validation** : le retour API confirme l'acceptation du skip par Liquidsoap, pas la lecture effective du FX ; un FX absent ne bloque pas le skip et un échec Liquidsoap est signalé.

### Lot 6 · `Prochaine Transition` & `Prochain Jingle` + Worker FFmpeg `T-15s` — `◐`

- **Acquis** :
  - `backend/app/services/transitions.py` : fonctions historiques de planification de transition et de jingle, non utilisées pour déclencher des FX en programmation normale.
  - `backend/app/api/v1/liquidsoap.py` : réserve le prochain titre sans mettre de FX en file.
  - `docker/liquidsoap/radio.liq` : flux Ogg/Opus continu sans *chaining* (`add(normalize=false, [blank(), metadata.map(...)])`), second flux universel `/live.mp3` (192k), `emergency_gate` (> 4 s / panne API), Opus `complexity=6` et `/started` calé (`STARTED_NOTIFY_DELAY_SEC=2.0`).
  - `docker/liquidsoap/adaptive_crossfade.liq` : fenêtre `2.5 s` (`6.0 s` en électronique : `mix_electro_long` en 8/12 mesures, `mix_electro`), Bass Swap `320 Hz`, adoucissement de brillance et passe-haut doux (`centroid_in`/`out`), densité rythmique (`onset_rate_in`/`out`), *delay freeze* (`radio_delay_freeze`), fondus asymétriques, limiteur doux `-1.5 dBFS`, `anti_galop` `0.5x/1x/2x` + cut propre et écho calé au BPM.
- **Reste** : pré-rendu FFmpeg `T-15s` et Watchdog `T-5s` de `render_worker.py` non intégrés ; le bêta joue le clip FX source dans sa durée native comme pont entre deux titres.

---

## PHASE 2 — Bêta 2.0 (5 profils de confiance · VPN Tailscale)

### Lot 7 · Boucle Démocratique & Sécurité Votes (Zéro Compte) — `✔`

- **Acquis** :
  - `backend/app/api/v1/votes.py` & `backend/app/schemas/vote.py` : cookie `HttpOnly` (`radio_sid`), rate-limiting par session (`30/min`) + plafond IP (`300/min`), votes par tags illimités modifiables (sans vote d'énergie, TTL 10 min / `600 s`, jusqu'à 5 tags affichés), `GET /votes/me` et `DELETE /votes/me`, diffusion `VOTE(S) : tag xN` sur `/ws`.
- **Validation** : `test_scoring.py` ✔ ; `WS /ws` diffuse `votes_consideres`, `audience_tag_counts`, `creneau_actif`.

### Lot 8 · Interface Web `MODE FULL` & `MODE ECO` — `✔`

- **Acquis** :
  - `frontend/src/App.vue`, `frontend/index.html`, `frontend/nginx.conf` : style suisse 3 couleurs, `MODE FULL` + `ECO` (ferme tous les tiroirs), `TITRE ~ Key`, porte mot de passe unique (`BETA_ACCESS_PASSWORD` + `?k=`), proxy Nginx same-origin (`/api`, `/ws`, `/live.opus`, `/live.mp3`), résolveur DNS Docker dynamique (`127.0.0.11 valid=10s`), `proxy_read_timeout 86400s`, blocage des chemins cachés (`404`), rotation logs Docker (`10m x 3`), `INFLUENCER` avec tags connexes du catalogue, `HISTORIQUE` avec tags, `AGENDA` + `MON CRENEAU`, `MediaSession`, watchdog `currentTime` et bascule automatique `/live.mp3`.
- **Validation** : déployé en Bêta 2.0 via `tailscale funnel --bg 3000`.

### Lot 9 · Créneaux Dédiés & Boîte à Propositions (`Capability URL`) — `✔`

- **Acquis** :
  - `backend/app/api/v1/creneaux.py` : `POST /creneaux` (`2h max`, plage `12h–00h` `Europe/Paris`, horizon `7 j`, garde `409`, contrôle stock `>= 15 titres/h`, anti-abus Redis), `GET /upcoming`, `GET /{token}`, `POST /{token}/checkin`, `DELETE /{token}`, `GET /active`.
  - `frontend/src/components/ReservationView.vue` & `MENU` dans `App.vue` : formulaire `RESERVER UN CRENEAU ?`, page `/res/<token>` (check-in / annulation), `PROPOSER UN SON ?` (YouTube + file privée `/admin` via `track_suggestions`).
- **Reste** : mémo vocal d'intro (reporté après la Bêta).

### Lot 10 · Migration Infrastructure `Dell OptiPlex 7060 Micro` — `○`

- Déploiement `docker-compose.yml` sur **OptiPlex** (ou VPS 4 vCores), restauration `pg_dump`, montage `/media:ro`, bascule Tailscale.

---

## PHASE 3 — Production (Accès Public · Cloudflare Tunnel)

### Lot 11 · Esthétique `WebGL` & Cycle Horaire `12h–00h / 00h–12h` — `○`

- **Web Audio API** + shaders **WebGL** (BPM, Bass, Énergie, datamosh) + repli CSS ; bascule `12h–00h` / `00h–12h` (`FORCE_24H=true` en dev).

### Lot 12 · Durcissement & Ouverture Publique — `○`

- **`Cloudflare Tunnel`** (TLS, zéro port entrant exposé), sauvegardes auto `pg_dump`, supervision `/health` + alertes.

### Lot 13 · Module Dépriorisé : `Prochain Effet` (Facultatif 30%) — `○`

- `algo_prochain_effet` (Zones Rouge/Ambre/Verte, proba 30%, `[20%..80%]`, auto-désactivation sur charge/Watchdog).

### Lot 14 · Modules Auxiliaires : `Live / Libre Antenne` & `YouTube RTMP` — `○`

- `on_live_switch(IN/OUT)` sur Harbor `:8005/live` + routage Libre Antenne + activation `--profile youtube`.
