import logging
from contextlib import asynccontextmanager
from fastapi import FastAPI, Header, HTTPException, status
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import select, text
from app.api.v1 import creneaux, liquidsoap, master, radio, votes, websockets
from app.core.config import settings
from app.core.database import AsyncSessionLocal, engine, redis_client
from app.models.track import Track, TrackSuggestion
from app.services.catalog_sync import sync_catalog_availability
from app.services.match_matrix import match_matrix

logger = logging.getLogger("radio.main")


async def _rebuild_match_matrix(session) -> int:
    """Charge toutes les pistes actives & disponibles et reconstruit la matrice M[N, N]."""
    res = await session.execute(
        select(Track).where(Track.activ == True, Track.is_available == True)
    )
    tracks = res.scalars().all()
    match_matrix.build(tracks)
    return match_matrix.size


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Démarrage : audit de disponibilité des sons + construction matrice M[N, N]
    logger.info("[Startup] Démarrage de l'API RADIO - Audit du catalogue et matrice M[N, N]...")
    try:
        async with engine.begin() as conn:
            await conn.run_sync(lambda sync_conn: TrackSuggestion.__table__.create(sync_conn, checkfirst=True))
            await conn.execute(text("ALTER TABLE tracks ADD COLUMN IF NOT EXISTS intro_cue_sec DOUBLE PRECISION"))
        async with AsyncSessionLocal() as session:
            stats = await sync_catalog_availability(session)
            app.state.catalog_stats = stats
            size = await _rebuild_match_matrix(session)
            logger.info(f"[Startup] Matrice M[{size}, {size}] chargée en RAM.")
    except Exception as e:
        logger.error(f"[Startup] Impossible d'initialiser le catalogue/matrice au démarrage : {e}")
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

# Configuration CORS restreinte aux origines autorisées
_cors_origins = [o.strip() for o in settings.CORS_ORIGINS.split(",") if o.strip()]
app.add_middleware(
    CORSMiddleware,
    allow_origins=_cors_origins,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["*"],
)


@app.get("/health", tags=["Monitoring"])
async def health_check():
    """Vérification de l'état de santé du conteneur Backend et du catalogue."""
    return {
        "status": "ok",
        "environment": settings.ENVIRONMENT,
        "catalog": getattr(app.state, "catalog_stats", {}),
        "matrix_size": match_matrix.size,
    }


@app.post("/api/v1/catalog/sync", tags=["Administration"])
async def trigger_catalog_sync(x_api_token: str | None = Header(None)):
    """Ré-audite la présence des fichiers et reconstruit la matrice M[N, N] en RAM."""
    if settings.LIQUIDSOAP_API_TOKEN and x_api_token != settings.LIQUIDSOAP_API_TOKEN:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Token Maître (X-Api-Token) invalide.",
        )
    async with AsyncSessionLocal() as session:
        stats = await sync_catalog_availability(session)
        app.state.catalog_stats = stats
        size = await _rebuild_match_matrix(session)
        logger.info(f"[Catalog Sync] Catalogue synchronisé et matrice M[{size}, {size}] reconstruite.")
        return {"status": "success", "synced": stats, "matrix_size": size}


# Enregistrement des routeurs
app.include_router(liquidsoap.router, prefix=settings.API_V1_STR)
app.include_router(creneaux.router, prefix=settings.API_V1_STR)
app.include_router(master.router, prefix=settings.API_V1_STR)
app.include_router(radio.router, prefix=settings.API_V1_STR)
app.include_router(votes.router, prefix=settings.API_V1_STR)
app.include_router(websockets.router)