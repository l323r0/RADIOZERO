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
  - `backend/app/api/v1/liquidsoap.py` : `/next` exclut le dernier titre renvoyé (`last_returned_track_id`), transmet les métadonnées + `liq_cue_out` via `annotate:`, et écrit `next_projection_tags` sur `[B1, B2, B3]` sans écriture SQL nominale ; `/started` déduplique l'historique, publie `current_track_energie` et protège la piste active.
- **Reste** : déploiement **Raspberry Pi (ARM64)** + Tailscale et écoute continue `> 2h` sur catalogue réel.

### Lot 5 · Console Maître Minimale & `on_master_skip()` — `✔`

- **Acquis** :
  - `backend/app/api/v1/master.py` : `GET /status`, `POST /skip` (demande de skip avec FX disponible facultatif ; le titre suivant est choisi par `/liquidsoap/next`). Le déclenchement manuel des FX est désactivé.
  - `backend/app/services/liquidsoap_control.py` : contrôle des fichiers FX et accusé de réception de la commande `radio.skip`.
  - `frontend/src/components/AdminConsole.vue` + fallback SPA `frontend/nginx.conf` (`/admin` accessible).
- **Validation** : le retour API confirme l'acceptation du skip par Liquidsoap, pas la lecture effective du FX ; un FX absent ne bloque pas le skip et un échec Liquidsoap est signalé.

### Lot 6 · `Prochaine Transition` & `Prochain Jingle` + Worker FFmpeg `T-15s` — `◐`

- **Acquis** :
  - `backend/app/services/transitions.py` : fonctions historiques de planification de transition et de jingle, non utilisées pour déclencher des FX en programmation normale.
  - `backend/app/api/v1/liquidsoap.py` : réserve le prochain titre sans mettre de FX en file.
  - `docker/liquidsoap/radio.liq` : accepte un FX uniquement dans la commande de skip, isole `emergency.mp3` derrière `emergency_gate` (> 4 s / panne API), encode en Opus `complexity=6` et cale `/started` (`STARTED_NOTIFY_DELAY_SEC=2.0`).
  - `docker/liquidsoap/adaptive_crossfade.liq` : transitions DJ adaptatives (`0.8–2.5 s`), Bass Swap `320 Hz`, fondus asymétriques, règles `intro_calme`, `anti_galop` (+ écho), `mix_dj` (BPM/Camelot) et genre (`acoustique` / `club`).
- **Reste** : pré-rendu FFmpeg `T-15s` et Watchdog `T-5s` de `render_worker.py` non intégrés ; le bêta joue le clip FX source dans sa durée native comme pont entre deux titres.

---

## PHASE 2 — Bêta 2.0 (5 profils de confiance · VPN Tailscale)

### Lot 7 · Boucle Démocratique & Sécurité Votes (Zéro Compte) — `✔`

- **Acquis** :
  - `backend/app/api/v1/votes.py` & `backend/app/schemas/vote.py` : cookie `HttpOnly` (`radio_sid`), rate-limiting par session (`30/min`) + plafond IP (`300/min`), vote énergie `-1`/`+1` relatif au titre actif (verrouillé 10 min) + tags illimités modifiables (TTL 10 min / `600 s`, aligné sur les modifications de tags), `GET /votes/me` et `DELETE /votes/me`, diffusion `TRAJECTOIRE` + `VOTE : tag xN` sur `/ws`.
- **Validation** : `test_scoring.py` + `smoke_test.py` ✔ ; `WS /ws` diffuse `votes_consideres`, `arc_tags`, `audience_tag_counts`, `energy_up_count`/`energy_down_count`.

### Lot 8 · Interface Web `MODE FULL` & `MODE ECO` — `✔`

- **Acquis** :
  - `frontend/src/App.vue`, `frontend/index.html`, `frontend/nginx.conf` : style suisse minimaliste 3 couleurs (`#000000`, `#F4E4C1`, `#E02418`), responsive mobile/desktop (`100dvh`), `MODE FULL` + `ECO`, porte mot de passe unique (`BETA_ACCESS_PASSWORD` + `?k=`), proxy Nginx same-origin (`/api`, `/ws`, `/live.opus`) + cache `no-cache`, `TRAJECTOIRE` + `VOTE : tag xN`, `INFLUENCER` épuré (énergie `-1`/`+1` + 8 tags prioritaires / `+ TOUS LES TAGS`), reconnexion WebSocket/audio renforcée et polling 30 s.
- **Validation** : déployé en Bêta 2.0 via `tailscale funnel --bg 3000`.

### Lot 9 · Créneaux Dédiés & Boîte à Propositions (`Capability URL`) — `◐`

- **Acquis** :
  - `backend/app/api/v1/creneaux.py` : `POST /creneaux` (`2h max`, conversion UTC réelle, garde anti-chevauchement `HTTP 409`, contrôle stock compatible, token secret), `POST /{token}/checkin` (`T-60 → T-0` + `calc_alpha` proportionnel + `RAMPE_SORTIE_SEC`), `DELETE /{token}`, `GET /active`.
- **Reste** : UI de réservation / check-in, mémo vocal d'intro, et boîte à propositions en ligne.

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
