# TODO

## Now

- [ ] **[phase 3]** After the owner's yes: the old axes are deleted, and `kod_ru` gets
  keywords and groups (ADR-131). Only after a yes on the item above. Design:
  `docs/epics/keywords-and-groups.md`, "Step 3 — after the yes".
  - migration `0008` deletes the `facets` rows `domain` and `industry`; their values,
    aliases, item assignments and proposals go by cascade. It narrows `ck_facets_key`, and
    `FACET_KEYS` in `db/models.py` follows. The downgrade creates the two rows again, empty
  - before the upgrade, count in `public` the rows that will go, per table, and record them
  - `alembic upgrade head` on `public`, then `canon run --channel kod_ru --refresh
    --max-usd 0.25`, `embed run` and `keywords build`, all in `public`. Never without
    `--channel kod_ru`: the other 13 channels of `public` are not canonicalized and stay so
    (ADR-099). If the run reports a failed call, the same `canon run` again
  - a failed check of `keywords build` on `public` is recorded and is not a stop: 164 items
    of one channel are too few for groups
  - `docs/epics/canonicalizer.md`, the comment on `Topic.facet_filter` and any other text
    that still names the old axes as live are brought up to date. The decision log is not
    rewritten
  - record in `CHANGELOG.md`: the deleted rows, items before and after, keywords per item,
    second tries by reason, cost, and the report of the build
  **Done when:** the four checks of `CLAUDE.md` pass with `test_migrations_match_models`
  live, `uv run alembic check` exits 0, `public` is at `0008`, the last `canon run` reports
  no failed call, every item of `public` has a vector, and the numbers are in
  `CHANGELOG.md`.

- [ ] **[phase 3]** `keywords build` gains parents and the merge of groups with one name
  (ADR-134, ADR-135, ADR-136). Only after the item above, because its migration follows
  `0008`. Design: `docs/epics/keywords-and-groups.md`, "Step 4": "What a build does after
  the names", "The judge", "Tables and settings", "The report", "Errors and edge cases of
  this step".
  - `src/meshbowl/pipeline/keywords.py`: the write of step 7 also deletes every row of
    `keyword_parents`; then steps 9 to 14. The parts that compute take arrays and need no
    database: the proposals, the keep rule of step 11, the merge of step 12
  - `db/models.py`: the table `keyword_parents` and `keyword_groups.parent_id`, nullable,
    set to null when the parent is deleted; a new migration `0009`
  - `configs/keywords.yaml`: the block `parents:` with `cut: 0.815` and
    `judge_keywords: 10`. The settings fail to load when `parents.cut` is not above
    `groups.cut`
  - `configs/models.yaml`: the price row of `google/gemini-3.8-flash`, 0.75 in and 3.75
    out, and the stage `group_judge` with the settings of "The judge". The instruction and
    the input are word for word those of the epic
  - the judge calls go through the cached provider, get an `llm_calls` row with
    `ref_table='keyword_parents'` and no `ref_id`, and count against `--max-usd`. At the
    ceiling no judge call starts
  - `cli.py`: the two lines of "The report", the two lines for proposals that were not
    judged, and exit code 1 for a failed judge call or a proposal the ceiling left unasked
  - no filter function and no `item_parents`: phase 6 builds them (ADR-137)
  - tests: the list under "Testing of this step". No test calls a real model, and this
    item makes no model call at all
  - `alembic upgrade head` on `public`. No `keywords build` on `public` in this item
  **Done when:** the four checks of `CLAUDE.md` pass, `uv run alembic check` exits 0,
  `public` is at `0009`, and `CHANGELOG.md` has the entry with the test count.

