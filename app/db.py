from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker
from . import config as C
from .models import Base

kw = {} if C.DB_URL.startswith("sqlite") else {"pool_size": 10, "max_overflow": 10, "pool_pre_ping": True}
if C.DB_CONNECT_ARGS:
    kw["connect_args"] = C.DB_CONNECT_ARGS
engine = create_async_engine(C.DB_URL, **kw)
SessionLocal = async_sessionmaker(engine, expire_on_commit=False)

async def init():
    async with engine.begin() as c:
        await c.run_sync(Base.metadata.create_all)

async def get_s():
    async with SessionLocal() as s:
        yield s
