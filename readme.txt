Local Postgres note (2026-09-28)

Done once, in an admin shell:
    Stop-Service postgresql-x64-17
    Set-Service postgresql-x64-17 -StartupType Manual

Nothing to run after a reboot. MeshBowl's Postgres and Redis are containers with
restart: unless-stopped, and Docker Desktop starts at login, so they come back on
their own.

The native PostgreSQL 17 stays stopped on purpose: it wants the same port 5432 and
has no pgvector, so it cannot stand in for the container. Starting it while the
container is up will break the container's next start.

Only if you deliberately need the native instance:
    docker compose stop postgres
    Start-Service postgresql-x64-17      # admin shell
and to reverse it:
    Stop-Service postgresql-x64-17       # admin shell
    docker compose start postgres

Full reasoning: ADR-044 in docs/epics/decision-log.md
