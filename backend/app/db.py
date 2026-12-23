from functools import lru_cache

from sqlalchemy import Engine, create_engine

from .config import get_settings


@lru_cache
def get_engine() -> Engine:
    return create_engine(
        get_settings().database_url,
        pool_size=4, max_overflow=4, pool_pre_ping=True, pool_timeout=5,
        connect_args={"connect_timeout": 3},
    )