- [ ] **[phase 3]** The parents of `canon_v6` are built and written down for the owner
  (ADR-134, ADR-135, ADR-136). Only after the item above. Design:
  `docs/epics/keywords-and-groups.md`, "The run on `canon_v6` and the file".
  - before any command that can call a model: clear `OPENROUTER_API_KEY` in the same
    shell call and check that the key ends with `8c8`, as `CLAUDE.md` says (ADR-138)
  - `canon_v6` was made before migration `0009`: a throwaway script runs the statements
    of that migration in it, with the search path of the schema
  - `keywords build --schema canon_v6 --max-usd 0.50`, once
  - **stop and report, do not tune,** when one of the six stop rules of "Stop and report,
    do not tune" in that section is true. The item then stays unticked and says which rule
  - record in `CHANGELOG.md`: the report of the build, the numbers of "Recorded with no
    bar", and how each part of the file was computed
  - write `eval/groups/canon_v6_<date>_parents.md` with the five parts of that section, by
    a throwaway script that is not committed
  - there is no yes-or-no gate: the owner reads the file later, and notes go to
    `## Discovered`
  **Done when:** the file is committed, the numbers are in `CHANGELOG.md`, and no stop
  rule fired.

- [ ] **[phase 3]** `canon run` prints the drop counts of the keywords (ADR-139). It
  waits on no other item.
  - `_print_canon` in `cli.py`: one more line directly after the `keywords:` line, always
    in a run that is not a dry run:
    `keyword drops: <n> empty, <n> too long, <n> repeated, <n> names, <n> over the cap`,
    read from `keywords_empty`, `keywords_too_long`, `keywords_repeated`, `keywords_named`
    and `keywords_over_cap` of `report.counters`
  - nothing is stored, and a dry run prints no such line
  - tests in `tests/test_canon.py`: the line with five numbers set by hand, the line with
    all five at 0, and no line in a dry run
  - `docs/epics/keywords-and-groups.md` names the line where it lists what the canon run
    reports
  **Done when:** the four checks of `CLAUDE.md` pass, and `CHANGELOG.md` has the entry
  with the test count.

- [ ] **[phase 3]** The tests of `keywords build` run without the `embed` extra (ADR-141).
  It waits on no other item.
  - `pyproject.toml`: `scikit-learn>=1.4` also in the `dev` dependency group, with a
    comment that says why; the line in the `embed` extra stays. `uv lock` brings `uv.lock`
    up to date
  - `tests/test_keywords.py`: the `pytest.importorskip` of `sklearn` is removed, and the
    last paragraph of the module docstring follows
  - `docs/epics/keywords-and-groups.md`: the line "The tests of the build need
    `scikit-learn`" says that the `dev` group brings it
  **Done when:** the four checks of `CLAUDE.md` pass, `uv run pytest` reports no skipped
  test of `tests/test_keywords.py`, and `CHANGELOG.md` has the entry with the test count.

- [ ] **[phase 3]** `canon probe` lines carry the keywords of each item (ADR-142). It
  waits on no other item.
  - `pipeline/probe.py`: `_item` adds `"keywords"`, the keywords of the parsed item in the
    order the model wrote them; `baseline_answers` adds `"keywords"` from
    `keywords_by_news`, and an item with no keyword gets an empty list
  - the docstring of `_item` says that keywords keep the written order, where facets and
    entities are sorted
  - `eval/probes/2026-09-14_2026-09-27_2026-10-04.jsonl` is not rewritten, and this item
    runs no `canon probe` and calls no model
  - tests in `tests/test_probe.py`: an arm line and a baseline line carry the keywords in
    the written order, and an item with none carries `[]`
  - `docs/epics/canonicalizer.md` names `keywords` where it describes a probe line, if it
    lists the keys of an item
  **Done when:** the four checks of `CLAUDE.md` pass, and `CHANGELOG.md` has the entry
  with the test count.

## Discovered

- [phase 9] [owner] The token bucket is per process; the breaker and the daily budget
  are not. `build_adapter` in `cli.py` wires `RedisBreakerStore`, so an open
  breaker and the request budget are shared across processes, but
  `TokenBucket(rate, burst)` is plain in-memory state. One crawler at a time
  makes that correct today. ADR-030 schedules a 30-minute sweep and a 10-minute
  metrics worker, and two such processes would be two requests per interval at
  the source — the per-channel-parallelism mistake ADR-029 was written to
  prevent, arrived at from the process side instead.


