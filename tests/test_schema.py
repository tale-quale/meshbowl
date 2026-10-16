"""The migrations and ``db/models.py`` must describe the same schema (ADR-056).

The ``<db>_test`` database of ``conftest`` is built by ``create_all``, so comparing
it to ``Base.metadata`` would compare the models to themselves. This suite builds
its own database, ``<db>_migrations``, with ``alembic upgrade head`` — the only
thing that can catch a migration drifting from the models.

The database is dropped and recreated at the start of every session, so an edited
migration cannot pass against a leftover already stamped at head. It is left
behind afterwards, so a failure can be inspected.

A migration that deletes rows gets a database of its own, ``<db>_migration_0008``,
stopped one revision early and filled by hand: ``compare_metadata`` sees tables and
columns, never a row and never a check constraint.

Migration ``0012`` gets two more, ``<db>_migration_0012`` and
``<db>_migration_0012_guard``: its downgrade and its guard are steps that
``upgrade head`` never takes. Migration ``0013`` gets two of the same kind,
``<db>_migration_0013`` and ``<db>_migration_0013_guard``, and so does ``0014``.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlalchemy import Connection, create_engine, text
from sqlalchemy.exc import IntegrityError

from meshbowl.config import get_settings
from meshbowl.db import models  # noqa: F401  (import registers all tables)
from meshbowl.db.base import Base

PROJECT_ROOT = Path(__file__).resolve().parent.parent


def _sync_url(name: str) -> str:
    return get_settings().sync_database_url.rsplit("/", 1)[0] + f"/{name}"


def _fresh_database(name: str) -> None:
    """Drop and recreate one database, or skip when postgres is not there."""
    admin = create_engine(_sync_url("postgres"), isolation_level="AUTOCOMMIT")
    try:
        with admin.connect() as connection:
            connection.execute(text(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)'))
            connection.execute(text(f'CREATE DATABASE "{name}"'))
    except Exception as exc:  # pragma: no cover - environment, not behaviour
        pytest.skip(f"postgres unavailable ({type(exc).__name__}); run `docker compose up -d`")
    finally:
        admin.dispose()


def _run_alembic(name: str, *args: str) -> subprocess.CompletedProcess[str]:
    # A subprocess with POSTGRES_DB overridden, rather than a patched env.py:
    # settings read the environment, and alembic must stay the thing under test.
    return subprocess.run(
        [sys.executable, "-m", "alembic", *args],
        cwd=PROJECT_ROOT,
        env={**os.environ, "POSTGRES_DB": name},
        capture_output=True,
        text=True,
    )


def _alembic(name: str, *args: str) -> None:
    result = _run_alembic(name, *args)
    if result.returncode != 0:
        command = " ".join(args)
        pytest.fail(f"`alembic {command}` failed on {name}:\n{result.stdout}\n{result.stderr}")


@pytest.fixture(scope="session")
def migrated_database_url() -> str:
    """Build ``<db>_migrations`` from the migrations and hand back its sync URL."""
    name = f"{get_settings().postgres_db}_migrations"
    _fresh_database(name)
    _alembic(name, "upgrade", "head")
    return _sync_url(name)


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


# ------------------------------------------------------------------- migration 0008

#: One row in every table that hangs on an axis, for an axis that goes (``domain``) and
#: for one that stays (``event_type``). ``industry`` gets a value and an item assignment.
#: The proposal of ``event_type`` points at a value of ``domain`` as its nearest value.
#: The ids are written by hand, so the sequence of ``facets`` is moved past them: the
#: downgrade inserts into that table.
_OLD_AXIS_ROWS = """
INSERT INTO facets (id, key, label_ru, is_multi, is_required, max_values) VALUES
    (1, 'domain', 'Область', true, true, 3),
    (2, 'industry', 'Отрасль применения', true, false, 2),
    (3, 'event_type', 'Тип события', false, true, NULL);
