from app.database.base import Base
from app.database.session import engine

# Import models so SQLAlchemy registers them
from app.models import *  # noqa: F401,F403


def _create_missing_indexes(sync_conn):
    """
    create_all() only creates tables that do not exist yet. It does NOT add
    new indexes to tables that already exist (e.g. the deployed database).
    So we create every index declared on the models, skipping ones that
    already exist (checkfirst=True).
    """
    for table in Base.metadata.sorted_tables:
        for index in table.indexes:
            index.create(sync_conn, checkfirst=True)


async def init_database():
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
        await conn.run_sync(_create_missing_indexes)
