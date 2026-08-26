from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker, declarative_base
from app.core.config import DATABASE_URL

# Every service function opens its own short-lived session, and the database is a long
# way away (Supabase ap-northeast-2 — measured ~180 ms round trip from here). That makes
# *round trips per checkout* the thing that matters, not query speed: a real indexed
# parcel lookup takes 182 ms, which is one round trip and essentially free of server-side
# cost.
#
# `pool_pre_ping=True` issued a `SELECT 1` before every single checkout, so each query
# cost a ping plus the query plus SQLAlchemy's reset-on-return — three round trips,
# ~540 ms, for 182 ms of actual work. Dropped in favour of `pool_recycle`, which throws a
# connection away on age instead of paying to test every one. 280s sits under the usual
# idle timeout on the pooler, which is the staleness `pre_ping` was there to catch.
engine = create_engine(
    DATABASE_URL,
    pool_pre_ping=False,
    pool_recycle=280,
    pool_size=10,
    max_overflow=5,
)
SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)

Base = declarative_base()


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()