#!/usr/bin/env python3
"""
Script utilitaire CLI pour synchroniser et auditer la disponibilité des fichiers audio.
Vérifie la présence de chaque piste/jingle sur le stockage et met à jour PostgreSQL (is_available).
"""
import asyncio
import os
import sys

# Configuration du PYTHONPATH pour importer backend/app
BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BACKEND_DIR = os.path.join(BASE_DIR, "backend")
for path in [BASE_DIR, BACKEND_DIR]:
    if path not in sys.path:
        sys.path.insert(0, path)

from app.core.database import AsyncSessionLocal
from app.services.catalog_sync import sync_catalog_availability


async def main():
    print("=" * 70)
    print("📻 AUDIT & SYNCHRONISATION DE LA DISPONIBILITÉ DES SONS (STOCKAGE -> DB)")
    print("=" * 70)

    try:
        async with AsyncSessionLocal() as session:
            stats = await sync_catalog_availability(session)
            print("\n✔ Résultat de l'audit :")
            print(f"  • Musiques : {stats['tracks_available']}/{stats['tracks_total']} disponibles ({stats['tracks_missing']} manquantes)")
            print(f"  • Jingles  : {stats['jingles_available']}/{stats['jingles_total']} disponibles ({stats['jingles_missing']} manquants)")
            print("\nSynchronisation terminée avec succès.")
    except Exception as e:
        print(f"\n✖ Erreur lors de la synchronisation : {e}")
        sys.exit(1)


if __name__ == "__main__":
    asyncio.run(main())
