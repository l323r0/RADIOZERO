from collections.abc import AsyncGenerator
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.orm import declarative_base
import redis.asyncio as aioredis
from app.core.config import settings

# Base déclarative SQLAlchemy
Base = declarative_base()

# Moteur asynchrone PostgreSQL
engine = create_async_engine(
    settings.SQLALCHEMY_DATABASE_URI,
    echo=(settings.ENVIRONMENT == "development"),
    pool_size=10,
    max_overflow=20,
    pool_pre_ping=True,
)

async_session_factory = async_sessionmaker(
    bind=engine,
    class_=AsyncSession,
    expire_on_commit=False,
)
AsyncSessionLocal = async_session_factory

# Client asynchrone Redis
redis_client = aioredis.from_url(
    settings.REDIS_URL,
    decode_responses=True,
)


async def get_db_session() -> AsyncGenerator[AsyncSession, None]:
    """Dépendance FastAPI pour obtenir une session de base de données."""
    async with async_session_factory() as session:
        try:
            yield session
        finally:
            await session.close()


async def get_redis():
    """Dépendance FastAPI pour obtenir le client Redis."""
    return redis_client

