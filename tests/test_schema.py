"""The migrations and ``db/models.py`` must describe the same schema (ADR-056).

The ``<db>_test`` database of ``conftest`` is built by ``create_all``, so comparing
it to ``Base.metadata`` would compare the models to themselves. This suite builds
its own database, ``<db>_migrations``, with ``alembic upgrade head`` — the only
thing that can catch a migration drifting from the models.

The database is dropped and recreated at the start of every session, so an edited
migration cannot pass against a leftover already stamped at head. It is left
behind afterwards, so a failure can be inspected.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlalchemy import create_engine, text

from meshbowl.config import get_settings
from meshbowl.db import models  # noqa: F401  (import registers all tables)
from meshbowl.db.base import Base

PROJECT_ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture(scope="session")
def migrated_database_url() -> str:
    """Build ``<db>_migrations`` from the migrations and hand back its sync URL."""
    settings = get_settings()
    name = f"{settings.postgres_db}_migrations"
    admin_url = settings.sync_database_url.rsplit("/", 1)[0] + "/postgres"

    admin = create_engine(admin_url, isolation_level="AUTOCOMMIT")
    try:
        with admin.connect() as connection:
            connection.execute(text(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)'))
            connection.execute(text(f'CREATE DATABASE "{name}"'))
    except Exception as exc:  # pragma: no cover - environment, not behaviour
        pytest.skip(f"postgres unavailable ({type(exc).__name__}); run `docker compose up -d`")
    finally:
        admin.dispose()

    # A subprocess with POSTGRES_DB overridden, rather than a patched env.py:
    # settings read the environment, and alembic must stay the thing under test.
    result = subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "head"],
        cwd=PROJECT_ROOT,
        env={**os.environ, "POSTGRES_DB": name},
        capture_output=True,
        text=True,
    )
    if result.returncode != 0:
        pytest.fail(f"`alembic upgrade head` failed on {name}:\n{result.stdout}\n{result.stderr}")

    return settings.sync_database_url.rsplit("/", 1)[0] + f"/{name}"


def test_migrations_match_models(migrated_database_url: str) -> None:
    """Nothing autogenerate would write against a freshly migrated database."""
    engine = create_engine(migrated_database_url)
    try:
        with engine.connect() as connection:
            # compare_type mirrors env.py, so this sees exactly what `alembic check` sees.
            context = MigrationContext.configure(connection, opts={"compare_type": True})
            operations = compare_metadata(context, Base.metadata)
    finally:
        engine.dispose()

    detail = "\n".join(f"  {op!r}" for op in operations)
    assert not operations, f"migrations and db/models.py disagree:\n{detail}"