SELECT setval('facets_id_seq', 3);
INSERT INTO facet_values (id, facet_id, slug, label_ru, is_active) VALUES
    (1, 1, 'ai', 'ИИ', true),
    (2, 2, 'medicine', 'Медицина', true),
    (3, 3, 'release', 'Релиз или запуск', true);
INSERT INTO tag_aliases (facet_id, alias, facet_value_id) VALUES
    (1, 'ии', 1),
    (3, 'запуск', 3);
INSERT INTO channels
    (id, username, lang, subscribers_is_rounded, role, role_source, is_active, crawl_priority)
    VALUES (1, 'kod_ru', 'ru', false, 'news', 'auto', true, 0);
INSERT INTO posts
    (id, channel_id, msg_id, url, published_at, first_seen_at, text_len, has_media,
     is_forward, is_ad, source_adapter, parser_version)
    VALUES (1, 1, 1, 'https://t.me/kod_ru/1', now(), now(), 10, false, false, false, 'tme', 1);
INSERT INTO news (id, post_id, idx, canonical_sentence, lang, content_sha256, created_at)
    VALUES (1, 1, 0, 'Вышла модель.', 'ru', 'sha', now());
INSERT INTO news_facets (news_id, facet_value_id, confidence, source) VALUES
    (1, 1, 0.9, 'llm'),
    (1, 2, 0.9, 'llm'),
    (1, 3, 0.9, 'llm');
INSERT INTO tag_candidates
    (id, facet_id, proposed_slug, item_count, channel_count, first_seen_at, last_seen_at,
     status, nearest_value_id)
    VALUES
    (1, 1, 'entertainment', 1, 1, now(), now(), 'pending', NULL),
    (2, 3, 'rumour', 1, 1, now(), now(), 'pending', 1);
INSERT INTO tag_candidate_items (candidate_id, news_id) VALUES (1, 1), (2, 1);
"""

#: Every table that holds rows of an axis, with the statement that counts them per axis.
_ROWS_PER_AXIS = {
    "facets": "SELECT key, count(*) FROM facets GROUP BY key",
    "facet_values": (
        "SELECT f.key, count(*) FROM facet_values v JOIN facets f ON f.id = v.facet_id"
        " GROUP BY f.key"
    ),
    "tag_aliases": (
        "SELECT f.key, count(*) FROM tag_aliases a JOIN facets f ON f.id = a.facet_id"
        " GROUP BY f.key"
    ),
    "news_facets": (
        "SELECT f.key, count(*) FROM news_facets nf"
        " JOIN facet_values v ON v.id = nf.facet_value_id"
        " JOIN facets f ON f.id = v.facet_id GROUP BY f.key"
    ),
    "tag_candidates": (
        "SELECT f.key, count(*) FROM tag_candidates c JOIN facets f ON f.id = c.facet_id"
        " GROUP BY f.key"
    ),
    "tag_candidate_items": (
        "SELECT f.key, count(*) FROM tag_candidate_items i"
        " JOIN tag_candidates c ON c.id = i.candidate_id"
        " JOIN facets f ON f.id = c.facet_id GROUP BY f.key"
    ),
}

#: What is left of the rows above when only ``event_type`` has any.
_EVENT_TYPE_ONLY = {table: {"event_type": 1} for table in _ROWS_PER_AXIS}


def _rows_per_axis(connection: Connection) -> dict[str, dict[str, int]]:
    return {
        table: {key: count for key, count in connection.execute(text(statement))}
        for table, statement in _ROWS_PER_AXIS.items()
    }


def test_migration_0008_deletes_the_old_axes_and_the_downgrade_brings_them_back_empty() -> None:
    """ADR-131: the two axes go with everything that hangs on them, and nothing else goes."""
    name = f"{get_settings().postgres_db}_migration_0008"
    _fresh_database(name)
    _alembic(name, "upgrade", "0007")

    engine = create_engine(_sync_url(name))
    try:
        with engine.begin() as connection:
            connection.execute(text(_OLD_AXIS_ROWS))

        _alembic(name, "upgrade", "0008")

        with engine.connect() as connection:
            assert _rows_per_axis(connection) == _EVENT_TYPE_ONLY
            # The item stays, and so does the proposal that pointed at a deleted value:
            # it loses the pointer, not the row.
            assert connection.execute(text("SELECT count(*) FROM news")).scalar_one() == 1
            nearest = connection.execute(text("SELECT nearest_value_id FROM tag_candidates"))
            assert nearest.scalar_one() is None
            with pytest.raises(IntegrityError, match="ck_facets_key"):
                connection.execute(
                    text(
                        "INSERT INTO facets (key, label_ru, is_multi, is_required)"
                        " VALUES ('domain', 'Область', true, true)"
                    )
                )

        _alembic(name, "downgrade", "0007")

        with engine.connect() as connection:
            axes = connection.execute(
                text(
                    "SELECT key, label_ru, is_multi, is_required, max_values FROM facets"
                    " WHERE key IN ('domain', 'industry') ORDER BY key"
                )
            )
            assert [tuple(row) for row in axes] == [
                ("domain", "Область", True, True, 3),
                ("industry", "Отрасль применения", True, False, 2),
            ]
            # Empty: the downgrade restores the two axis rows and nothing below them.
            assert _rows_per_axis(connection) == _EVENT_TYPE_ONLY | {
                "facets": {"domain": 1, "industry": 1, "event_type": 1}
            }
    finally:
        engine.dispose()


# ------------------------------------------------------------------- migration 0012

_ER_COLUMNS = {"er_median_30d", "er_mad_30d"}

#: One channel with one day of stats, and a value in the first of the two columns.
_ONE_BASELINE_ROW = """
INSERT INTO channels
    (id, username, lang, subscribers_is_rounded, role, role_source, is_active, crawl_priority)
    VALUES (1, 'kod_ru', 'ru', false, 'news', 'auto', true, 0);