- [phase 5] [owner] Every sweep parses views and per-emoji reactions and then discards
  them: the snapshot worker of ADR-008/ADR-030 that would write `post_metrics` does
  not exist, and `posts` has nowhere to put them. Ranking needs `z_er` and
  `z_velocity` from that table, so the first `+1h` samples are being lost for
  every post crawled until it is built. 215 posts swept on 2026-09-28 carry views
  and 1049 reaction counts in the fixtures alone. A post stored by the gap repair of
  ADR-106 is first seen days after it was published, so it has no early sample at all.


- [phase 9] [owner] `llm_calls` has no run identifier, so "what did this run cost" can only be
  asked as a timestamp range. Measuring the corpus run needed
  `WHERE created_at >= <start>` to exclude 16 rows from an abandoned DeepSeek run and 8
  from a pre-flight check in the same schema, and the first reading taken without that
  filter reported a rate and an ETA that were pure noise. ADR-030 puts a cost dashboard
  over this table in phase 9, and per-run attribution by clock alone breaks as soon as
  two runs overlap — which ADR-030's own 30-minute sweep and 10-minute metrics worker
  will do. `ref_table`/`ref_id` identify the object a call was about, not the run.


- [phase 8] [owner] 18 tag candidates already clear ADR-020's promotion bar of five items from
  three channels, out of 124 proposed, and the largest has 127 items from 9 channels.
  The admin queue that would decide them is phase 8 work, so the evidence is piling up
  as ADR-063 intended — but 18 pending decisions on day one suggests the seed vocabulary
  is missing values the corpus actually needs, which is the question ADR-064 left open.


- [phase 3] [owner] The price table is keyed by model id (ADR-065), and one model id is served at
  many prices. `deepseek/deepseek-v4.1-flash` has 31 endpoints from 0.003 to 0.45 in and
  0.18 to 3.12 out, and the model list's headline (0.30 / 1.20) is not the price of the
  pinned endpoint. A stage with two providers in `provider_order` at different prices has
  no single correct row. Observed 2026-10-04 while pricing the probe arms.


- [phase 3] [owner] Between `canon_v2` and `canon_v3`, 48 posts stopped producing items and 30
  started: empty answers rose from 403 to 421 and `domain=other` from 35.2% to 37.0%, while
  the item total moved from 1,566 to 1,575. Lost posts by channel: `provod` 11, `whackdoor`
  10, `exploitex` 7. `whackdoor/31577` (the Free Upscaler service) had one item in
  `canon_v2` and has an empty answer in `canon_v3`. Whether rule 9, the missing links or
  run-to-run variation moved them was not measured. Observed 2026-10-03.
  Measured 2026-10-05: 29 of the 48 still have no item in `canon_v5`, `whackdoor/31577`
  among them; between `canon_v3` and `canon_v5` 33 posts stopped producing items and 30
  started.


- [phase 3] [owner] A scratch schema made before migration `0006` has no `keywords` and no
  `news_keywords` table: `prepare_schema` in `cli.py` creates tables only when `posts` is
  missing from the schema. Under the search path `"<schema>", public` the name
  `news_keywords` then resolves to `public.news_keywords`, while `news` resolves to the
  scratch schema. Read on 2026-10-06: 14 scratch schemas hold `posts` and no keyword
  table, `canon_v1` to `canon_v5` among them. No `canon run` was made against one.
  Seen again 2026-10-06: `canon_v6` was created before migration `0007`, so it had no
  `keyword_groups` and no `keyword_group_members`. The two tables were created in it by a
  throwaway script before `keywords build --schema canon_v6` ran.


- [phase 3] [owner] The project's commands take the OpenRouter key of the shell, not the key of
  `.env`. `Settings` in `config.py` reads `.env` through pydantic-settings, where an
  environment variable wins over the file. Read on 2026-10-06: the user variable
  `OPENROUTER_API_KEY` ends with `26a` and is the key of Jev; `.env` holds the project's
  key, which ends with `8c8`. With the variable set, `get_settings()` gives `26a`; with it
  cleared, `8c8`. Two brainstorming trials of 2026-10-06, 1,974 calls for $0.0193, were
  paid from `26a`. Which key paid for the runs of `canon_v6` was not checked.
