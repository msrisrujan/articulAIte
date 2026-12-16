"""Alembic environment. The database URL comes from app settings, not alembic.ini."""

from __future__ import annotations

from alembic import context

from app.db.models import Base
from app.db.session import make_engine
from app.settings import get_settings

config = context.config
target_metadata = Base.metadata


def _db_path() -> str:
    override = config.attributes.get("db_path") or config.get_main_option("articulaite_db_path")
    if override:
        return str(override)
    settings = get_settings()
    settings.ensure_dirs()
    return str(settings.db_path)


def run_migrations_offline() -> None:
    context.configure(
        url=f"sqlite:///{_db_path()}",
        target_metadata=target_metadata,
        literal_binds=True,
        render_as_batch=True,
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    engine = make_engine(_db_path())
    with engine.connect() as connection:
        context.configure(
            connection=connection, target_metadata=target_metadata, render_as_batch=True
        )
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
