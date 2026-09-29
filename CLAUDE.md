# MeshBowl

Project rules. General working rules live in the global `CLAUDE.md`; every decision
and its reasoning lives in `docs/epics/decision-log.md`.

## Checks

A task is not done until both pass:

```bash
uv run pytest               # 142 tests as of 2026-09-28
uv run mypy src/meshbowl    # strict, must exit 0
```

`tests/` is deliberately outside the mypy gate. Never loosen `strict`, and never add a
per-module exemption to make a file pass — annotate the code instead (ADR-045).
