# RADIO-ZERO

Webradio libre, participative et algorithmique (**Liquidsoap**, **Icecast 2**, **FastAPI**, **PostgreSQL 16**, **Redis 7**, **FFmpeg**, **Vue 3**).

## Services Docker

| Service | Conteneur | Port | Rôle |
| :--- | :--- | :--- | :--- |
| **Icecast 2** | `radio-icecast` | `8000` | Flux audio `/live.opus` |
| **FastAPI** | `radio-backend` | `8080` | API, Arc `X=3`, matrice `M`, WS `/ws`, votes, créneaux |
| **Liquidsoap** | `radio-liquidsoap` | `8005` | Automation `request.dynamic` + Harbor Live `/live` |
| **Frontend** | `radio-frontend` | `3000` | UI Vue 3 (`MODE FULL / ÉCO`, `/admin`) via Nginx SPA |
| **PostgreSQL 16** | `radio-postgres` | interne | `tracks`, `jingles`, `fx`, `creneaux`, `tags_ref` (21 tags), `play_history` |
| **Redis 7** | `radio-redis` | interne | Piste active, votes session `HttpOnly`, rate-limiting, dissensus |
| **FFmpeg RTMP** | `radio-ffmpeg-stream` | interne | Profil optionnel `--profile youtube` (éteint par défaut) |

## Architecture clé

- **`backend/app/services/`** : `match_matrix.py` (`M[N,N]` `float32` en RAM, rafraîchie si le catalogue actif ou ses métadonnées changent), `arc_engine.py` (`Beam Search X=3`, Softmax Top-3), `transitions.py` (`2 mesures`, jingles `1/3`), `render_worker.py` (FFmpeg `T-15s` + Watchdog `T-5s`), `scoring.py` (pont Arc + garde-fou JIT + V1).
- **`backend/app/api/v1/`** : `liquidsoap.py` (`/next` réserve le prochain titre jusqu'à `/started` et signale les échecs HTTP au secours Liquidsoap; `/started` est idempotent et protège l'état actif des notifications reçues hors ordre), `master.py` (`/master/skip` commande Liquidsoap avec un FX facultatif, `/status`, trigger jingle), `votes.py` (cookie `radio_sid`, hash IP quotidien, `calc_dissensus`), `creneaux.py` (`Capability URL`, `calc_alpha`), `radio.py`, `websockets.py`.
- **`frontend/src/`** : `App.vue` (`MODE FULL / ÉCO`, drawers `HISTORIQUE` / `INFLUENCER`, 21 tags), `components/AdminConsole.vue` (`/admin`), `nginx.conf` (fallback SPA).
- **`ingestion/`** : `ingest.py`, `audio_processing.py` (`44.1 kHz`, `-18 LUFS / -1.5 dBTP`, extracteurs Essentia 4 mesures + jingles/FX), `tags_reference.py` (**21 tags** minuscules), `youtube_downloader.py`.
- **`scripts/init-db.sql`** : schéma complet prêt à repartir de zéro.

## Référentiel des 21 tags (`tags_ref`)

`afro`, `jazz`, `fusion`, `rock`, `freestyle`, `rap`, `g-funk`, `hyperpop`, `reggae`, `funk`, `disco`, `pop`, `dnb`, `breakbeat`, `house`, `techno`, `sample`, `typebeat`, `acoustic`, `drumless`, `fouronthefloor`

## Commandes essentielles

### Stack Docker
```bash
cp .env.example .env
docker compose up -d --build                 # Démarrer la stack (sans YouTube)
docker compose --profile youtube up -d       # Activer le miroir YouTube RTMP
docker compose down -v                       # Arrêter et repartir à zéro (BDD vierge)
docker compose ps                            # État des conteneurs
```

### URLs locales
- UI publique : `http://localhost:3000`
- Console Maître : `http://localhost:3000/admin` (header `X-Api-Token`)
- Santé API & `matrix_size` : `http://localhost:8080/health`
- Flux audio Opus : `http://localhost:8000/live.opus`

### Ingestion CLI
```bash
python ingestion/ingest.py --mode musique
python ingestion/ingest.py --mode jingle
python ingestion/ingest.py --mode fx
python ingestion/ingest.py -m musique -y "URL_PLAYLIST"
```

