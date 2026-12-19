import logging
from contextlib import asynccontextmanager
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from app.api.v1 import liquidsoap, radio, votes, websockets
from app.core.config import settings
from app.core.database import AsyncSessionLocal, engine, redis_client
from app.services.catalog_sync import sync_catalog_availability

logger = logging.getLogger("radio.main")


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Démarrage : audit de disponibilité des sons sur le stockage disque
    logger.info("[Startup] Démarrage de l'API RADIO - Lancement de l'audit du catalogue...")
    try:
        async with AsyncSessionLocal() as session:
            stats = await sync_catalog_availability(session)
            app.state.catalog_stats = stats
    except Exception as e:
        logger.error(f"[Startup] Impossible d'auditer le catalogue au démarrage : {e}")
        app.state.catalog_stats = {}

    yield

    # Arrêt propre des pools
    await engine.dispose()
    await redis_client.close()


app = FastAPI(
    title=settings.PROJECT_NAME,
    version="1.0.0",
    description="Backend asynchrone pour la gestion de l'automation et de l'interactivité RADIO",
    lifespan=lifespan,
)

# Configuration CORS pour autoriser le Frontend Web
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/health", tags=["Monitoring"])
async def health_check():
    """Vérification de l'état de santé du conteneur Backend et du catalogue."""
    return {
        "status": "ok",
        "environment": settings.ENVIRONMENT,
        "catalog": getattr(app.state, "catalog_stats", {}),
    }


@app.post("/api/v1/catalog/sync", tags=["Administration"])
async def trigger_catalog_sync():
    """Déclenche un ré-audit manuel de la présence physique des fichiers du catalogue."""
    async with AsyncSessionLocal() as session:
        stats = await sync_catalog_availability(session)
        app.state.catalog_stats = stats
        return {"status": "success", "synced": stats}


# Enregistrement des routeurs
app.include_router(liquidsoap.router, prefix=settings.API_V1_STR)
app.include_router(radio.router, prefix=settings.API_V1_STR)
app.include_router(votes.router, prefix=settings.API_V1_STR)
app.include_router(websockets.router)

