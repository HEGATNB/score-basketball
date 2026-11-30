import os

from alembic import context
from sqlalchemy import create_engine, pool


def run_connection(connection):
    context.configure(connection=connection)
    with context.begin_transaction():
        context.run_migrations()


existing_connection = context.config.attributes.get("connection")
database_url = os.getenv("MIGRATION_DATABASE_URL") or os.getenv("DATABASE_URL")
if existing_connection is not None:
    run_connection(existing_connection)
elif not database_url:
    raise RuntimeError("Set MIGRATION_DATABASE_URL or DATABASE_URL for migrations")
elif context.is_offline_mode():
    context.configure(url=database_url, literal_binds=True, dialect_opts={"paramstyle": "named"})
    with context.begin_transaction():
        context.run_migrations()
else:
    engine = create_engine(database_url, poolclass=pool.NullPool)
    with engine.connect() as connection:
        run_connection(connection)
