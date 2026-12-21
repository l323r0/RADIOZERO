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
  - `backend/app/api/v1/liquidsoap.py` : `/next` réserve le titre jusqu'à `/started`; `/started` déduplique l'historique, libère sa réservation et protège la piste active contre les notifications retardées.
- **Reste** : déploiement **Raspberry Pi (ARM64)** + Tailscale et écoute continue `> 2h` sur catalogue réel.

### Lot 5 · Console Maître Minimale & `on_master_skip()` — `✔`

- **Acquis** :
  - `backend/app/api/v1/master.py` : `GET /status`, `POST /skip` (demande de skip à Liquidsoap; le titre suivant est choisi par `/liquidsoap/next`), déclenchement manuel FX mis en file Liquidsoap à la prochaine frontière de piste.
  - `backend/app/services/liquidsoap_control.py` : contrôle des fichiers FX et accusé de réception de `manual_fx.push` / `transition_fx.push`.
  - `frontend/src/components/AdminConsole.vue` + fallback SPA `frontend/nginx.conf` (`/admin` accessible).
- **Validation** : le retour API confirme une mise en file, pas seulement une notification WebSocket ; un FX absent ou un échec Liquidsoap est signalé.

### Lot 6 · `Prochaine Transition` & `Prochain Jingle` + Worker FFmpeg `T-15s` — `◐`

- **Acquis** :
  - `backend/app/services/transitions.py` : sélection probabiliste d'un FX disponible pour la transition, avec fallback `CROSSFADE_SIMPLE`.
  - `backend/app/api/v1/liquidsoap.py` : met en file le FX de transition avant le titre réservé; les FX `transition_up` / `transition_down` seulement sont candidats.
  - `docker/liquidsoap/radio.liq` : lit les files `manual_fx` puis `transition_fx` entre les titres, sans interrompre une piste en cours.
- **Reste** : pré-rendu FFmpeg `T-15s` et Watchdog `T-5s` de `render_worker.py` non intégrés ; le bêta joue le clip FX source dans sa durée native comme pont entre deux titres.

---

## PHASE 2 — Bêta 2.0 (5 profils de confiance · VPN Tailscale)

### Lot 7 · Boucle Démocratique & Sécurité Votes (Zéro Compte) — `✔`

- **Acquis** :
  - `backend/app/api/v1/votes.py` : cookie `HttpOnly` (`radio_sid`), rate-limiting Redis sur hash IP quotidien, `1 vote modifiable/morceau` (Énergie + Tags), `calc_dissensus` stocké en Redis.
- **Validation** : `smoke_test.py` 140/140 ✔ ; reste à enrichir `WS /ws` avec la projection complète `B1/B2/B3` et `dette_minorites`.

### Lot 8 · Interface Web `MODE FULL` & `MODE ECO` — `◐`

- **Acquis** :
  - `frontend/src/App.vue` : `MODE FULL` + switch `ÉCO`, zone centrale `clamp()`, 3 tags max, crédit `Proposé par`, drawers `HISTORIQUE` / `INFLUENCER` (potard Énergie debouncé, nuage des 21 tags, projection, feedback, compte à rebours `T-30s`).
- **Reste** : ouvrir l'accès aux **5 profils de confiance** sur Tailscale.

### Lot 9 · Créneaux Dédiés & Boîte à Propositions (`Capability URL`) — `◐`

- **Acquis** :
  - `backend/app/api/v1/creneaux.py` : `POST /creneaux` (`2h max`, contrôle stock compatible, token secret), `POST /{token}/checkin` (`T-60 → T-0` + `calc_alpha` proportionnel + `RAMPE_SORTIE_SEC`), `DELETE /{token}`, `GET /active`.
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
