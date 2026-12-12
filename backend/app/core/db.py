from collections.abc import AsyncIterator

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.orm import DeclarativeBase

from app.core.config import get_settings


class Base(DeclarativeBase):
    pass


# MySQL 8 caching_sha2_password needs public key retrieval on a first (non-TLS) login;
# fine for local docker. Over an untrusted network, use TLS instead.
# Sessions are forced to UTC so server-side now() (TimestampMixin) is always stored as UTC.
ENGINE_CONNECT_ARGS = {"allow_public_key_retrieval": True, "init_command": "SET time_zone = '+00:00'"}

engine = create_async_engine(get_settings().database_url, pool_pre_ping=True, connect_args=ENGINE_CONNECT_ARGS)
SessionLocal = async_sessionmaker(engine, expire_on_commit=False)


async def get_db() -> AsyncIterator[AsyncSession]:
    async with SessionLocal() as session:
        yield session