INSERT INTO channel_stats
    (channel_id, day, posts, forwards, media_only_posts, ad_posts, news_items,
     empty_canonicalizations, self_mention_items, er_median_30d)
    VALUES (1, '2026-09-28', 9, 0, 0, 0, 7, 0, 0, 0.021);
"""


def _er_columns(connection: Connection) -> dict[str, str]:
    """The two ER columns that ``channel_stats`` has, each with its ``is_nullable``."""
    rows = connection.execute(
        text(
            "SELECT column_name, is_nullable FROM information_schema.columns"
            " WHERE table_schema = 'public' AND table_name = 'channel_stats'"
            " AND column_name = ANY(:names)"
        ),
        {"names": sorted(_ER_COLUMNS)},
    )
    return {name: nullable for name, nullable in rows}


def test_migration_0012_drops_the_er_columns_and_the_downgrade_brings_them_back() -> None:
    """ADR-163: both columns go, and a downgrade adds both again, nullable."""
    name = f"{get_settings().postgres_db}_migration_0012"
    _fresh_database(name)
    _alembic(name, "upgrade", "0012")

    engine = create_engine(_sync_url(name))
    try:
        with engine.connect() as connection:
            assert _er_columns(connection) == {}

        _alembic(name, "downgrade", "0011")

        with engine.connect() as connection:
            assert _er_columns(connection) == dict.fromkeys(_ER_COLUMNS, "YES")
    finally:
        engine.dispose()


def test_migration_0012_drops_nothing_when_a_row_has_a_baseline() -> None:
    """ADR-163: the guard is inside the upgrade, so one stored value stops it."""
    name = f"{get_settings().postgres_db}_migration_0012_guard"
    _fresh_database(name)
    _alembic(name, "upgrade", "0011")

    engine = create_engine(_sync_url(name))
    try:
        with engine.begin() as connection:
            connection.execute(text(_ONE_BASELINE_ROW))

        result = _run_alembic(name, "upgrade", "0012")

        assert result.returncode != 0
        # One line, and no traceback next to it.
        output = result.stdout + result.stderr
        failed = [line for line in output.splitlines() if line.startswith("FAILED:")]
        assert len(failed) == 1
        assert "channel_stats has 1 row(s)" in failed[0]
        assert "Traceback" not in output

        with engine.connect() as connection:
            assert _er_columns(connection) == dict.fromkeys(_ER_COLUMNS, "YES")
            stored = connection.execute(text("SELECT er_median_30d, er_mad_30d FROM channel_stats"))
            assert [tuple(row) for row in stored] == [(0.021, None)]
            version = connection.execute(text("SELECT version_num FROM alembic_version"))
            assert version.scalar_one() == "0011"
    finally:
        engine.dispose()


# ------------------------------------------------------------------- migration 0013

_WINDOW_COLUMNS = {"window_start", "window_end"}

#: One cluster, as a build of before `0013` would have had to write it.
_ONE_CLUSTER_ROW = """
INSERT INTO clusters
    (id, window_start, window_end, first_published_at, size, independent_channels,
     attribution_policy, created_at)
    VALUES (1, '2026-09-14', '2026-09-28', '2026-09-20', 1, 1, 'first_published', now());
