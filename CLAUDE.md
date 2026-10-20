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

A task that adds or changes a command updates `docs/epics/commands.md` (ADR-221).

The formatter skips `*.md`, so the epic docs keep the hand alignment their code
sketches are written with (ADR-067).

The current test count lives in `CHANGELOG.md`, one entry per change, and is
deliberately not repeated here (ADR-059).

`tests/` is deliberately outside the mypy gate. Never loosen `strict`, and never add a
per-module exemption to make a file pass — annotate the code instead (ADR-045).

## Skills

Run `llm-evaluation` before building or changing `cluster study`, or any other comparison
of models against hand labels (ADR-176).

## Scale and cost

The corpus will grow to tens of thousands of posts. Every stage that calls a model must
be designed for that volume: the cheapest solution that keeps the accuracy as high as
possible. A design names its cost per build at that scale beside its accuracy, and a
choice between options weighs both. The owner set this on 2026-10-14, when choosing the
two-model mode of the arbiter over a single chat model.

## The OpenRouter key

This project pays for every model call with its own OpenRouter key. That key is in `.env`
under the name `MESHBOWL_OPENROUTER_API_KEY` and ends with `8c8`. Never call a model from
this project with any other key: not in a command, not in a test, not in a throwaway script
of a brainstorming session.

The code reads that name only (ADR-149). The user environment variable `OPENROUTER_API_KEY`
holds another key. It belongs to Jev and to other work, and `Settings` does not read it. A
throwaway script takes the key from `get_settings()`, never from the environment by hand.

To see which key pays:

```powershell
uv run python -c "from meshbowl.config import get_settings; print(get_settings().meshbowl_openrouter_api_key[-3:])"   # 8c8
```

If it prints anything but `8c8`, stop and ask.
