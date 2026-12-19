"""
Script d'insertion et réinitialisation de la base de données (Lot 0).
Peut être exécuté depuis l'hôte ou à l'intérieur du conteneur Backend :
`python scripts/seed_database.py`
"""
import asyncio
import os
import sys

# Ajout du dossier backend au PYTHONPATH
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "backend"))

from app.core.database import async_session_factory, engine
from app.models.track import FX, Jingle, Track
from sqlalchemy import select


SEED_TRACKS = [
    {
        "titre": "Alpha Pulse",
        "artiste": "CyberLab",
        "style": "Electro",
        "bpm": 124.0,
        "nationalite": "France",
        "energie": 4,
        "annee": 2026,
        "propose_par": "Maitre",
        "path": "/media/music/track_01_electro_124bpm.mp3",
        "duration": 15.0,
        "activ": True,
    },
    {
        "titre": "Neon Driver",
        "artiste": "CyberLab",
        "style": "Electro",
        "bpm": 128.0,
        "nationalite": "France",
        "energie": 4,
        "annee": 2026,
        "propose_par": "Maitre",
        "path": "/media/music/track_02_electro_128bpm.mp3",
        "duration": 15.0,
        "activ": True,
    },
    {
        "titre": "Retro Sunset",
        "artiste": "Kavinsky Fan",
        "style": "Synthwave",
        "bpm": 120.0,
        "nationalite": "USA",
        "energie": 3,
        "annee": 2025,
        "propose_par": "Maitre",
        "path": "/media/music/track_03_synthwave_120bpm.mp3",
        "duration": 15.0,
        "activ": True,
    },
    {
        "titre": "Deep Space",
        "artiste": "Cosmo",
        "style": "Ambient",
        "bpm": 90.0,
        "nationalite": "Japan",
        "energie": 1,
        "annee": 2024,
        "propose_par": "Auditeur",
        "path": "/media/music/track_04_ambient_90bpm.mp3",
        "duration": 20.0,
        "activ": True,
    },
    {
        "titre": "Midnight Drive",
        "artiste": "Outrun",
        "style": "Synthwave",
        "bpm": 122.0,
        "nationalite": "Germany",
        "energie": 3,
        "annee": 2026,
        "propose_par": "Maitre",
        "path": "/media/music/track_05_synthwave_122bpm.mp3",
        "duration": 15.0,
        "activ": True,
    },
]

SEED_JINGLES = [
    {
        "titre": "Emergency Jingle",
        "path": "/media/jingles/emergency.mp3",
        "duration": 5.0,
        "trigger_type": "emergency",
        "target_value": "emergency",
        "activ": True,
    }
]

SEED_FX = [
    {
        "name": "in_live",
        "path": "/media/fx/in_live.mp3",
        "duration": 2.0,
        "event_type": "harbor_in",
    },
    {
        "name": "out_live",
        "path": "/media/fx/out_live.mp3",
        "duration": 2.0,
        "event_type": "harbor_out",
    },
]


async def seed():
    print("=" * 65)
    print("PROJET RADIO - SEED DE LA BASE DE DONNÉES (LOT 0)")
    print("=" * 65)

    async with async_session_factory() as session:
        # 1. Insertion des Pistes
        for data in SEED_TRACKS:
            res = await session.execute(select(Track).where(Track.path == data["path"]))
            existing = res.scalars().first()
            if not existing:
                track = Track(**data)
                session.add(track)
                print(f"[+] Morceau ajouté : {data['titre']} ({data['style']}, {data['bpm']} BPM)")
            else:
                print(f"[i] Morceau déjà présent : {data['titre']}")

        # 2. Insertion des Jingles
        for data in SEED_JINGLES:
            res = await session.execute(select(Jingle).where(Jingle.path == data["path"]))
            existing = res.scalars().first()
            if not existing:
                jingle = Jingle(**data)
                session.add(jingle)
                print(f"[+] Jingle ajouté : {data['titre']}")

        # 3. Insertion des FX
        for data in SEED_FX:
            res = await session.execute(select(FX).where(FX.name == data["name"]))
            existing = res.scalars().first()
            if not existing:
                fx = FX(**data)
                session.add(fx)
                print(f"[+] FX ajouté : {data['name']}")

        await session.commit()
    await engine.dispose()
    print("\n[SUCCÈS] Base de données synchronisée avec succès.")


if __name__ == "__main__":
    asyncio.run(seed())

