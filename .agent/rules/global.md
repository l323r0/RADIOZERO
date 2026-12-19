# Architecture Technique - Projet RADIO

## 1. Composants de l'Infrastructure (Docker)

- **Conteneurisation** : `docker-compose.yml` unifié pour l'environnement de production (VPS Linux 4 vCores).
- **Images** : Utilisation exclusive des images officielles (notamment `savonet/liquidsoap` et `icecast2`).

## 2. Pipeline Audio et Vidéo (Streaming)

- **Moteur d'automation** : Script Liquidsoap utilisant obligatoirement `request.dynamic` pour interroger le backend Python.
- **Diffusion** : Icecast2 pour les flux web (Codec: Opus faible latence). FFmpeg intégré pour l'encodage et le push vidéo vers le RTMP/SRT de YouTube.

## 3. Backend & Data (Python Async)

- **Framework** : FastAPI (Asynchrone strict).
- **Communication** : API REST pour Liquidsoap + WebSockets pour le frontend en temps réel.
- **Persistance** : PostgreSQL (Bibliothèque musicale et métadonnées).
- **Cache/Tampon** : Redis pour le mécanisme d'ingestion massive des votes en direct (protection contre les verrous de base de données).

## 4. Script d'Ingestion Local

- **Outils** : Python local avec `ffmpeg-normalize` (normalisation audio), `essentia`/`aubio` (analyse BPM/détection de silence) et `mutagen` (injection de tags ID3).

## 5. Frontend

- **Contraintes** : Implémentation obligatoire d'un mécanisme de Debouncing sur les interactions utilisateurs (ex: curseurs de volume/effets) pour protéger l'API FastAPI des tempêtes de requêtes réseau.