### Tests
```bash
python tests/smoke_test.py                   # Suite globale (140 vérifications)
```

### Fondus adaptatifs en bêta

Compose active par défaut un fondu entre deux musiques dont la durée est
calculée dynamiquement entre **1 s** et **2,5 s** à partir du niveau minimal
des deux bordures (`-35 dB → 2,5 s`, `-12 dB → 1 s`). Un niveau absent ou hors
de la plage de -50 à 0 dB utilise le repli à 2,5 s. Si la fenêtre disponible
est trop courte, les pistes restent séquentielles.

Pour chaque transition musicale, le type est choisi automatiquement selon ce
même niveau minimal : **volume pur** si une bordure est calme (`< -20 dB`) ou
non fiable, **croisement fréquentiel** (passe-bas sur A et passe-haut sur B)
si les deux bordures atteignent `-20 dB`. Les fréquences de coupure évoluent
pendant le fondu ; B retrouve son signal non filtré. Ces traitements ne
s'appliquent ni aux FX ni au secours.

Les FX ne sont plus déclenchés pendant la programmation normale ni manuellement.
Chaque skip tente de jouer un FX disponible ; s'il n'y en a pas, le skip reste
possible. Le FX reste un clip autonome et peut être différé après B si celui-ci
est déjà préparé. Le skip bêta peut réagir en retard ou raccourcir B pendant la
préparation. Le titre actif passe à B à son début dans le flux.

Pour garder les fondus de volume mais désactiver les filtres (redémarrage et
interruption du flux) :

```bash
FREQUENCY_TRANSITIONS=false docker compose up -d --no-deps liquidsoap
```

Pour revenir à l'enchaînement précédent (redémarrage et interruption du flux) :

```bash
ADAPTIVE_CROSSFADE=false docker compose up -d --no-deps liquidsoap
```

Le réglage reste actif dans le conteneur après redémarrage de la machine.
Pour conserver le choix lors d'un futur `docker compose up`, définir
`ADAPTIVE_CROSSFADE=false` ou `true` dans `.env`. Sans cette variable, Compose
active les fondus ; un lancement direct de `radio.liq` les laisse désactivés.
De même, `FREQUENCY_TRANSITIONS=false` ou `true` dans `.env` conserve le choix
des filtres lors d'un futur `docker compose up` ; Compose les active par défaut,
mais un lancement direct de `radio.liq` les désactive.
Les tests hors antenne utilisent l'image Docker locale `radio-liquidsoap` :

```bash
python -m unittest -v backend.tests.test_adaptive_crossfade
```

### Votes, anti-répétition et flux client en bêta

- `/api/v1/liquidsoap/next` exclut systématiquement le dernier titre renvoyé (`last_returned_track_id` dans Redis) et `crossfade_gate` se verrouille dès la requête puis se réinitialise au skip pour éviter toute diffusion consécutive identique.
- Dans **INFLUENCER**, les auditeurices peuvent sélectionner autant de tags qu'iels souhaitent et voter une seule fois `-1` ou `+1` sur l'énergie par morceau (verrouillé côté UI et backend en `HTTP 409`).
- Le lecteur web force une nouvelle connexion HTTP à la reprise (`?t=...`), relance le flux sur l'événement `online`, reconnecte le WebSocket automatiquement et synchronise `/now-playing`.

### Simulation statistique du prochain son

La simulation génère 100 titres par défaut avec le moteur Arc actuel, sans votes
ni créneaux. Elle lit le catalogue et les 15 derniers artistes dans une
transaction PostgreSQL en lecture seule, puis simule le temps et l'historique en
mémoire. Aucun titre n'est joué et aucune donnée de la radio n'est modifiée.

Depuis la racine du projet, avec PostgreSQL démarré :

```bash
mkdir -p stats-algorithm
docker compose run --rm --no-deps --user "$(id -u):$(id -g)" \
  -e PYTHONPATH=/app --entrypoint nice \
  -v "$PWD/scripts:/tools:ro" -v "$PWD/stats-algorithm:/results" \
  backend -n 10 python /tools/stats_on_current_algorithm.py --output-dir /results
```

