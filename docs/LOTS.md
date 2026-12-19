# RADIO-ZERO — Roadmap de Déploiement (Lots × Phases)

```text
PHASES : [===== PHASE 1 : BÊTA (Maître seul · RPi + Tailscale) =====][==== PHASE 2 : BÊTA 2.0 (5 profils · Tailscale) ====][=== PHASE 3 : PROD (Public · Cloudflare) ===]
LOTS   :  L1(Existant) ─► L2 ─► L3 ─► L4(1er flux Arc) ─► L5 ─► L6 ──► L7 ─► L8(UI) ─► L9(Créneaux) ─► L10(OptiPlex) ─► L11(WebGL/12-00h) ─► L12(Public) ─► L13(Effet) ─► L14(Live/YT)
```

---

## PHASE 0 — Socle Local (Acquis)

### Lot 1 · Existant (`PC dev WSL`)

- **Acquis** : Stack Docker (`Icecast 2`, `Liquidsoap` + Harbor, `FastAPI V1`, `PostgreSQL 16`, `Redis 7`, `Vue 3` minimal, `FFmpeg RTMP`), scoring V1, garde-fou JIT, `ingest.py` + `youtube_downloader.py`, `smoke_test.py`.

---

## PHASE 1 — Bêta (1 seul auditeur : Maître · Raspberry Pi + VPN Tailscale)

### Lot 2 · Hygiène BDD, Migrations & Profils Docker

- **Objectif** : Figer le socle data long terme sans perte de titres lors des évolutions futures.
- **Livrables** :
  - `migrations/` (`002_*.sql` idempotentes / Alembic) : ajout colonnes `Track` (`titre`, `propose_par`, `nationalite`, `scene`, `play_count`, descripteurs 4 mesures), tables/colonnes `FXSample` et `Creneau`.
  - `ingestion/tags_reference.py` & `tags_ref` : alignement strict sur les **21 tags** du Manifeste.
  - `ingestion/audio_processing.py` : passage normalisation `-23 LUFS` → **`-18 LUFS / -1.5 dBTP`** (conserve `youtube_downloader.py` CLI Maître).
  - `docker-compose.yml` : isolation `radio-ffmpeg-stream` sous `--profile youtube` (éteint par défaut).
- **Validation** : `ingest.py` + `smoke_test.py` passent ; migration appliquée sur BDD sans `DROP`.

### Lot 3 · Ingestion Essentia (4 Mesures) & Matrice `M[N, N]`

- **Objectif** : Doter la bibliothèque des descripteurs fins et supprimer le calcul audio au tirage.
- **Livrables** :
  - `ingestion/audio_processing.py` : extraction `Essentia` (`ticks`, `beats_confidence`, `key_strength`, `danceability`, fenêtre 4 mesures `rms_edge_in/out`, `onset_rate_in/out`, `FadeDetection -24 dBFS` → `outro_cue_sec` + `centroid_out`, `intro_calme` ; + analyse `jingles`/`fx`).
  - `backend/app/services/` : calcul et chargement RAM de la matrice `M[N, N]` (`float32`) au démarrage + mise à jour incrémentale à chaque `INSERT`.
- **Validation** : Ingestion d'un lot test (musique + jingle + fx) sur RPi ; `M[i, j]` interrogeable en `< 1 ms`.

### Lot 4 · Moteur `Prochain Son (Arc X=3)` & Mise en ligne Bêta 1 _(1er résultat fonctionnel)_

- **Objectif** : Premier flux radio intelligent et écoutable en continu par le Maître seul.
- **Livrables** :
  - `backend/app/services/scoring.py` : remplacement Scoring V1 par `algo_prochain_son` (`Beam Search X=3`, `W=8`, `top_k=40`, asymétrie `65/35 → 50/50 → 35/65`, `BONUS_ECART_CULT` / `BONUS_NOUVEAUTE` +20%, repli 3 niveaux, Softmax Top-3, mode Dérive `alpha=0`).
  - Ancrage `T_calc` sur `A.outro_cue_sec - 30s` (ou `outro_cue_sec / 2`).
  - Déploiement **tout-en-un sur Raspberry Pi (ARM64)** + montage `/media` + accès **Tailscale** pour le Maître.
