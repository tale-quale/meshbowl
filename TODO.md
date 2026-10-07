# TODO

## Now

- [ ] **[phase 3]** A word of a keyword in two scripts is repaired or dropped (ADR-143).
  It waits on no other item. Design: `docs/epics/keywords-and-groups.md`, "Mixed words".
  - `normalize_keyword` in `pipeline/canonicalizer.py`: the repair is the last part of the
    normal form. The word, the mixed word, the rule of the smaller script, the tie and the
    two parts of the letter table are those of the section, letter for letter
  - `_parse_keywords`: a keyword that still holds a mixed word is dropped, after "empty or
    long" and before "repeats"
  - `CanonCounters` gains two counts, summed like the others: keywords dropped as mixed,
    and keywords the repair changed. A keyword is counted as repaired when the repair
    changed its text, whatever a later step does with it
  - `_print_canon` in `cli.py`: the line becomes
    `keyword drops: <n> empty, <n> too long, <n> mixed, <n> repeated, <n> names, <n> over the cap; <n> repaired`
  - a mixed keyword starts no second call, and `_check_keywords` is not changed
  - tests: those of "Testing", "Mixed words (ADR-143)" in the epic, and the tests of the
    `keyword drops:` line of ADR-139 follow the new line
  - the epic: the section loses "Designed, not built", the numbered steps of "What code
    does with the keywords of one item" hold the repair and the new drop, and the row of
    "Errors and edge cases" loses "Designed"
  **Done when:** the four checks of `CLAUDE.md` pass, and `CHANGELOG.md` has the entry
  with the test count.

- [ ] **[phase 3]** The replay that proves the fix for mixed words (ADR-143, ADR-144). Only
  after the item above. Design: `docs/epics/keywords-and-groups.md`, "Mixed words", "The
  corpus".
  - the key is checked in the same shell call as each command: it ends with `8c8` (ADR-138)
  - the three commands of that section, in order, into the new scratch schema
    `adr143_check`. No `embed run`, no `keywords build`, and `canon_v6` is not written to
  - **stop and report, do not tune,** when `canon run` stops at the ceiling of $0.05, or
    when `adr143_check.llm_calls` holds a call that was paid for. Never run it again with
    a higher ceiling
  - compare `adr143_check` with `canon_v6`, item by item, by channel, `msg_id` and `idx`,
    with a throwaway script that is not committed: the same items, and every difference
    in the keywords of an item is one of the 16 keywords of the table in the section.
    **Stop and report** any other difference, with the post and the two keyword lists
  - record in `CHANGELOG.md`, and as a "Measured" paragraph under the section of the epic:
    the `keyword drops:` line of the run, the distinct keywords and the uses against the
    expected 2,878 and 9,722, and the items of «связь» and «суд» against 30 and 14
  - the schema `adr143_check` stays
  **Done when:** no stored keyword of `adr143_check` holds a mixed word, «связь» is on 30
  items, the comparison found no other difference, the run paid for no call, the numbers
  are in `CHANGELOG.md` and in the epic, and the four checks of `CLAUDE.md` pass.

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
  Seen again 2026-10-07, after migration `0009`: 15 scratch schemas hold `posts`, and 14 of
  them have no `keyword_parents`. Under the search path of one of them, `adr093_check`,
  the name `keyword_parents` resolves to `public.keyword_parents`. The write of step 7 of
  `keywords build` deletes every row of that name. The epic says such a build fails at
  that write ("Errors and edge cases of this step"). No build was made against one, and
  `public.keyword_parents` holds no row today.


- [phase 3] [owner] The project's commands take the OpenRouter key of the shell, not the key of
  `.env`. `Settings` in `config.py` reads `.env` through pydantic-settings, where an
  environment variable wins over the file. Read on 2026-10-06: the user variable
  `OPENROUTER_API_KEY` ends with `26a` and is the key of Jev; `.env` holds the project's
  key, which ends with `8c8`. With the variable set, `get_settings()` gives `26a`; with it
  cleared, `8c8`. Two brainstorming trials of 2026-10-06, 1,974 calls for $0.0193, were
  paid from `26a`. Which key paid for the runs of `canon_v6` was not checked.
