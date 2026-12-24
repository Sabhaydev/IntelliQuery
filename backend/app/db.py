from functools import lru_cache

from sqlalchemy import Engine, create_engine

from .config import get_settings


@lru_cache
def get_engine(source: str = "app") -> Engine:
    """"app" is the local database. "connected" is the one named in MY_DATABASE_URL."""
    url = get_settings().database_url
    if source == "connected":
        from .own_data import connected_url
        url = connected_url()
    return create_engine(
        url,
        pool_size=4, max_overflow=4, pool_pre_ping=True, pool_timeout=5,
        connect_args={"connect_timeout": 3},
    )