- **Validation** : Écoute continue `> 2h` sur `http://<tailscale-rpi>:8000/live.opus` ; `test_scoring.py` vert ; zéro blanc à l'antenne.

### Lot 5 · Console Maître Minimale & `on_master_skip()`

- **Objectif** : Permettre au Maître de piloter et tester l'antenne à l'oreille sans redémarrer les conteneurs.
- **Livrables** :
  - `backend/app/api/v1/` : `POST /api/v1/master/skip` (calcul immédiat `T-0` + flag `HARD_CUT_FX`), endpoints triggers manuels jingle/FX (protégés par `X-Api-Token`).
  - `frontend/` : micro-vue `/admin` protégée par token (bouton Skip, triggers manuels, lecture niveau de repli / matrice).
- **Validation** : Clic Skip sur `/admin` coupe immédiatement le titre en cours et enchaîne `B1` en `< 1s`.

### Lot 6 · `Prochaine Transition` & `Prochain Jingle` + Worker FFmpeg `T-15s`

- **Objectif** : Enchaînements sculptés et jingles automatiques entre `A` et `B1`.
- **Livrables** :
  - `backend/app/services/` : `algo_prochaine_transition` (probabiliste non exclusif, fenêtre 2 mesures sur `ticks`, échantillons `DB_FX`, fallback `CROSSFADE_SIMPLE`) + `algo_prochain_jingle` (indépendant, proba ~`1/3`, `COOLDOWN_JINGLE`, placement `BETWEEN_A_B1` ou `DUCKING_B1`).
  - Worker FFmpeg asynchrone à `T-15s` + Watchdog sécurité `T-5s`.
  - `docker/liquidsoap/radio.liq` : exécution stricte `A(outro_cue_sec) → [Transition/FX] → [Jingle] → B1`.
- **Validation** : Pré-rendus FFmpeg générés en `< 200ms` ; bascule Watchdog testée sans coupure en simulant un retard.

---

## PHASE 2 — Bêta 2.0 (5 profils de confiance · VPN Tailscale)

### Lot 7 · Boucle Démocratique & Sécurité Votes (Zéro Compte)

- **Objectif** : Absorber des votes multiples fiables et préparer le retour temps réel WebSocket.
- **Livrables** :
  - `backend/app/api/v1/votes.py` : cookie session `HttpOnly` (`UUID`) + rate-limiting Redis sur hash IP (sel rotatif quotidien) + règle `1 vote modifiable/morceau`, réinitialisé à chaque nouveau titre.
  - Votes **Énergie + Tags** + `dette_minorites` + `calc_dissensus` + `MALUS_FATIGUE_TAG`.
  - `WS /ws` : payload JSON unifié (`trajectoire [B1 fixe, B2/B3 esquisses]`, `propose_par`, `projection_tags`, `votes_consideres`).
- **Validation** : Tests de charge votes simultanés + réinitialisation vérifiée au changement de piste.

### Lot 8 · Interface Web `MODE FULL` & `MODE ECO` _(Ouverture Phase 2)_

