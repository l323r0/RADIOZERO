# RADIO-ZERO — Manifeste & Architecture Produit (V2)

Radio libre, participative et algorithmique diffusant **12h–00h** sur une saison de **2 mois**.  
_« La radio influencée par celles et ceux qui l'écoutent. »_

> **Cœur algorithmique** (_Prochain Son `Arc X=3`_, _Prochaine Transition_, _Prochain Jingle_, _Prochain Effet_, _Orchestrateur_) → voir **`ALGORITHMES_v2.md`**.

---

## 1. Bases de Données & Référentiel

**3 bases locales PostgreSQL** : `bibliotheque`, `jingles`, `fx` (+ table de référence `tags_ref`).

### `bibliotheque`

- **Formats audio** : `FLAC (16-bit / 44.1 kHz, Stéréo)` ou `MP3 CBR 320 kbps (44.1 kHz, Stéréo)`.
- **Colonnes manuelles** : `titre`, `artiste`, `style`, `BPM`, `scène (indé | établi | live)`, `energie (1..5)`, `nationalite`, `tags`, `annee`, `propose_par`.
- **Colonnes auto** : `path`, `duration`, `add_date`, `last_played_date`, `play_count`, `activ` + descripteurs audio Essentia (cf. §2).

### `jingles` & `fx`

- **`jingles`** : `id`, `nom`, `path`, `duration`, `type_declencheur (style, nationalité, année...)`, `valeur_cible`.
  - Enregistrés par le Maître auprès des auditeurices (extraits, voix, bruitages).
- **`fx`** : Base de sons/effets curée et fournie par le Maître selon les besoins d'antenne (`HARD_CUT_FX`, _Skip Maître_, transitions _Live IN/OUT_).
- **Analyse Essentia commune (`jingles` & `fx`)** : `key_camelot`, `spectral_centroid`, `duration`, `is_spoken` vs `has_music`.

### Liste brute des `Tags` (`tags_ref`)

> Liste unique plate (aucune sous-catégorie) :
> `afro`, `jazz`, `fusion`, `rock`, `freestyle`, `rap`, `G-funk`, `hyperpop`, `reggae`, `funk`, `disco`, `pop`, `dnb`, `breakbeat`, `house`, `techno`, `sample`, `typebeat`, `Acoustic`, `drumless`, `fouronthefloor`, `dub`

---

## 2. Protocoles d'Ajout & Pipeline d'Ingestion

### Protocoles d'alimentation