"""


def _window_columns(connection: Connection) -> dict[str, str]:
    """The two window columns that ``clusters`` has, each with its ``is_nullable``."""
    rows = connection.execute(
        text(
            "SELECT column_name, is_nullable FROM information_schema.columns"
            " WHERE table_schema = 'public' AND table_name = 'clusters'"
            " AND column_name = ANY(:names)"
        ),
        {"names": sorted(_WINDOW_COLUMNS)},
    )
    return {name: nullable for name, nullable in rows}


def test_migration_0013_drops_the_window_columns_and_the_downgrade_brings_them_back() -> None:
    """ADR-174: both columns go, and a downgrade adds both again, nullable."""
    name = f"{get_settings().postgres_db}_migration_0013"
    _fresh_database(name)
    _alembic(name, "upgrade", "0012")

    engine = create_engine(_sync_url(name))
    try:
        with engine.connect() as connection:
            assert _window_columns(connection) == dict.fromkeys(_WINDOW_COLUMNS, "NO")

        _alembic(name, "upgrade", "0013")

        with engine.connect() as connection:
            assert _window_columns(connection) == {}

        _alembic(name, "downgrade", "0012")

        with engine.connect() as connection:
            assert _window_columns(connection) == dict.fromkeys(_WINDOW_COLUMNS, "YES")
    finally:
        engine.dispose()


def test_migration_0013_drops_nothing_when_clusters_has_a_row() -> None:
    """ADR-174: the guard is inside the upgrade, so one stored cluster stops it."""
    name = f"{get_settings().postgres_db}_migration_0013_guard"
    _fresh_database(name)
    _alembic(name, "upgrade", "0012")

    engine = create_engine(_sync_url(name))
    try:
        with engine.begin() as connection:
            connection.execute(text(_ONE_CLUSTER_ROW))

        result = _run_alembic(name, "upgrade", "0013")

        assert result.returncode != 0
        # One line, and no traceback next to it.
        output = result.stdout + result.stderr
        failed = [line for line in output.splitlines() if line.startswith("FAILED:")]
        assert len(failed) == 1
        assert "clusters has 1 row(s)" in failed[0]
        assert "Traceback" not in output

        with engine.connect() as connection:
            assert _window_columns(connection) == dict.fromkeys(_WINDOW_COLUMNS, "NO")
            assert connection.execute(text("SELECT count(*) FROM clusters")).scalar_one() == 1
            version = connection.execute(text("SELECT version_num FROM alembic_version"))
            assert version.scalar_one() == "0012"
    finally:
        engine.dispose()


# ------------------------------------------------------------------- migration 0014

#: One cluster, as a build of before `0014` wrote it: no story and no centroid.
_ONE_EVENT_ROW = """
INSERT INTO clusters
    (id, first_published_at, size, independent_channels, attribution_policy, created_at)
    VALUES (1, '2026-09-20', 1, 1, 'first_published', now());
