# TODO

## Now

Phase 1 — the `t.me/s` parser and collector. Fixtures are already captured in
`tests/fixtures/tme/` (16 pages, one per supplied username, 2026-09-24).

- [ ] `sources/tme_web.py` — parser implementing `SourceAdapter.fetch_page`
  - scope text extraction inside each `tgme_widget_message`, excluding
    link-preview and reply-quote text nodes (ADR-032)
  - reactions from `tgme_widget_message_reactions` → `tgme_reaction` spans:
    emoji in `<b>`, count as the following text node
  - views from `tgme_widget_message_views`, flagged rounded when it carries K/M
  - forwards from `tgme_widget_message_forwarded_from`, capturing origin username
    **and** origin message id from the href
  - canonical username from the `data-post` prefix, never from the request
  - `next_before` from the lowest observed message id, never an assumed page size
- [ ] Fixture tests, one case per channel, asserting post counts against
  `tests/fixtures/tme/_probe_meta.json`
- [ ] Regression test: `zadrot` and `remedia` fixtures resolve to one canonical
  channel; same for `d_code` and `kod_ru`
- [ ] Regression test: `technomotel` (album-heavy, 5 posts/page) and `exploitex`
  (7 posts, 11 text blocks) parse to the right post count
- [ ] Global token bucket at ~0.3 req/s and the per-host circuit breaker (ADR-029)
- [ ] Collector job: sweep → upsert `posts` → write `fetch_log`
- [ ] Seed the 14 channels and their aliases from `configs/channels.yaml`

Blocked on nothing. Docker is needed to run the migration, not to write the parser.

## Discovered

- [phase 8] `cyberpolice_rus` is ~80% forwards (8 of 10 posts on the sampled page).
  Under ADR-011 a forwarder can never be credited as origin, so as a source it may
  contribute almost nothing but coverage noise. Worth a look once role
  classification runs on real counters.
- [phase 9] Forward origins observed in the seed probe point at channels outside
  the corpus (e.g. `lapshamedia`). These are a free discovery list for growing
  toward the ~40 channels ADR-013 needs.
