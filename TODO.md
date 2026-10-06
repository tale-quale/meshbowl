# TODO

## Now

- [ ] **[phase 3]** Keywords in the canon run, and the old axes leave the prompt (ADR-125,
  ADR-126, ADR-127, ADR-128). Design: `docs/epics/keywords-and-groups.md`, "Step 1 —
  keywords in the canon run", without its part "The corpus run, `canon_v6`".
  - `_INSTRUCTIONS` in `pipeline/canonicalizer.py` gains rule 10 in the wording of the
    epic, word for word; rules 1 to 9 stay as they are
  - `NEWS_SCHEMA`: `domain` and `industry` leave the properties, the `required` list and
    the axis list of `proposed_tags`; `keywords`, an array of strings with no limit, joins;
    `entities` and `keywords` join `required`
  - `AXIS_KEYS` is `event_type` and `geo`. The constants, fields and report lines that
    serve only the two old axes go: `NewsItem.domains`, `domain_other_share` in
    `CanonReport` and `SchemaTotals`, their text in `_print_canon`
  - `parse_items`: the five steps of "What code does with the keywords of one item", each
    drop with its own counter in `CanonCounters`
  - the keyword check and its place in the second try, in `_owed_second_try` and
    `_accepted` of `pipeline/canon.py`, as in "The keyword check and the second try"
  - tables `keywords` and `news_keywords` in `db/models.py` and a new migration `0006`, as
    in "Tables"; `replace_news` writes them with one insert and one select per post
  - `canon export` gains `keywords` per item, in stored order
  - the pass output of `canon run`, as in "Storage, export, report"
  - `configs/facets.yaml` loses `domain`, `industry` and the `domain` aliases. `FACET_KEYS`
    and the check `ck_facets_key` do not change in this item
  - `alembic upgrade head` on `public`. No `canon run` on `public` in this item
  - tests: the list under "Testing", "Step 1". The tests and fixtures that name the old
    axes are rewritten for `event_type` and `geo`
  - `docs/epics/canonicalizer.md`: the sections "The prompt", "The output schema", "Facets:
    the gate and the fallbacks", "Errors and edge cases" and "Testing" say what is built
    now, and point to the new epic for keywords
  - no line in `PLAN.md`
  **Done when:** the four checks of `CLAUDE.md` pass with `test_migrations_match_models`
  live, `uv run alembic check` exits 0, `public` is at `0006`, and `CHANGELOG.md` has the
  entry with the test count.

- [ ] **[phase 3]** The corpus is canonicalized into `canon_v6` (ADR-127, ADR-128). Only
  after the item above. Design: `docs/epics/keywords-and-groups.md`, "The corpus run,
  `canon_v6`".
  - the five numbered steps of that section, in order
  - record in `CHANGELOG.md`, and as a "Measured" paragraph under that section of the epic,
    against `canon_v5` (1,571 items, 100.0% verified, 425 empty answers, 102 posts tried
    again, no failed second call, 2.46 names per item, 261 output tokens a first call,
    medians 0.83 and 0.22): every number the section lists
  - set `ESTIMATED_OUTPUT_TOKENS_PER_POST` to the new mean, rounded to 10, with the source
    and the date in its comment (ADR-079)
  - **stop and report, do not tune,** when one of the seven stop rules of the section is
    true. Nothing else has a bound
  **Done when:** the four checks of `CLAUDE.md` pass, the `canon_v6` numbers are in
  `CHANGELOG.md` and in the epic, and no stop rule fired.

- [ ] **[phase 3]** Build `keywords build` (ADR-129). Only after the first item. Design:
  `docs/epics/keywords-and-groups.md`, "Step 2 — groups", "Tables", "Settings" and "Errors
  and edge cases".
  - `src/meshbowl/pipeline/keywords.py`: the nine steps of "What a build does", the three
    checks, the function of "An item's groups", and `--sweep`. The parts that compute take
    arrays and need no database
  - `cli.py`: `keywords build [--schema NAME] [--max-usd X] [--sweep]`, wired like
    `embed run`, with the report of "The report" and the exit codes of "The checks"
  - tables `keyword_groups` and `keyword_group_members` in `db/models.py` and a new
    migration `0007`
  - `configs/keywords.yaml` as in "Settings"; the stage `group_namer` in
    `configs/models.yaml`; `scikit-learn` named in the `embed` extra of `pyproject.toml`
  - `Embedder.embed` gains an optional instruction. `embed run` passes none, and its
    vectors do not change
  - the naming call goes through the cached provider, gets an `llm_calls` row and counts
    against `--max-usd`
  - tests: the list under "Testing", "Step 2", and the one real-model test behind the
    marker `model`
  - `alembic upgrade head` on `public`. No `keywords build` on `public` in this item
  **Done when:** the four checks of `CLAUDE.md` pass, `uv run pytest -m model` passes,
  `public` is at `0007`, and `CHANGELOG.md` has the entry with the test count.

- [ ] **[phase 3]** The groups of `canon_v6` are measured and shown to the owner (ADR-129,
  ADR-130). Only after the two items above are closed with no stop rule fired. Design:
  `docs/epics/keywords-and-groups.md`, "The owner's look".
  - `keywords build --schema canon_v6 --sweep`; put the cut with the most groups into
    `configs/keywords.yaml` with the date; then `keywords build --schema canon_v6`
  - **stop and report, do not tune,** when one of the three stop rules of "Stop and report,
    do not tune" is true
  - record in `CHANGELOG.md`: the sweep table, the report of the build, the measures of
    "Recorded, with no bar", and how each part of the file was computed
  - write `eval/groups/canon_v6_<date>.md` with the six parts of "The file", by a throwaway
    script that is not committed
  - **then this item waits for the owner.** It stays unticked until the owner has read the
    file and said yes or no. The next item does not start before a yes
  **Done when:** the file is committed, the numbers are in `CHANGELOG.md`, no stop rule
  fired, and the owner has answered.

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
