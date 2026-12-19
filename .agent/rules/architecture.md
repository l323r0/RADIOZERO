# Architecture Technique & Flux - Projet RADIO

## 1. Infrastructure & Conteneurisation (DevOps)

- **Environnement** : Serveur VPS Linux dédié (4 vCores, moyenne gamme).
- **Déploiement** : Architecture multi-conteneurs via un fichier `docker-compose.yml` unifié.
- **Images** : Utilisation stricte des images officielles éprouvées (`savonet/liquidsoap`, `postgres`, `redis`).
- **Réseau Inter-Conteneurs** : Isolation des flux dans un réseau Docker privé (`radio-network`). Seuls les ports de l'API FastAPI (Frontend/WebSockets), d'Icecast2 (Flux Opus) et de l'entrée Harbor de Liquidsoap (Flux Live) sont exposés vers l'extérieur via un reverse-proxy.

## 2. Pipeline Audio, Vidéo & Routage Live (Diffusion)

- **Moteur d'Automation** : Liquidsoap configuré obligatoirement via `request.dynamic`. Il interroge de manière asynchrone le backend Python 30 secondes avant la fin de la piste en cours (`T-30`).
- **Routage du Flux Live** : Implémentation d'une entrée `input.harbor` sécurisée dans Liquidsoap. Le switch vers le direct doit utiliser un opérateur `fallback` prioritaire :
  - Détection de flux Harbor -> Déclenchement FX "In" -> Bascule sur le flux Live (Coupure de l'automation).
  - Déconnexion du flux Harbor -> Déclenchement FX "Out" -> Retour transparent à l'automation `request.dynamic`.
- **Flux Web (Audio)** : Diffusion vers le serveur Icecast2 local, encodé nativement en format **Opus** pour garantir une latence minimale côté client.
- **Flux YouTube (Vidéo)** : Pipeline esclave via un processus `FFmpeg` persistant. FFmpeg capture le flux audio de Liquidsoap, y associe une ressource visuelle ultra-légère (image fixe ou spectre audio réactif) et pousse le tout en RTMP/SRT vers YouTube avec un profil d'encodage optimisé pour le CPU (`-preset ultrafast`).

## 3. Backend & Logique Algorithmique (Le Cerveau)

- **Framework** : FastAPI (Python) utilisant une architecture purement asynchrone (`async/await`) pour garantir des performances optimales sans bloquer la boucle d'événements lors des pics de requêtes.
- **Endpoints API** :
  - Un canal REST dédié et sécurisé pour répondre aux requêtes de pistes de Liquidsoap.
  - Un système de WebSockets pour diffuser les métadonnées en temps réel et l'état de la programmation au Frontend.
- **Algorithme de Scoring Stochastique (`T-30`)** :
  - Déclenché à 30 secondes de la fin du morceau.
  - Récupère la médiane ou les probabilités des votes du public accumulés dans Redis pour définir l'Énergie cible.
  - Calcule une matrice de scores sur la base de données (Critère Énergie public, Continuité BPM $\pm 10$, Cohérence Style, et Rareté avec un malus de -20 points si joué dans les 2 dernières heures).
  - Pour optimiser le CPU du VPS, l'algorithme doit d'abord pré-filtrer la base de données en SQL (`activ=true`, exclusion des pistes récentes) avant d'appliquer le scoring mathématique en Python.

## 4. Stratégie de Bases de Données & Ingestion

- **Persistance (PostgreSQL)** : Stockage relationnel de la bibliothèque musicale (morceaux exclusivement libres de droits), des jingles et des FX.
  - _Bibliothèque_ : Colonnes manuelles (`titre`, `artiste`, `style`, `bpm`, `nationalite`, `energie` [1-5], `annee`, `propose_par`) et automatiques (`path`, `duration`, `add_date`, `last_played_date`, `activ`).
  - _Jingles/FX_ : Tables dédiées indexant les fichiers MP3 enregistrés, incluant les types de déclencheurs et les valeurs cibles (ex: transition par tag, style, ou changement abrupt).
- **Gestion du Cache & Votes (Redis In-Memory)** :
  - Redis sert de tampon de haute performance pour absorber l'ingestion massive des votes en direct sans verrouiller PostgreSQL.
  - _Anti-DDoS & Bridage par IP_ : Restriction stricte côté serveur. Chaque adresse IP/Session dispose d'un emplacement unique de vote pour la chanson en cours (`vote:{track_id}:{user_ip}`). Un utilisateur ne peut modifier son vote qu'une seule fois par diffusion.
  - _Nettoyage de la RAM_ : Dès que Liquidsoap confirme le changement de piste, FastAPI applique un `FLUSH` ou une expiration rapide (`TTL`) sur les clés de vote du morceau précédent.

## 5. Frontend Interactif (Client Web)

- **Framework** : Vue.js ou React, conçu pour être ultra-léger (Vue minimale et détaillée).
- **Contrôle des Flux** : Lecture du flux Opus Icecast natif. L'UI s'anime côté client (glitchs, pulsations CSS, variations de couleurs) en réagissant aux métadonnées du flux audio via la Web Audio API.
- **Protection Réseau (Debouncing)** : Implémentation stricte d'un mécanisme de Debouncing (limitation de la fréquence d'envoi) sur le potentiomètre d'énergie utilisateur pour empêcher toute surcharge de requêtes HTTP vers FastAPI lors de la manipulation des curseurs.

## 6. Script d'Ingestion Local (Préparation CLI)

- **Environnement** : Script Python indépendant s'exécutant sur la machine locale du "Maître de radio".
- **Pipeline Audio** : Scan des fichiers sources (FLAC 16-bit/44.1kHz ou MP3 CBR 320kbps), calcul du BPM exact via `aubio` ou `essentia`, et normalisation sonore stricte à la norme EBU R128 (-23 LUFS) via `ffmpeg-normalize`.
- **Extraction & Injection** : Lecture automatique des tags ID3 (`mutagen`).
- **Validation DA (Prompt CLI)** : Une fois le traitement automatique terminé, le script lance un prompt interactif non bloquant (via `click` ou `inquirer`), joue une préécoute de 5 secondes aléatoires du morceau, et attend la saisie manuelle de l'Énergie (1-5) et du Style avant d'autoriser l'envoi en base.