- **Objectif** : Livrer l'UI complète (hors WebGL) et ouvrir l'accès aux **5 profils de confiance**.
- **Livrables** :
  - `frontend/src/` (`Vue 3`) : `MODE FULL` + switch `MODE ECO`, zone centrale `clamp()`, 3 tags max, crédit `"Proposé par ... · Choisi pour : ..."`, drawers `HISTORIQUE` et `INFLUENCER` (_Potard Énergie_, nuage de tags, _Projection vivante_, _Feedback d'impact_, compte à rebours `T-30s`, debouncing strict).
  - Ajout des 5 pairs sur **Tailscale** pour session de tests communautaires.
- **Validation** : Les 5 testeurs votent simultanément sur mobile/desktop ; les déviations `B2/B3` s'affichent en direct.

### Lot 9 · Créneaux Dédiés & Boîte à Propositions (`Capability URL`)

- **Objectif** : Permettre aux auditeurices de réserver un créneau et proposer des titres.
- **Livrables** :
  - Backend + UI Créneaux : formulaire (`1/semaine`, `2h max`, contrôle auto stock compatible en base), génération **Lien Secret Unique** (`0radi0.org/res/...` + `localStorage`), check-in **`T-60 → T-0`** avec `calc_alpha` proportionnel + `RAMPE_SORTIE_SEC`, mémo vocal d'intro (`on_creneau_start`), bandeau UI `creneau_actif`.
  - Boîte à propositions en ligne (texte/tags sans upload direct) alimentant la file d'audit CLI du Maître.
- **Validation** : Cycle complet réservation → blocage stock insuffisant → check-in `T-30` → montée progressive `alpha` → mémo vocal → retour Mode Dérive.

### Lot 10 · Migration Infrastructure `Dell OptiPlex 7060 Micro` _(Pré-Prod)_

- **Objectif** : Basculer hors du Raspberry Pi avant l'ouverture publique (confort CPU/RAM/disque).
- **Livrables** :
  - Déploiement `docker-compose.yml` sur **Dell OptiPlex 7060 Micro** (ou VPS 4 vCores), restauration `pg_dump` + montage disque média `/media:ro`, bascule Tailscale.
- **Validation** : Stack complète opérationnelle sur OptiPlex avec zéro perte de BDD ni de fichiers audio.

---

## PHASE 3 — Production (Accès Public · Cloudflare Tunnel)

### Lot 11 · Esthétique `WebGL` & Cycle Horaire `12h–00h / 00h–12h`

- **Objectif** : Finaliser l'identité visuelle réactive et le rythme de saison (2 mois).
- **Livrables** :
  - `frontend/` : connexion flux audio à **Web Audio API** + shaders **WebGL** (BPM luminosité, Bass saturation, Énergie gradient rouge-bleu, datamosh transitions) + repli CSS.
  - Bascule horaire : `12h–00h` (Antenne Live) / `00h–12h` (tableau statique _Bilan métabolique_ de la veille + compte à rebours saison 2 mois) + variable `FORCE_24H=true` pour dev.
- **Validation** : Rendu fluide 60 fps côté client (0 % CPU serveur supplémentaire) ; bascule `00h–12h` vérifiée.

### Lot 12 · Durcissement & Ouverture Publique _(Mise en Prod Phase 3)_

- **Objectif** : Ouvrir **RADIO-ZERO** au public de façon fiable et sécurisée.
- **Livrables** :
  - Exposition via **`Cloudflare Tunnel`** (TLS, zéro port entrant exposé, protection DDoS), sauvegardes auto `pg_dump` quotidiennes sur disque externe, supervision `/health` + alertes.
- **Validation** : Accès public stable sur le domaine cible ; test coupure/reprise automatique validé.

### Lot 13 · Module Dépriorisé : `Prochain Effet` (Facultatif 30%)

- **Objectif** : Ajouter une touche générative non bloquante sur les morceaux compatibles.
- **Livrables** :
  - `backend/app/services/` : `algo_prochain_effet` (Zones Rouge/Ambre/Verte sur `tags_ref`, proba 30%, intervalle `[20%..80%]` de `B1`, `beats_confidence`, auto-désactivation sur `cpu_overload` ou Watchdog `T-5s`).
- **Validation** : Zéro effet en Zone Rouge ; aucun impact sur la stabilité de diffusion en cas de charge.

### Lot 14 · Modules Auxiliaires : `Live / Libre Antenne` & `YouTube RTMP`

- **Objectif** : Activer les flux événementiels et le miroir vidéo secondaire.
- **Livrables** :
  - `on_live_switch(IN/OUT)` sur Harbor `:8005/live` avec FX `DB_FX` + documentation/routage Libre Antenne (`Discord/Jitsi/Mumble` → Mixxx/OBS).
  - Activation du profil auxiliaire `--profile youtube` (`radio-ffmpeg-stream` RTMP) avec visuel fixe/dynamique léger.
- **Validation** : Prise d'antenne Live IN/OUT propre sans coupure ; flux miroir YouTube stable sur 2h.
