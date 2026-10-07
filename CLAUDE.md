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

## The OpenRouter key

This project pays for every model call with its own OpenRouter key. That key is in `.env`
and ends with `8c8`. Never call a model from this project with any other key: not in a
command, not in a test, not in a throwaway script of a brainstorming session.

The user environment variable `OPENROUTER_API_KEY` holds another key. It belongs to Jev and
to other work, never to MeshBowl. `Settings` reads the environment before `.env`, so a
command started with that variable set pays from the wrong key. Clear it in the same shell
call, before anything that can call a model, and check the ending first:

```powershell
Remove-Item Env:OPENROUTER_API_KEY -ErrorAction SilentlyContinue
uv run python -c "from meshbowl.config import get_settings; print(get_settings().openrouter_api_key[-3:])"   # 8c8
```

In Bash the first line is `unset OPENROUTER_API_KEY`. Shell state does not last between
tool calls, so every such call starts with it. If the check prints anything but `8c8`,
stop and ask.
