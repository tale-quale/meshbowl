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


- [phase 3] `canon probe` lines carry no keywords. `_item` and `baseline_answers` in
  `pipeline/probe.py` build an item from its facets and entities only, and `canon export`
  now has `keywords` on each item line. The docstring of `baseline_answers` calls its
  shape "the shape of the export". Seen 2026-10-06, when keywords joined the export.


- [phase 3] A scratch schema made before migration `0006` has no `keywords` and no
  `news_keywords` table: `prepare_schema` in `cli.py` creates tables only when `posts` is
  missing from the schema. Under the search path `"<schema>", public` the name
  `news_keywords` then resolves to `public.news_keywords`, while `news` resolves to the
  scratch schema. Read on 2026-10-06: 14 scratch schemas hold `posts` and no keyword
  table, `canon_v1` to `canon_v5` among them. No `canon run` was made against one.
  Seen again 2026-10-06: `canon_v6` was created before migration `0007`, so it had no
  `keyword_groups` and no `keyword_group_members`. The two tables were created in it by a
  throwaway script before `keywords build --schema canon_v6` ran.


- [phase 3] `canon run` prints no drop counter of the keywords. The five counters
  (`keywords_empty`, `keywords_too_long`, `keywords_repeated`, `keywords_named`,
  `keywords_over_cap`) live in `CanonReport.counters` for the length of one run and are
  stored nowhere. The `canon_v6` item records "each drop count", and one stop rule needs
  the share of keywords dropped as names. Seen 2026-10-06.


- [phase 3] The cap of 15 keywords per item is in two places. `configs/keywords.yaml` holds
  `max_per_item: 15`, as "Settings" of the epic shows it, and the canon run reads
  `MAX_KEYWORDS_PER_ITEM = 15` in `pipeline/canonicalizer.py`. Nothing but a test reads the
  line of the file, so a change there fails that test and changes no run. Seen 2026-10-06.


- [phase 3] The tests of `keywords build` need `scikit-learn`, which is in the `embed` extra.
  Without the extra `tests/test_keywords.py` is skipped as a whole, 63 tests, and
  `uv run pytest` still passes. On this machine the extra is installed and they run.
  Seen 2026-10-06.


- [phase 3] [owner] The owner's notes on the groups of `canon_v6`, given with the yes on
  2026-10-06. The owner wants them designed next. Three points, with what
  `eval/groups/canon_v6_2026-10-06.md` shows.
  1. **Groups under groups.** The owner: «Налоги и пошлины» (15 keywords, 31 items) is a
     subgroup of «Финансы и экономика» (25 keywords, 92 items), and a digest on «Финансы и
     экономика» must bring the items of its subgroups too. Today the groups are flat, a
     keyword is in one group or in none, and the epic lists "groups inside groups" under
     "Out of scope". «Банковский сектор» (25 keywords, 61 items) is also a separate group.
  2. **Groups with one name.** «Игровая индустрия» names three groups (186, 43 and 35
     items) and «Кибербезопасность» names two (193 and 36 items). The owner thinks of
     merging such groups into one, and wants a designed workflow for it, because it can
     happen again at any build. Today the build reports the repeat and changes nothing,
     and group numbers are new at every build (ADR-129). The report line counts names and
     not groups: it printed `2 names used twice` for these five groups.
  3. **Keywords with no group narrow a main group.** 1,366 of the 2,888 keywords are in no
     group, and the owner is fine with that. The owner: the user picks a main group like
     «ИИ» and then sees more filters, built from the keywords that the items of that group
     carry beside the group's own keywords, like «ИИ» + «россия» or «Игровая индустрия» +
     «разработка». So a group is narrowed only by what its own items carry: «ИИ» is never
     narrowed by a subgroup of «Психология». The owner sees two kinds among these keywords,
     countries and actions. In the file: «россия» 68 items, «китай» 28, «сша» 18, «япония»
     11; «разработка» 81, «тестирование» 33. Two of the owner's examples are in a group
     today: «релиз» (34) in «Релизы и анонсы» (77 items, main group of none) and
     «обновление» (45) in «Обновления и бета-тесты» (65 items, main group of 2).
