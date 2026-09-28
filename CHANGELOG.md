# Changelog

## 2026-09-28 — First local environment

The database exists for the first time; the pipeline still does not.

- Docker Desktop with the WSL2 backend; pgvector 0.8.6 and Redis 7 running as containers
- `restart: unless-stopped` on both data services (ADR-044), so a reboot no longer
  needs a manual `compose up`
- `alembic upgrade head` applied `0001` against the live database — 25 tables plus
  `alembic_version`, matching the models
- The dev laptop's native PostgreSQL 17 set to Manual start so the container owns
  port 5432 (ADR-044)

`pytest` collects nothing yet: Phase 1 has fixtures but no tests.

## 2026-09-24 — Phase 0: foundations

Design session settled the architecture; nothing runs end to end yet.

- Decision log with 43 entries (`docs/decisions.md`)
- Full schema: 25 tables, pgvector, hand-written initial migration verified to
  match the models table-for-table and column-for-column
- Repo skeleton, docker-compose (postgres+pgvector, redis, app), uv project
- `SourceAdapter` contract
- 16 `t.me/s` pages captured as parser fixtures
- Seed configs: facet vocabulary, ranking weights, model pinning, 14 channels

Measured during the session, and it changed the plan:

- The 16 supplied usernames are 14 channels — `zadrot` and `d_code` are aliases
- Forward markup carries the origin message id, making attribution and hard dedup
  exact rather than heuristic
- Reaction counts are exact below 1000; view counts are always rounded
- Corpus volume is 200-320 posts/day, roughly 2-3x the original estimate
