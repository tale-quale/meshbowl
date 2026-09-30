# MeshBowl

Project rules. General working rules live in the global `CLAUDE.md`; every decision
and its reasoning lives in `docs/epics/decision-log.md`.

## Checks

A task is not done until all four pass:

```bash
uv run pytest
uv run mypy src/meshbowl    # strict, must exit 0
uv run ruff check .
uv run ruff format --check .
```

The formatter skips `*.md`, so the epic docs keep the hand alignment their code
sketches are written with (ADR-067).

The current test count lives in `CHANGELOG.md`, one entry per change, and is
deliberately not repeated here (ADR-059).

`tests/` is deliberately outside the mypy gate. Never loosen `strict`, and never add a
per-module exemption to make a file pass — annotate the code instead (ADR-045).