- **Propositions publiques** : boîte à idées en ligne (d'abord formulaire texte simple, puis formulaire avec tags revu par les paires), **sans upload direct en base**.
- **Validation & Ingestion Maître exclusive** : écoute, vérification de conformité à la DA et exécution manuelle du pipeline CLI par le Maître.

### Pipeline d'Ingestion CLI (Python + FFmpeg + Essentia + Mutagen)

1. **Initialisation & Synchro** :
   - Connexion PostgreSQL + chargement en RAM de `tags_ref`.
   - Vérification/création du dossier `/quarantine`.
2. **Standardisation Audio (`FFmpeg`)** :
   - Downmixing / rééchantillonnage forcé : **Stéréo (2 canaux) / 44.1 kHz**.
   - Troncage silences absolus (`< -50 dB`) début/fin via `silenceremove`.
   - Normalisation EBU R128 à **`-18 LUFS / -1.5 dBTP`** via `ffmpeg-normalize`.
3. **Extraction Automatique (`mutagen` + `Essentia`)** :
   - ID3 (`titre`, `artiste`, `annee`) via `mutagen`.
   - Globaux Essentia : `bpm`, `ticks` (`RhythmExtractor2013`), `beats_confidence`, `key_camelot` + `key_strength` (`KeyExtractor`), `danceability`, `dynamic_complexity`, `dissonance`.
   - Bornes Essentia (fenêtre **4 mesures** adaptée au BPM + sonde 3s) : `rms_edge_in/out`, `onset_rate_in/out`, `centroid_in`, `centroid_out` + `outro_cue_sec` (mesurés juste avant chute durable `< -24 dBFS` via `FadeDetection`), `intro_calme` (booléen autorisant voice-over/ducking).
   - _Gestion d'erreur_ : fichier corrompu/illisible déplacé vers `/quarantine` et ignoré.
4. **Qualification Humaine (Audition)** :
   - Lecture auto de `5s` à `33%` de la durée (`ffplay -nodisp -autoexit`).
   - Saisie CLI Maître : `energie (1..5)`, `nationalite`, `scène`, `tags` (rejet temps réel si absent de `tags_ref`), `propose_par`.
5. **Validation & Opération Atomique** :
   - Tableau récapitulatif CLI → validation `(O/n)`.
   - `Oui` → déplacement vers `/bibliotheque` + `INSERT INTO` PostgreSQL + mise à jour matrice `M[N, N]` en RAM (cf. `ALGORITHMES.md`).
   - `Non` → purge des fichiers temporaires.

---

## 3. Utilisateurs, Influence & Modération

### A. Public (Écoute + Votes Potard Énergie & Tags) → Zéro compte

- **Identification anonyme** : cookie de session `HttpOnly` signé (`UUID` aléatoire, sans nom ni email).
- **Anti-DDoS / Spam** : limitation en RAM/Redis sur empreinte IP hashée (sel rotatif quotidien, non-traçable) + _debouncing_ strict sur les curseurs front-end.
- **Règle de vote** : `1 vote d'énergie (-1 ou +1, relatif au titre actif) + tags illimités modifiables`, **actifs pendant 10 minutes (`600 s`) par session** (indépendants du changement de morceau, réinitialisés automatiquement à expiration).
- **Traitement algorithmique** : ingestion temps réel dans Redis, pris en compte lors du tirage `/next` (cf. `ALGORITHMES_v2.md`).

### B. Contributeur·ices (Créneau, Proposition, Jingle) → Lien Secret Unique (`Capability URL`)

- Saisie sans mot de passe ni mail : `pseudo public` (crédit), `raison`, `tags` (+ champ optionnel libre `Contact : Mastodon / Signal / Mail`, zéro SMTP).
- Retourne une URL secrète unique (`0radi0.org/res/k9f2x7...`) + bouton copier + sauvegarde `localStorage`.
- Sert de clé pour **check-in** ou **annulation**.

### C. Maître (Back-office & Console Live)

- Ingestion manuelle exclusive, validation DA.
- **Skip** (`T-0` avec tentative de FX disponible) ; déclenchements manuels de FX/jingles désactivés en bêta.

---

## 4. Créneau Dédié, Live & Libre Antenne

### Créneau Dédié

- **Quotas & Contrôle stock** : `1 réservation max / semaine`, durée max `2h`. Vérification temps réel du stock compatible en base à la saisie (blocage si titres insuffisants sans répétition : _« Stock insuffisant pour 2h — ajoutez au moins 2 tags ou passez à 1h »_).
- **Équilibre** : biais `70% créneau / 30% votes public` (`alpha = 0.7`).
- **Check-in & Couture temporelle** : fenêtre de check-in ouverte de **`T-60 min` à `T-0`** via le _Lien Secret_. Dès validation du check-in, `alpha` s'active progressivement et proportionnellement au temps restant (cf. `ALGORITHMES.md`).
- **Options & UI** : mémo vocal d'intro optionnel ; bandeau UI `Créneau dédié · [Raison] · Focus : [Tags]`.

### Live (Concerts / Événements)

- Intervenant externe prévu et autorisé envoyant un flux audio direct vers le serveur.
- Bascule avec transition FX `IN` / `OUT` (cf. _Orchestrateur_ dans `ALGORITHMES.md`).

### Libre Antenne

- `1 créneau / semaine` (dimanche matin).
- Salon `Discord`, `Jitsi` ou `Mumble` (room d'attente, zéro installation côté site) routé vers l'entrée Live (`Mixxx / OBS / Loopback`).

---

## 5. Diffusion & Interface Web (`Vue.js`)

### Plages Horaires & Flux

- **12h–00h (Antenne Live)** : flux web **Opus** (faible latence via Icecast2) + flux vidéo **FFmpeg** vers YouTube Live. Bouton Play/Pause affichant `Connexion...` pendant le chargement.
- **00h–12h (Veille)** : tableau de bord statique léger affichant le **« bilan métabolique »** de la veille + **compte à rebours de saison** (limite 2 mois).

### Modes d'Affichage

- **Esthétique (Style Suisse / International Typographic Style)** : palette stricte à 3 couleurs optimisée 2700 K (`#000000` fond noir, `#F4E4C1` blanc chaud, `#E02418` rouge signal), fontes systèmes sans chargement réseau, angles droits sans arrondi et zéro emoji (`SKIP`, `LECTURE`, `PAUSE / EN DIRECT`).
- **MODE FULL** : interface complète alignée à gauche sur grille orthogonale (barre haute avec `ECO`, `SKIP`, `MENU` ; bandeau `Créneau dédié` si actif ; zone centrale `clamp()` ; 3 tags en ligne typographique ; crédit `"PROPOSE PAR (Nom)"` uniquement si contributeur distinct ; **`TRAJECTOIRE : …`** issue d'Arc `X=3` et **`VOTE : tag xN · +1 xN`** si des votes sont actifs ; drawers `HISTORIQUE` et `INFLUENCER`).
  - **Drawer `INFLUENCER`** : contrôle minimaliste **Énergie (`-1` / `+1`, verrouillé 10 min)** + **tags illimités modifiables** (8 prioritaires par défaut + `+ TOUS LES TAGS`, expiration 10 min).
- **MODE ECO** : mode minimal sans drawers ni effets lourds (switch `ECO` en haut à droite).

```text
MODE FULL                                       MODE ECO
+-----------------------------------------+     +-----------------------------------------+
| RADIO-ZERO           [ECO] [SKIP] [MENU]|     | RADIO-ZERO                [FULL] [SKIP] |
|-----------------------------------------|     |-----------------------------------------|
| TITRE DU MORCEAU                        |     | TITRE DU MORCEAU                        |
| Nom de l'artiste                        |     | Nom de l'artiste                        |
| TAG 1 · TAG 2 · TAG 3                   |     | TAG 1 · TAG 2 · TAG 3                   |
| PROPOSE PAR (NOM) (si contributeur)     |     | PROPOSE PAR (NOM) (si contributeur)     |
| | TRAJECTOIRE : tag1 · tag2 · tag3      |     | | TRAJECTOIRE : tag1 · tag2 · tag3      |
| | VOTE : disco x3 · funk · +1           |     | | VOTE : disco x3 · funk · +1           |
| [ LECTURE ]                             |     | [ LECTURE ]                             |
|-----------------------------------------|     |-----------------------------------------|
| HISTORIQUE       | INFLUENCER           |     |                                         |
+-----------------------------------------+     +-----------------------------------------+
```

### Effets Visuels Front-End (Client-side — 0 charge serveur)

Connexion du flux audio reçu à la **Web Audio API** + shaders **WebGL** (et repli CSS léger) :

- `BPM` → variation de luminosité `±2 à 3 %`.
- `Bass impact` → légère augmentation temporaire de saturation.
- `Énergie moyenne` → position dans le gradient rouge-bleu.
- `Transition musicale` → _datamosh_ ou FX visuel réactif.

---

## 6. Architecture Technique & Hébergement

### Stack Applicative (Conteneurisée `docker-compose.yml`)

- **Audio Engine** : `savonet/liquidsoap` (`request.dynamic`) + `Icecast2` (Opus faible latence) + `FFmpeg` (flux vidéo YouTube + pré-rendu transitions).
- **Backend ("Cerveau")** : Python asynchrone **`FastAPI`** (scoring, matrice `M` en RAM, endpoints HTTP Liquidsoap, WebSockets UI).
- **Bases** : **`PostgreSQL`** (persistance catalogue/tags/jingles/fx) + **`Redis`** (tampon votes temps réel, dette minorités, rate-limiting).
- **Frontend** : **`Vue.js`** + **Web Audio API** + **WebGL** (debouncing strict des curseurs).
- **Ingestion locale** : Python (`ffmpeg-normalize`, `Essentia`, `mutagen`).

### Trajectoire d'Hébergement (Évolutive)

| Phase          | Infrastructure                                                                 | Accès & Réseau                                                |
| :------------- | :----------------------------------------------------------------------------- | :------------------------------------------------------------ |
| **Bêta**       | `Raspberry Pi` dédiée (1 seul auditeur : Maître)                               | VPN privé (`Tailscale`)                                       |
| **Bêta 2.0**   | Raspberry Pi → puis migration Dell OptiPlex 7060 Micro (fin Bêta 2.0 / Lot 10) | `Tailscale Funnel` (HTTPS port `3000` same-origin, porte mot de passe) |
| **Production** | `Dell OptiPlex 7060 Micro` (cible) **ou** `VPS Linux (4 vCores)`               | Accès public via `Cloudflare Tunnel` (gratuit) + YouTube Live |