"""


def _stories_shape(connection: Connection) -> dict[str, object]:
    """The tables, columns and indexes `0014` adds, as the database has them."""
    tables = connection.execute(
        text(
            "SELECT table_name FROM information_schema.tables WHERE table_schema = 'public'"
            " AND table_name IN ('stories', 'cluster_failures') ORDER BY table_name"
        )
    )
    columns = connection.execute(
        text(
            "SELECT column_name, is_nullable FROM information_schema.columns"
            " WHERE table_schema = 'public' AND table_name = 'clusters'"
            " AND column_name IN ('story_id', 'centroid', 'open') ORDER BY column_name"
        )
    )
    indexes = connection.execute(
        text(
            "SELECT indexname, indexdef FROM pg_indexes WHERE schemaname = 'public'"
            " AND tablename = 'clusters' AND indexname IN"
            " ('ix_clusters_story', 'ix_clusters_centroid_open') ORDER BY indexname"
        )
    )
    return {
        "tables": [row[0] for row in tables],
        "columns": {name: nullable for name, nullable in columns},
        "indexes": {name: definition for name, definition in indexes},
    }


def test_migration_0014_adds_the_stories_and_the_downgrade_takes_them_away() -> None:
    """ADR-192, ADR-193: the stories, the three columns of an event, the partial HNSW
    index and `cluster_failures`; the downgrade drops all of it."""
    name = f"{get_settings().postgres_db}_migration_0014"
    _fresh_database(name)
    _alembic(name, "upgrade", "0014")

    engine = create_engine(_sync_url(name))
    try:
        with engine.connect() as connection:
            shape = _stories_shape(connection)
        assert shape["tables"] == ["cluster_failures", "stories"]
        assert shape["columns"] == {"centroid": "NO", "open": "NO", "story_id": "NO"}
        indexes = shape["indexes"]
        assert isinstance(indexes, dict)
        assert set(indexes) == {"ix_clusters_centroid_open", "ix_clusters_story"}
        assert "USING hnsw (centroid vector_cosine_ops) WHERE open" in str(
            indexes["ix_clusters_centroid_open"]
        )

        _alembic(name, "downgrade", "0013")

        with engine.connect() as connection:
            assert _stories_shape(connection) == {"tables": [], "columns": {}, "indexes": {}}
    finally:
        engine.dispose()


def test_migration_0014_adds_nothing_when_clusters_has_a_row() -> None:
    """ADR-192: the guard is inside the upgrade, so one stored cluster stops it."""
    name = f"{get_settings().postgres_db}_migration_0014_guard"
    _fresh_database(name)
    _alembic(name, "upgrade", "0013")

    engine = create_engine(_sync_url(name))
    try:
        with engine.begin() as connection:
            connection.execute(text(_ONE_EVENT_ROW))

        result = _run_alembic(name, "upgrade", "0014")

        assert result.returncode != 0
        # One line, and no traceback next to it.
        output = result.stdout + result.stderr
        failed = [line for line in output.splitlines() if line.startswith("FAILED:")]
        assert len(failed) == 1
        assert "clusters has 1 row(s); the stories were not added" in failed[0]
        assert "Traceback" not in output

        with engine.connect() as connection:
            assert _stories_shape(connection) == {"tables": [], "columns": {}, "indexes": {}}
            version = connection.execute(text("SELECT version_num FROM alembic_version"))
            assert version.scalar_one() == "0013"
    finally:
        engine.dispose()