Ouvrir `stats-algorithm/stats_on_current_algorithm.html` et non le modèle
`scripts/stats_report_template.html` ; le JSON associé
contient la programmation et les données complètes. Ajouter par exemple
`--count 500 --seed 42 --window 20` pour ajuster la simulation, ou `--overwrite`
pour remplacer les résultats existants. `--start 2026-01-01T00:00:00Z` fixe le
temps initial.

La première exécution enregistre aussi
`stats-algorithm/stats_on_current_algorithm_snapshot.json` : catalogue,
historique initial, heure de départ et disponibilité des fichiers sont figés.
Pour refaire une simulation à partir de cet instantané sans consulter la base
ni les fichiers audio :

```bash
docker compose run --rm --no-deps --user "$(id -u):$(id -g)" \
  -e PYTHONPATH=/app --entrypoint nice \
  -v "$PWD/scripts:/tools:ro" -v "$PWD/stats-algorithm:/results" \
  backend -n 10 python /tools/stats_on_current_algorithm.py --output-dir /results \
  --snapshot /results/stats_on_current_algorithm_snapshot.json --overwrite
```

Le résultat est reproductible avec le même instantané, les mêmes paramètres et
les mêmes versions du moteur et de ses dépendances. L'instantané contient des
métadonnées et chemins locaux : il reste ignoré par Git et ne doit pas être publié.

Les durées avancent sans jingles, FX, skips ou événements réels. Les tags
représentent les titres sélectionnés et ne démontrent pas à eux seuls la cause
de leur sélection ; un autre tag peut aussi figurer sur le même titre. Les
fichiers absents rencontrés sont écartés uniquement de la simulation.

Pour comparer plusieurs rapports de même longueur, générés depuis le même
instantané avec des graines distinctes dans des sous-dossiers `graine-*` :

```bash
python3 scripts/compare_algorithm_stats.py stats-algorithm/mon-lot
```

Le rapport `comparaison.html` contient une ligne par simulation et des tableaux
par tag ; `comparaison.json` contient les données correspondantes. La proportion
de candidats éligibles portant un tag est calculée à chaque choix, puis moyennée
en donnant le même poids à chaque choix. Elle utilise les filtres du niveau de
repli effectivement sélectionné, avant la vérification JIT des fichiers. Les
anciens rapports sans ces données doivent être régénérés depuis leur instantané.

Pour examiner les transitions du lot sans accès réseau ni lecture audio :

```bash
docker run --rm --network none --user "$(id -u):$(id -g)" \
  -e PYTHONPATH=/app:/tools --entrypoint python \
  -v "$PWD/scripts:/tools:ro" -v "$PWD/backend/app:/app/app:ro" \
  -v "$PWD/stats-algorithm:/results" radio-backend \
  /tools/analyze_transition_coherence.py /results/mon-lot
```

Le rapport `coherence-transitions.html` compare les scores du moteur, les écarts
de BPM et les tonalités répondant au seuil de fiabilité du moteur. Il indique
aussi les séquences répétées et propose des paires à écouter. Ces mesures sur
métadonnées ne remplacent pas une écoute ; pour une écoute à l'aveugle, mélanger
les paires et masquer leurs scores et groupes.

Pour tester un cap public fictif sur les mêmes graines de référence, remplacer
le nom du script dans cette commande par `analyze_public_direction.py`. Ce
scénario injecte directement dans le moteur 100 intentions `pop` avec énergie
3, puis 100 intentions `techno` avec énergie 3, puis 100 choix sans votes. Le
rapport `direction-public.html` compare ces phases à la référence sans votes ;
il ne teste ni l'API ni la consolidation des votes réels.

## Documentation
- Versions initiales conservées : [`docs/MANIFESTE.md`](docs/MANIFESTE.md), [`docs/ALGORITHMES.md`](docs/ALGORITHMES.md), [`docs/LOTS.md`](docs/LOTS.md)
- Versions actualisées : [`docs/MANIFESTE_v2.md`](docs/MANIFESTE_v2.md), [`docs/ALGORITHMES_v2.md`](docs/ALGORITHMES_v2.md), [`docs/LOTS_v2.md`](docs/LOTS_v2.md)
