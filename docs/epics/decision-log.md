# Decision log

One entry per decision: what we decided and why. The point is not to re-litigate
these in a month. If a decision is overturned, keep the entry and append the
reversal rather than editing history.

Status values: **accepted** (decided, may not be built yet), **superseded**.

---

## Product

### ADR-001 — Editorial desk without an editor · accepted

**Short:** One curated channel corpus, cross-channel ranking, one digest for everyone; zero user setup. Rejected: a personal filter over channels the user adds (no value before the user works).

### ADR-002 — Public web preview as source, behind an adapter · accepted

**Short:** Scrape `t.me/s/<channel>` behind a `SourceAdapter`; no Telethon/MTProto in v1 (account-ban risk). Forward and comment counts are not available.

### ADR-003 — The unit is a news item, not a post · accepted

**Short:** The unit is a news item, not a post: the canonicalizer returns an array of items per post. Rejected: post-level units (a multi-news post pollutes every cluster).

### ADR-004 — A pipeline, not a multi-agent system · accepted

**Short:** A deterministic pipeline with LLMs at four stages. Rejected: agentic loops, an orchestrator that decides. Amended by ADR-129: one small stage joins, `group_namer`, which names a group of keywords.

### ADR-005 — Editor and Renderer are separate stages · accepted

**Short:** Editor builds a neutral JSON skeleton; Renderer turns it into text. The split stays for later "voices".

### ADR-006 — The renderer never writes URLs · accepted

**Short:** The renderer writes markers `[1]`, `[2]`; code substitutes URLs from the whitelist. Rejected: the model writes URLs (losses).

### ADR-007 — Digests are precomputed per topic and period · accepted

**Short:** Digests are precomputed per topic and period; a user request is intent parsing plus a cache lookup.

## Metrics and ranking

### ADR-008 — Metrics captured at fixed post ages · accepted

**Short:** Metrics are captured at post ages +1h, +6h, +24h, +72h; `post_metrics.age_seconds` holds the real age. Refined by ADR-156: a sample goes to the highest mark the post has passed, and the first one stays.

### ADR-009 — The ranking snapshot age is per-period, not global · accepted

**Short:** The ranking snapshot age is per period: week ranks on +24h, day on +6h; the ER z-score is per (channel, snapshot age), with the baseline stored as of each day. Rejected: one global +24h rule (the daily digest ranks nothing recent). Refined by ADR-160: a post with no usable sample of that age reads the next later bucket. Amended by ADR-162: the baseline is not stored; the ranker computes it inside the sample cut-off.

### ADR-010 — Rounding: reactions are exact, views and subscribers are not · accepted

**Short:** Reactions are exact; views and subscribers are rounded and carry `is_rounded`.

### ADR-011 — Attribution: first published, forwarders excluded · accepted

**Short:** Attribution goes to the channel that published first, by the post's own timestamp; forwarders never win; tie-break lowest `channel_id`; a topic's priority channel overrides. Rejected: crawl order (arbitrary); "smallest channel" as default.

### ADR-012 — Ranking formula · accepted

**Short:** Ranking score: 0.45·log1p(independent channels) + 0.25·z_er + 0.15·z_velocity + 0.05·authority + 0.10·recency − penalties; weights in config. Validation by graded NDCG@10, at most two fitted parameters. Rejected: fitting all five weights (overfitting); a full manual ordering. Refined by ADR-161: a post without both early samples has a velocity term of 0.

### ADR-013 — Cross-channel coverage is smoothed and independence-aware · accepted

**Short:** Coverage enters as `log1p(count)`; channels with one `owner_group` count once; the signal needs ~40 channels. Rejected: a raw count (measures copy-paste speed).

### ADR-014 — Ads are detected by `erid` · accepted

**Short:** Ads are detected by the `erid` token, flagged and penalized in ranking, never dropped from storage.

## Deduplication and clustering

### ADR-015 — Two-stage dedup with hard signals first · accepted

**Short:** Two-stage dedup: hard signals first (forward origin, shared links, arxiv IDs, repos, entities), then embeddings in pgvector over 7–10 days; `join_reason` records the signal. Narrowed by ADR-167: a forward merges, a shared link only sends the pair to the arbiter, and names are no signal. Superseded in part by ADR-195: the build has no 10-day window; a story closes after 90 quiet days.

### ADR-016 — Embed the canonical sentence, never the raw post · accepted

**Short:** Embed the canonical sentence with Qwen3-Embedding-0.6B; the model name is stored per row. Rejected: embedding the raw post (footers and emoji poison the vector).

### ADR-017 — Two clustering thresholds, chosen by asymmetric cost · accepted

**Short:** Two clustering thresholds: `t_high` auto-merges at ~0.95 precision, `t_low` auto-rejects, an LLM arbiter takes the band between. Rejected: max-F1 (a false merge costs more than a false split); random pair sampling for labels. Refined by ADR-165: about 220 labels in two rounds, and a report gives a range, not a proof of 0.95. Refined by ADR-169: only a close pair merges at `t_high` with no check.

### ADR-164 — A cluster is one happening, and the steps of a story stay apart · accepted

**Short:** A cluster holds the items that report one happening, one thing that happened once; different details of it and a late report of it belong to it; an earlier or a later step of the story, a correction and a reaction are other clusters; joining the steps of a story into one digest entry is left to the phase 6 editor; the owner's choice, 2026-10-10; design in `docs/epics/clustering.md`. Rejected: a cluster as a whole story (nobody can say where a story ends, clusters grow into chains, the first post of a story is often a rumour and would get the credit, and a long story would collect channels and rank higher for that reason alone). Superseded in part by ADR-192 and ADR-196: an event keeps this meaning, and a story above it holds the steps; the ranker still scores events.

### ADR-165 — The thresholds rest on about 220 hand labels in two rounds, and a report gives a range · accepted

**Short:** The owner labels 120 pairs in round 1: 100 over the nine bands from 0.55 to 1.00, with more at the top, 10 linked pairs under 0.70 and 10 pairs of one channel; and 100 pairs in round 2: 60 close pairs in the 0.10 above the rough `c_high` and 20 in each of the two bands under the rough `c_low`; `c_high` and `c_low` come from the band strata of round 1 and allow one error per band, and `c_high` is never above 0.90; the proposal for `t_high` is computed on the 60 fresh labels only, at a same rate of 0.95 or more, and moves up by 0.05 once before a stop rule fires; every rate is printed with its number of labels and its 95% interval, and no report says "confirmed": 60 labels with 3 errors mean a true rate of about 0.86 to 0.98; the proposal for `t_low` is the edge under which the labelled bands have a same rate of 0.10 or less, and the study names no share of lost pairs; refines ADR-017 and replaces the "~120 hand labels" of `PLAN.md`; the owner's choice. Rejected: 120 labels in one round (about 12 per band); 120 labels and a model for 500 more (the thresholds would rest on a model that is likely the arbiter too); a rule that loses at most 5% of the real pairs (one label of the lowest band stands for about 250 pairs; review objection 1); a held-out set (it needs more of the owner's time).

### ADR-166 — Labels are made with `cluster label`, have four values, and live in `eval/gold/pairs.jsonl` · accepted

**Short:** `cluster sample` writes one committed sample file per round, the same for the same schema, and never overwrites one; `cluster label` shows one pair at a time with channel, time, link and sentence, never the similarity or the stratum, takes `y`, `s`, `n`, `u`, `b` or `q`, reads no database, and appends each answer at once to `eval/gold/pairs.jsonl`, where the last line of a pair wins; the key is the pair of content hashes (ADR-038), and the study computes the similarity of a labelled pair again from the schema; the labels are `same`, `story`, `different` and `unsure`; `story` and `different` both count as not the same and are kept apart so that the study shows a model's wrong merges by label. Rejected: a file the owner fills in by hand (a second format to parse, and mistakes in it); two labels only (a step of the story is the case ADR-164 turns on, and the owner needs a place for it).

### ADR-167 — A forward merges, and a shared link only sends the pair to the arbiter · accepted

**Short:** Two posts with one item each merge when one is the stored origin of the other's forward, or when both forward the same message; a shared link, as `arxiv`, `github` or a cleaned `exact_link`, never merges alone: it sends the pair to the arbiter at any similarity, also under `t_low`; a link does not count for a post when it points to Telegram, when it is the channel's own promotion (ADR-078), or when it sits on more than 2 posts of that channel within `max_gap_days` of the post; a post with several items carries no signal, which is 57 posts with 201 items on `canon_v6`; narrows ADR-015: a link is a reason to look, a forward is a reason to merge. Rejected: a link that merges alone (two Cloud.ru posts share a link at 0.44 and are a new service and a conference; 36 of the 182 linked pairs are under 0.70); a signal for a post with several items (a link belongs to the post, and nothing says which item it is about); names as a signal (they are not resolved).

### ADR-168 — `cluster build` makes all clusters from nothing, and every item is clustered · accepted

**Short:** `cluster build` replaces every row of `clusters` and `cluster_news` of one schema in one transaction, from nothing, like `keywords build`; every item is clustered, ads and the 8 items with no keyword group too, which closes the point ADR-125 left open; pairs are two items of two posts at most `max_gap_days`, 10, apart, compared by an exact join with `<=>`; cluster numbers are new at every build, a stored digest loses its link to a cluster, and a build deletes the scores the ranker wrote, so the ranker scores again after a build; the arbiter answers are cached, so a second build pays for nothing; the design is looked at again when a database holds ten times the corpus. Rejected: an incremental build (its result depends on the order of arrival, and no schedule exists before phase 9); a build per window (a cluster can cross the edge of a window); leaving out the items with no group (8 items of 1,566); the HNSW index now (the exact join of the corpus takes about a second). Superseded by ADR-193: clusters grow, and `cluster build` is a replay of the same steps.

### ADR-169 — Only a close pair merges by similarity alone · accepted

**Short:** A pair at `t_high` or more merges with no check only when its posts are of two channels and at most `auto_gap_hours` apart; a far pair, and a pair of two posts of one channel, go to the arbiter at any similarity from `t_low` up; `auto_gap_hours` is 72 and is fixed, not a value the owner sets after the study; measured on `canon_v6`: 343 of the 345 pairs of two channels at 0.85 or more are within 72 hours, 82 pairs of one channel are at 0.70 or more, and "Resident Evil comes out on 3 October" and "…on 26 September" of one channel score 0.94; two posts of one channel count as one channel for the ranker, so a missed merge there costs little. Rejected: every pair at `t_high` merges (a channel that writes again usually has a new step; review objection 11); `auto_gap_hours` set from the labels (almost no labelled pair at a high similarity is further apart).

### ADR-170 — Joining: strong joins first, and an arbiter answer can stop only a join the arbiter made · accepted

**Short:** Every item starts as its own cluster; the pairs that merge are taken as `forward` pairs, then `vector` pairs, then pairs with an arbiter "yes", each by similarity and then by content hash; a join is stopped when the joined cluster would hold two items of one post; a join the arbiter made is also stopped when some pair across the two clusters has a "no", or when the weakest pair across them is under `t_low` and the arbiter, asked now, says "no" or gives no answer; a `forward` or a `vector` join is stopped by the one-post check only, so a cluster can hold a pair with a "no", and the owner's file lists each such cluster; every stopped join is counted and logged; an item stores the reason of its merged pair of the strongest kind, in the order `forward`, `arxiv`, `github`, `exact_link`, `vector`, `arbiter`. Rejected: no check on a join (one wrong "yes" ties two clusters for good; plain linking at 0.80 gave 11 clusters of 183 with a pair under 0.70); a "no" that stops every join (one answer on two far details would split a large event, which the ranker needs most; review objection 5); two items of one post in one cluster (the design trusts the split of the canonicalizer; 3 such pairs are at 0.70 or more and none at 0.80; review objection 8). Superseded by ADR-193: a new item joins one event; the one-post rule and a guard for arbiter joins stay.

### ADR-171 — The arbiter has one prompt, and four candidates are compared on the labels with no fixed bar · accepted

**Short:** The arbiter reads two items, each with sentence, quote, names and post time, the earlier post first, and answers `{"same": true|false}`; its English instruction is written once and is not fitted to the labels; `cluster study --arbiters` asks four stages, `arbiter_probe_qwen37`, `arbiter_probe_deepseek41`, `arbiter_probe_gemini38` and `arbiter_probe_jev`, each once per labelled pair in the order the build uses; the report shows per candidate its "yes" answers, its wrong merges by label, the `same` pairs it found, its failed calls and the billed cost of a call; the proposal is the candidate with the fewest wrong merges among those that found at least half of the `same` pairs under the proposed `t_high`; a candidate with over 10% failed calls, or cut by the ceiling, is not measured; Jev, `typesafe/jev-router`, is a router with no endpoint to pin and no price to read: it is asked last, is never the proposal, stops nothing, and has the dearest price row as a ceiling; whether a router may be the arbiter is the owner's decision and would change ADR-033; carries out ADR-113 and ADR-122. Rejected: a bar of 95% correct merges (about 35 "yes" answers cannot prove it, and a stop would fire by chance; review objection 3); a proposal by wrong merges alone (a model that always answers "no" would win); asking each pair in both orders (the build sends one order); a prompt tuned on the labels (220 labels are few). Changed by ADR-178: Jev is `typesafe/jev-1.13`, a candidate like any other, and the router leaves the study. Extended by ADR-179 and ADR-180: seven candidates, and a decision model is counted at the cut 0.5.

### ADR-172 — The owner sets the thresholds and the arbiter after the study, with the clusters of `canon_v6` to read · accepted

**Short:** After round 2, `/goal` runs the study, a dry run and a trial build of `canon_v6` with the proposed `t_high`, `t_low` and candidate as flags, and writes `eval/clusters/canon_v6_<date>.md`: the values with their labels and intervals, the 20 largest clusters, every cluster that holds a pair under `t_low` or a pair with a "no", samples of the joins, the refused pairs, every stopped join and the labelled pairs the build got wrong; then the owner decides `t_high`, `t_low`, the model of `dedup_arbiter` and yes or no; the values, the embedder label and `arbiter_stage` then go into `configs/clustering.yaml` and the build runs once more; a dry run that estimates over $6 is reported and not run; the proposals are computed by fixed rules and decide nothing. Rejected: values set by the rules with no owner step (a measurement gives options, not the decision); a decision on the report alone, before any cluster exists (the joining rules are judged on clusters, and a rebuild with other values is cheap). Extended by ADR-178 to ADR-182: the study, the dry run, the trial build and the file run again with seven candidates, and the owner also sets the cut of a decision model and says whether the two-model mode gets a design.

### ADR-173 — A pair with no answer does not merge and stops no join, and a build with too many of them writes nothing · accepted

**Short:** A pair the arbiter was to decide has "yes", "no" or no answer; it has none when its call failed or when the dollar ceiling was reached before it was asked; such a pair does not merge and stops no join, except that a weakest-pair check with no answer stops its join; the pairs are asked in a fixed order, so the same pairs go unasked under a ceiling; when more than `max_unanswered_share`, 2%, of the pairs sent to the arbiter have no answer, the build writes no row and the clusters of the build before stay; a failed call is not cached. Rejected: a failed call as a "no" (an outage would turn into hundreds of refusals and give fewer merges than no arbiter at all; review objection 4); writing in every case (a degraded build would replace a good one). Superseded for `cluster add` and `cluster build` by ADR-193: a run stops at an item with no answer.

### ADR-174 — `window_start` and `window_end` leave `clusters` · accepted

**Short:** Migration `0013` drops the two required columns of `clusters`, which no build can fill because a build has no window; the upgrade first counts the rows of `clusters` and raises without dropping anything when the count is above 0, and the downgrade adds both back, nullable; read on 2026-10-10, the table has 0 rows in all 17 schemas; alembic migrates `public` only, and the check of ADR-148 lets a column the code does not know pass, so `cluster build` itself refuses a schema whose `clusters` still has `window_start`; in `canon_v6` the two columns are dropped by hand once, before the trial build. Rejected: filling them with the first and the last post time (`first_published_at` holds the first, and nothing reads the last); the statement run in all 16 scratch schemas (only `canon_v6` gets a build).

### ADR-175 — The design review of 2026-10-10 changed the rules that turn labels into values · accepted

**Short:** The clustering design was reviewed before it was confirmed, verdict REVISE, and the owner accepted every proposed outcome; the changes are in `docs/epics/clustering.md` and in ADR-165, ADR-167 and ADR-169 to ADR-174. Rejected: objection 8, that two items of one post may join (3 such pairs at 0.70 or more, none at 0.80).

### ADR-178 — The Jev of the study is Jev 1.13, and the router leaves it · accepted

**Short:** The study measures `typesafe/jev-1.13`, a decision model with one provider, TypeSafe, a price of $0.042 per million input tokens and a dated release; `typesafe/jev-router`, which the study of 2026-10-11 asked, is a chat router that uses Jev to pick another chat model, and 202 of its 220 calls failed; its stage `arbiter_probe_jev` and its price row leave `configs/models.yaml`, its rows stay in `llm_calls`, and the new stage is `arbiter_probe_jev113`; Jev is a candidate like any other, so "asked last", "never the proposal" and "stops nothing" of ADR-171 end, and the stop rules lose "other than Jev"; the `## Discovered` entry on the 202 failed calls is closed by this; the owner's choice, 2026-10-12; design in `docs/epics/arbiter-candidates.md`; changes ADR-171 and corrects ADR-122. Rejected: the router again with a large output limit, alone or beside Jev 1.13 (it is the wrong product, not a wrong setting; it cannot be pinned, and its cost is not known).

### ADR-179 — Qwen3.8 Flash, twice, and Microsoft-Decision-1 join the candidates · accepted

**Short:** The study has seven candidates, asked in this order: the three measured ones from the cache, `arbiter_probe_jev113`, `arbiter_probe_msdecision1` (`microsoft/microsoft-decision-1`, Azure, a decision model), `arbiter_probe_qwen38` (`qwen/qwen3.8-flash`, Alibaba, thinking off, the settings of the Qwen3.7 stage) and `arbiter_probe_qwen38_thinking` (thinking on, 6,000 output tokens, 240 seconds); the decision models come before the Qwen3.8 stages, so a ceiling cannot cut the models the work is for; Microsoft-Decision-1 is measured and shown and is never the proposal, because its page says its weights change under one name, which ADR-033 cannot pin, and whether it may be the arbiter is the owner's decision after the study; a Microsoft-Decision-1 that gives no good answer on the first call leaves the list; the owner asked for the two models on 2026-10-11. Rejected: Qwen3.8 Flash with thinking off only (the one candidate that thinks had the fewest wrong merges, and the second stage costs cents); Microsoft-Decision-1 as a possible proposal (a trial build would rest on a model that changes with no sign; review, Constraint Guardian); the Qwen3.8 stage with thinking before the decision models (its cost is not known; review objection 9).

### ADR-180 — A decision model is counted at the cut 0.5, and three more tables are for information · accepted

**Short:** A decision model returns the probability of "yes"; in the comparison table and in the proposal rule a probability of 0.5 or more is a "yes"; the study also prints, for each measured decision candidate, a table of cuts from 0.5 to 0.9, a table of the two-model mode for the middle zones 0.3 to 0.7, 0.2 to 0.8 and 0.1 to 0.9, where the chat candidate the proposal rule picks among the chat candidates answers the pairs in the middle, with a rough cost of a build, and a line of stability from a second pass of the same question: the pairs that change side at 0.5, the largest and the mean difference; the tables name no best cut, the mix is never the proposal, and no table but the line of stability needs a call; each set is printed with its totals by label; the billed cost of a candidate whose answers all come from the cache is the mean bill of its stage in `llm_calls`, and "not known" loses a tie; the owner then picks the cut with the model, and says whether the two-model mode gets a design of its own, which would change ADR-170 and ADR-173; the owner's choices, 2026-10-12. Rejected: 0.5 and nothing else (it treats a wrong merge and a wrong split as equal, against ADR-017); the cut chosen by the study (it would be fitted on the labels that compare the models, and the chat candidates get no such fitting); the two-model mode built into the build now (two models, two more settings and new joining rules before one number exists); no second pass (every number of a decision model would be one draw of a model that the documents call not stable, with no measure of it; review objection 2); a billed cost of zero for a cached candidate (it would win a tie and make the second model of the mix free; review objection 6).

### ADR-181 — The decision models also answer "the same story?", as a first number for phase 6 · accepted

**Short:** Each measured decision candidate answers a second question about every labelled pair, through its own stage `story_probe_jev113` or `story_probe_msdecision1`, after the first question and the second pass, so a ceiling cuts it first; its instruction is written once in the epic; a "yes" is right on `same` and `story` and wrong on `different`; the table has one line per cut from 0.5 to 0.9 and stands in its own part of the owner's file, "For phase 6"; nothing in phase 5 reads it, and a failed story call changes nothing else; the owner's choice, 2026-10-12. Rejected: recording the use only and measuring in phase 6 (the labels and the call path are here now, and it costs about a cent); the story question on the stage of the first question (the rows of `llm_calls`, the cost of a call and the failed calls could not be told apart; review objection 5); the question for the chat candidates (the owner asked for Jev).

### ADR-182 — The build takes one decision model as its arbiter, and only when the study shows a usable one · accepted

**Short:** `configs/clustering.yaml` gets `arbiter_cut: 0.5` and `cluster build` gets `--arbiter-cut`, both read only for a `decisions` stage and refused with a chat stage; the cached answer is the probability, so another cut costs no call; the report of the build names the cut, and `clusters` gets no column; the joining rules and ADR-173 do not change; this part is built after the study, and only when a decision candidate is measured and found at least half of the `same` pairs under the proposed `t_high` at 0.5; there is one trial build, of the proposal, at 0.5 when it is a decision model, and the owner's "yes" holds for those clusters only: another model or cut is a new trial build and a new file first. Rejected: build support before the study (dead code with tests when both decision models are weak; review objection 14); a trial build per decision candidate (a build replaces the clusters of the schema, and the file would hold two sets). Changed by ADR-190: the committed `arbiter_cut` is `null`, and a build with one decision model needs a cut from the file or `--arbiter-cut`.

### ADR-185 — The design review of 2026-10-12 changed the order of the work and what the study prints · accepted

**Short:** The design of `docs/epics/arbiter-candidates.md` was reviewed before it was confirmed, verdict REVISE, and the owner accepted every proposed outcome. Accepted with a change of the design: the second pass that measures stability (objection 2); Microsoft-Decision-1 is never the proposal (Constraint Guardian); the first two calls come before any code, by a throwaway script, with fixed rules for a good answer, and the real bodies and answers go into the epic (objection 3); the build learns decision models only after the study shows a usable one (objection 14). Accepted as fixes of the file: the owner's "yes" holds for the built model and cut only (1); the chat instruction is named beside the decision one, and the two differ in two sentences (4); the story question has its own stages, and a candidate that is not measured is not asked it (5); the billed cost of a cached candidate comes from `llm_calls` (6); a pair of the mix is left out only when an answer it needs is missing (7); the border between the model layer and the study is spelled out: the content, its schema, `api` on the stage, no retry of a bad answer (8); the Qwen3.8 stages are written in full and asked after the decision models (9); the sets are printed with their totals, and the proposed values are those of the run (10); the $2.00 of the study and the `--max-usd` of the build are named apart (11); the test of the router names the stage and the price row, not a text search (12); the script of the file prints the tables of the study and counts nothing itself (13); a weak line of a decision model has no named cause (15); the story table moves to its own part, one line says the proposal counts a decision model at 0.5, and the file ends with what the owner decides (User Advocate); `eval/llm_cache/` is not in git, so a fresh cache can give other clusters (Constraint Guardian; `TODO.md`, `## Discovered`). Rejected: a failed call makes a candidate look safer (the 10% rule is ADR-171, and the failed calls have their column); the throwaway script as such (ADR-172); the map of uses as not needed (the owner asked for it; its "good" became "fits by shape"); "not fitted to the labels" cannot be proven (only the two sentences about the form of the answer differ).

### ADR-186 — The arbiter of the build is two models: Jev answers every pair, Qwen3.8 thinking the unsure ones · accepted

**Short:** `cluster build` gets a two-model mode: the decision model Jev 1.13 answers every pair the table sends to the arbiter; a probability at the high number of the middle zone or over it is a "yes", at the low number or under it a "no", and in between the chat model in `middle_stage` answers; a failed first call also goes to the chat model; the pair keeps "yes", "no" or no answer, so the joining rules (ADR-170) and the rule for a pair with no answer (ADR-173) do not change; three keys in `configs/clustering.yaml` (`middle_stage`, `middle_low`, `middle_high`) and three flags; after the owner's decision `dedup_arbiter` takes Jev's settings and a new stage `dedup_arbiter_middle` those of Qwen3.8 thinking; the owner's choice on 2026-10-14, on the file of that day; design in `docs/epics/two-model-arbiter.md`; it answers the open point of ADR-180. Rejected: Qwen3.8 Flash thinking alone (2 wrong merges and 40 found under 0.85, like the mix, at about $381 per million pairs against $114); Jev alone at a cut (5 wrong merges at 0.5; a stricter cut would be fitted on the labels); accepting the proposal of the study as it stood (the owner wants the cheapest solution that keeps accuracy at scale).

### ADR-187 — The middle zone is 0.2 to 0.8 · accepted

**Short:** Jev's probability strictly between 0.2 and 0.8 goes to the second model; the owner's choice on 2026-10-14 between four zones with the same wrong merges and found pairs on the labels under 0.85, as a margin where Jev is least sure; about $113 per million pairs. Rejected: 0.3 to 0.7 (about $95 per million pairs; only 21 labelled pairs in its middle; 19% cheaper, which the owner weighed); 0.1 to 0.9 (about $250 per million pairs, no better count); a zone left open until a trial build (the owner chose now).

### ADR-188 — The second model is Qwen3.8 Flash with thinking · accepted

**Short:** `arbiter_probe_qwen38_thinking`, later `dedup_arbiter_middle`, answers the middle; with zone 0.2 to 0.8 it gave 2 wrong merges and 40 found under 0.85, at about $114 per million pairs; the owner's choice on 2026-10-14, as a wrong merge costs more than a wrong split (ADR-017). Rejected: Qwen3.8 Flash without thinking (4 wrong merges, about $53); Qwen3.7 Flash (5, about $43; Qwen3.7 alone gives 6 at $15, so the mix would add little); DeepSeek V4.1 Flash (5, about $53); Gemini 3.8 Flash (3, about $255).

### ADR-189 — Every model stage is designed for tens of thousands of posts, at the lowest cost that keeps accuracy · accepted

**Short:** The corpus will grow to tens of thousands of posts in 10 days and up to a million a month; every stage that calls a model must be the cheapest solution that keeps accuracy as high as possible, and a design names its cost at that scale beside its accuracy; written into the project `CLAUDE.md`, "Scale and cost"; the owner's rule of 2026-10-14. The same day the owner asked that the comparison of every item with every item be solved (`TODO.md`, `## Discovered`, phase 5). Rejected: comparing options by the cost of one build of today's corpus (it hides the difference that matters at scale).

### ADR-190 — The design review of 2026-10-14 of the two-model arbiter · accepted

**Short:** The design of `docs/epics/two-model-arbiter.md` was reviewed before it was confirmed, verdict REVISE, and the owner accepted every proposed outcome. Accepted: no-answer pairs gather in the middle, so the design says such a pair neither merges nor stops a join, and the report counts no-answer pairs by step (1); a failed call is not cached and is asked again by the next build, said and tested (2); "keeps the accuracy" is said for the 220 labels only, and no acceptance number is added (3); a cut-off answer of the thinking model is no answer, tested (4); `--middle-*` without a middle stage is refused and the zone is checked at every load (11); the report splits the second model's pairs into middle and fallback (12); the dry run takes the middle share from cached first answers when there are any, else from the labels, and says which (7); weakest pairs are asked one at a time with the ceiling checked before each call (8); Jev's drift at 0.2 and 0.8 is measured, 3 of 220 crossed by at most 0.02, and the thinking model's repeat rate is named as not measured (9); two of the mix's three wrong merges come from Jev's confident "yes", recorded (10); the time per build is stated, about 300 hours at a million pairs with 8 in flight, measured in the trial and printed, and the number in flight is the owner's decision (Constraint Guardian); the owner's file names the model that answered each arbiter pair (User Advocate); a cut from the file or the flag is refused with a middle stage, so `arbiter_cut` may be `null` and the committed file holds `null`, and a single decision model needs a cut from the file or the flag: this changes ADR-182's default of 0.5 (6). Rejected: the cache would not carry over from the probe stages (the key holds model and settings, not the stage name, and a test proves it) (5); a flag to switch the mode off for one run (new scope; a file edit is enough) (6); the extra flags as YAGNI (the trial build needs them while the settings are empty) (12).

### ADR-191 — The owner's values: `t_high` 0.85, `t_low` 0.60, yes to the two-model clusters, 8 calls in flight · accepted

**Short:** On the file of the two-model trial build (`eval/clusters/canon_v6_2026-10-14.md`), the owner took the proposals of the study, `t_high` 0.85 and `t_low` 0.60, said yes to its 1,052 clusters, and kept 8 calls in flight; the owner's choice on 2026-10-14. The "yes" holds for Jev 1.13, Qwen3.8 Flash with thinking, the zone 0.2 to 0.8 and these two values only (ADR-182, ADR-186). So `configs/clustering.yaml` gets the two values, `dedup_arbiter` the settings of `arbiter_probe_jev113` and `dedup_arbiter_middle` those of `arbiter_probe_qwen38_thinking`, and no setting for the calls in flight is needed. Rejected: a higher number in flight (it needs a design, as no setting holds it; at today's corpus a build with an empty cache needs about 48 minutes of the thinking model; the trial build did not measure its speed, as 477 of its 478 answers came from the cache).

### ADR-192 — Clusters have two levels: a story holds events, and an event holds items · accepted

**Short:** An event is one happening, as ADR-164 defines it, and is a row of `clusters`; a story is one subject and its direct steps (ADR-194), a new table `stories`; an item is in exactly one event and an event in exactly one story, and an item never sits in a story directly; two items of one post never share an event and may share a story; the owner's design of 2026-10-15; design in `docs/epics/stories-and-events.md`; supersedes the part of ADR-164 that keeps the steps of a story apart and leaves their joining to the phase 6 editor. Rejected: one level, events only (the steps of a story stay unlinked, and every new post still needs every earlier post to find its own); a cluster as a whole story (ADR-164: the ranker would count a long story's channels together; an event keeps its own count).

Understanding summary, confirmed 2026-10-15:

- Clusters get two levels, and a new item joins an existing event, or starts a new event in an existing or a new story; the build stops comparing every item with every item.
- Why: the build of today needs about 80 GB at 100,000 items, and its paid checks grow with the square of an event's size (`TODO.md`, `## Discovered`, phase 5, read 2026-10-14).
- For the digest reader: hyped events, each with its story behind it.
- Constraints: the scale rule (ADR-189); no limit on pairs per item and no limit by days as a resource tool (the owner rejected both as crude); the event arbiter, thresholds and zone of ADR-191 stay.
- Success: a replay of `canon_v6` gives stories and events the owner accepts from a file; the paid checks grow in step with the items.
- Not in scope: the ranker formula, the digest (phase 6), the story button (phase 8), schedules (phase 9), resolving names.

Assumptions written into the design: `clusters` stays the table of events and gets `story_id`, `centroid` and `open`; the search covers 5 stories (`search_width`); `t_high`, `t_low`, `auto_gap_hours`, the one-channel rule and the two-model arbiter stay for the event question; the story question needs its own floor and stage, set by the owner after a study on round-3 labels; three commands, `cluster add`, `cluster build` as a replay, `cluster recheck`; the owner decides again after a replay of `canon_v6`; `canon_v6` covers 14 days, so closing and the monthly check are tested with hand-made data only.

### ADR-193 — Clusters grow: a new item searches the nearest open events, and a replay rebuilds from nothing · accepted

**Short:** Items are settled one at a time in the order of post time, then content hash: a forward joins its origin's event; the search takes the nearest events of open stories by centroid until they cover 5 stories, plus events reached by a link signal; free joins (another channel, at most 72 hours, `t_high` 0.85 or more against the closest member) come first over all candidates; otherwise a partner at `t_low` 0.60 or more, or with a link, goes to the two-model arbiter as the same item pair it was measured on, and the first "yes" wins; a chain guard asks the arbiter against the event's seed when the item is under `t_low` against it, for arbiter joins only; with no event, the story question (ADR-194); else a new event in a new story; an item with no answer stops the run, and after 3 failed runs it becomes its own story with a mark; questions are asked ahead in chunks, at most 5 per item, and the result must equal settling one at a time; an item more than 24 hours older than the newest settled one turns the run into a replay; `cluster build` deletes everything and replays all items from the cache; measured on `canon_v6`: in time order the right cluster was the nearest for 96.9% of the joining items and among the 3 nearest for 100%, and 744 of 1,566 items need a decision against 1,685 arbiter pairs in the build of 2026-10-14; supersedes ADR-168 (a build from nothing), ADR-170 (joining by pairs) and, for this command, ADR-173 (a share of pairs without an answer); the owner's choice of 2026-10-15. Rejected: a build from nothing with an indexed search for neighbours (the paid checks still grow with the square of an event's size); a limit of 20 nearest items per item (the owner: a crude tool); a limit by days for resources (the same).

### ADR-194 — A story is one subject and its direct steps; the story question is measured on a third round of labels · accepted

**Short:** The owner's rule 1 of 2026-10-15: one product, one plan or one event, and what follows from it; another main actor, also in a reply, is another story; another version or instance of the subject is another story; a later time alone never is; the owner's five examples are its cases (GPT-6 Sol leak, release and prices: one; OpenAI's release and Anthropic's price cut: two; iPhone 18 and its battery problems: one, iPhone 19: another; one Kanye West concert confirmed, gone, cancelled: one; Sift released and its record: one); "Who acts, what happens to which subject, when" guides the judge, not a hard rule, as names are not resolved; a story question shows the item against the story's seed and its nearest event, and "when unsure, false"; the prompt of 2026-10-15 is a draft from 14 channels and goes to its own brainstorming, by the owner's wish; the stage `story_judge` and `story_floor` are set by the owner after `cluster study --stories` on round 3: about 100 pairs from 0.40 to 0.70, plus the 39 `different` pairs again, under a new guide (`y` same happening, `s` same story, `n` another story); the level "everything about Apple" is the keywords and groups of phase 3. Rejected: rule 2, everything about one product or company in a period (chains much more likely); the 220 labels as they are (they stop at 0.55, and the old guide put "the same product, another event" under `n`); a time limit inside a story. Superseded in part by ADR-215: the subject decides, not the actor; judgments and decisions of others about the subject stay in its story.

### ADR-195 — A story closes after 90 quiet days, an event stays open while its story is open, and a monthly check merges a new story into an older one · accepted

**Short:** A story closes when the run reaches an item more than `story_close_days`, 90, after the story's last post time, by post time so a replay agrees; a closed story leaves the search; an event stays open while its story is open, with no limit by days inside it (the arbiter sees the dates), which drops the 10-day window of ADR-015 for the build; after each calendar month the stories that started in it are compared with older closed and older open stories, and the merge question, with up to 5 events of each story and their dates, can move the new story into the older one, which reopens when its later last post time is within 90 days; the check is built switched off (`merge_stage: null`) until its question has its own measurement; when the corpus has 100 or more channels, measure whether a weekly check is better, and measure `search_width` again; topics that never go quiet get a quarterly forced close and a guard against merging them, in their own brainstorming; the owner's choices of 2026-10-15. Rejected: a story that never closes (the search grows without end, and each yearly repeat is a paid check and a possible wrong merge); a fixed time after the first item (it splits a story whose news comes months later, like iPhone 18's battery problems); a 10-day limit inside an event (the owner: a late report joins its own event while the story is open); an event that leaves the search after 90 quiet days of its own (the owner kept the rule "an event stays open while its story is open"); checking at story start (the monthly check sees a story with more events, and a wrong merge costs most).

### ADR-196 — The ranker scores events; the digest shows one entry per story; the story view is in time order · accepted

**Short:** Each event gets its own score from its own channels (ADR-012, ADR-013, unchanged), so a long story does not rank higher for its length; the digest holds the most hyped events, and two or more of them of one story become one entry: the strongest leads and each other is one line under it, and the freed places go to the next events; the story view shows every event of the story for all known time in time order, and marks the event with the most independent channels; phase 5 stores the story of each event, phase 6 builds the digest and phase 8 the button; the owner's choices of 2026-10-15; changes ADR-164's "the phase 6 editor joins the steps of a story". Rejected: ranking stories (a long story of weak steps beats one strong event); each event as its own digest entry (the reader sees one subject twice); only the strongest event of a story (a real piece of news is hidden); the story view strongest first (a story reads in order).

### ADR-197 — The design review of 2026-10-15 of stories and events · accepted

**Short:** The design of `docs/epics/stories-and-events.md` was reviewed after it was confirmed, verdict REVISE, and the owner accepted the outcomes except one, which goes to its own brainstorming. Accepted with a change of the design: old posts more than 24 hours older than the newest settled item, as a new channel's backfill, turn the run into a replay, first of the whole schema (objection 2); the monthly check is built switched off until its merge question is measured (5); an item that fails in 3 runs becomes its own story with a mark, the ceiling stops a run, and a question asked ahead and not needed stops nothing (6); added after the confirmation and accepted: the monthly check also compares with older open stories, and a run stops at an item with no answer. Accepted as fixes of the file: a thinking story judge would not fit the month's time at full scale, so the study shows time beside cost (1); a wrong merge has no exit and is named (4); the write load and the vacuum of the index (7); the search covers 5 stories, not 5 events (8); asking ahead is at most 5 questions per item (9); the search width is measured again at scale (10); the story labels are pairs and the study prints intervals (11); a happening split early ranks lower, and the event trial counts it (13); the monthly check's limits are stated (14); free joins come first, the guard checks arbiter joins only, a merged story takes the later last post time and reopens only within 90 days (15). Sent to its own brainstorming by the owner: topics that never go quiet, as a daily price post, need a quarterly forced close and a guard against merging in the monthly check, and the rule "an event stays open while its story is open" holds (3). Rejected: a replay breaks the digest links (`digest_items.cluster_id` is set to null on delete, and a stored digest keeps its text; `clustering.md`) (12).

### ADR-198 — A date, a plan, a rumour or a leak stays another happening than the event itself · accepted

**Short:** The arbiter prompt and ADR-164 do not change: an announced date, a plan, a rumour or a leak and the event itself are two events of one story, and joining them for the reader is the story question's work (ADR-194, ADR-196); the owner's choice of 2026-10-16, on reading the event trial; the labels of rounds 1 and 2, counted: a rumour against its release 6 `story` and 0 `same`, a date against its event 4 `story`, 3 `same` and 2 borderline `same`; the five `same` labels that disagree with the rule (Resident Evil, Steel Ball Run, Burger King, two Minecraft teaser pairs) are wrong in both builds and are shown to the owner again, as the session on the round 3 sample settles; known limits: until the story question is built, Baltika's announcement and release are two digest entries; the story question runs only for an item no event took, and its first number found 24 of 38 `story` pairs; a free join reads vectors, so steps at 0.85 or more still join one event. Rejected: a date and the event it announces as one happening (the arbiter study runs again, `t_low` and `t_high` may move, and a chain "will release", "moved", "released" becomes one event whose first announcement takes the credit; the labels are split on dates, a few pairs either way).

Understanding summary, confirmed 2026-10-16:

- The session is the owner's reading of the event trial on `canon_v6` (step 2 of `stories-and-events.md`), to decide whether it changes the event stage.
- The six splits have known causes: four seeds just under `t_low`, the arbiter's "no" for Baltika, the chain guard for Google; about 15 of the 21 joins repair splits of the build of 2026-10-14, about 5 put two steps into one event.
- The replay is wrong on 23 labelled pairs, the build of 2026-10-14 on 20.
- Decisions: ADR-198 (a date and its event stay two) and ADR-199 (the bridge merge).
- Success: the trial step closes, the design and this log say why, and the bridge merge is ready for `/goal`.
- Not in scope: the round 3 sample and the event study's reading of round 3 (their own `## Discovered` entries), the story prompt, any change to the arbiter, `t_low` or `t_high`.

Assumptions written into the design: the owner's judgment of the fourth split is not needed, as the bridge merge decides such cases; the step joins at 0.85 or more are not reopened, since the owner set `t_high` knowing that close vectors cannot separate steps; the five disagreeing labels wait for the round 3 session; the throwaway scripts stay out of the repo; the bridge merge runs after every join, takes the candidates of the item's own search, is asked as the event question with the same cache key, and is checked by the guard on the two seeds when they are under `t_low`; the later event moves into the earlier one, with its story; `bridge_hours` is a setting, 24.

### ADR-199 — An item that two young events both take merges them, behind the guard · accepted

**Short:** After an item joins an event, by a forward, a free join or the arbiter, every other candidate event of its search whose seed is at most `bridge_hours`, 24, from the seed of the item's event, and whose closest item to the new item is at `t_low` or more, is asked as the event question (same pair, prompt and cache key), highest similarity first; on a "yes", and when the two seeds are under `t_low` to each other a "yes" of the arbiter on the two seeds too, the later event (by seed post time, then id) moves into the earlier one with its story, its items keep their `join_reason`, and its row is deleted; the one-post rule holds; no answer stops the run at the item; measured on `canon_v6` from the cache over the replay's events: 158 more questions (about 0.1 per item) and 12 merges, of which 4 repair splits of the trial, Google's is blocked by the guard, 4 more look right (splits the build of 2026-10-14 also made) and 3 are doubtful (Windows KB5124008, MikroTik, Meta's two glasses); so early splits are about 8 of 1,050 happenings; at full scale about $12 to $20 a month and 1.5 to 2 hours a day more of the thinking model; the owner's choice of 2026-10-16, after the review corrected the first summary; supersedes, for these cases, Risk 6's "merging events is out of scope". Rejected: accepting the splits (about 8 of 1,050 happenings rank on part of their channels, and cross-channel counting is the core of the ranking); a bridge merge with no time limit (577 more questions, about 0.37 per item, and long chains such as 14 Kanye West items in one event); a lower `t_low` for seeds (19 of the 39 `different` labels are under 0.60).

### ADR-200 — The design review of 2026-10-16 of the event trial's reading · accepted

**Short:** The section "The event trial and its reading" of `stories-and-events.md` was reviewed at the owner's request, verdict REVISE, and the owner accepted every proposed outcome. Accepted, and two decisions went back to the owner: the summary "most labels say two" was not counted, and counted it is clear for rumours and split for dates; the owner kept ADR-198 (objection 8); the summary "the bridge repairs about as much as it breaks" was wrong, and with all its merges read it repairs about 8 to 9 and makes up to 3 doubtful; the owner changed ADR-199 from accepting the splits to the bridge merge (4). Accepted as fixes of the file: the story question joins steps only for an item no event took, and its first number is weak (1); one release in a rumour's event pulls the later releases in, and the rumour is that event's seed, so the claim "the rumour gets no credit" goes (2); kept the same as ADR-191 does not mean right (3); the splits are 6, and about 8 counting those both builds made (5); the digest leads with the strongest event, not the release (9); 6 of 38 `story` labels at 0.85 or more shows such steps exist, not how often (10). Rejected: a count of splits in the report as a trigger to measure again (a new feature; the test at 100 channels of ADR-195 stays) (5, in part); the harm of a split is not measured (the ranker is not built, and the file names each case) (6); the trial closes on a replay 3 pairs worse (the five disputed labels are wrong in both builds, and the replay's own 4 errors are 2 splits, now bridged where the guard allows, and 2 step joins of Risk 4) (7).

### ADR-201 — A second snapshot extends the corpus to 33 days, in one schema `canon_v7` · accepted

**Short:** `corpus capture --from 2026-09-28 --to 2026-10-16` makes the frozen snapshot `2026-09-28_2026-10-16`, the 19 days right after the first one, with the same 14 channels and rate; both snapshots are loaded into one new scratch schema `canon_v7`, canonicalized (the first window from the cache), embedded and built with the owner's values of ADR-191 and the bridge merge, the story stage empty; `canon_v6` and the first snapshot are not changed, and `keywords build` is not run; every item of `canon_v6` must be in `canon_v7` after `canon run`, and every label must find its items after the embedding, or the work stops; the story study reads rounds 3 and 4 of `canon_v7`, per band and per round, and step 6 replays `canon_v7`; under $1 and 2 to 2.5 hours of machine time; the owner's choice of 2026-10-17; design in `docs/epics/second-snapshot.md`; supersedes, in part, ADR-159's "no second snapshot is built in phase 5" (that line was about early ranker samples, and this snapshot adds none) and the "No second corpus" of `clustering.md`. Rejected: a held-out snapshot kept apart (it checks the values set on `canon_v6` on unseen news, but few stories cross two separate windows, so it adds few `s` pairs; the same files can still be loaded alone later); not now, staying on `canon_v6` (the story study keeps 4 `s` labels under 0.60, and 4 of 4 has a 95% interval of 51% to 100%).

### ADR-202 — Round 4: 200 pairs of two events, drawn mostly from 0.50 to 0.70 · accepted

**Short:** `cluster sample --round 4 --schema canon_v7` draws 200 pairs of two channels from 0.40 up to 0.70 (0.70 out), inside `max_gap_days`, with no label of any round, whose two items are in two different events of `canon_v7`: 10 at 0.40, 10 at 0.45, and 45 each at 0.50, 0.55, 0.60 and 0.65, each band in the sha256 order of the round, a short band filling no other; `cluster label` shows the guide of round 3 before the first pair of round 4 and writes `round: 4`; the gold reader counts rounds 3 and 4 as story rounds; after the labels the counts of `y`, `s` and `n` per band are reported with their intervals, and the owner decides to go on or label more, with no fixed bar; about two hours of the owner's time; the owner's choice of 2026-10-17, the band shape and the two-event rule changed by the review (ADR-203). Rejected: about 100 pairs (about an hour, and about half the `s` labels); no round 4 (the new schema would only serve the replay and the reading of step 6); the first shape of 25, 25, 38, 38, 37, 37 (round 3 already holds 84 fresh pairs at 0.40 to 0.50, where 1 of 85 labels was a story pair); pairs inside one event (the labelled ones were 12 `y` of 14, and the story question runs only for an item no event took).

### ADR-203 — The design review of 2026-10-17 of the second snapshot · accepted

**Short:** The design of `docs/epics/second-snapshot.md` was reviewed after it was confirmed, verdict REVISE, and the owner accepted every proposed outcome. Accepted with a change of the design: round 4 draws only pairs whose two items are in two events (objection 2; measured: 166 of 723 fresh pairs at 0.60 to 0.70 lie in one event of `canon_v6`); the bands become 10, 10, 45, 45, 45, 45 (9). Accepted as fixes of the file: the `s` count is reported after the labels and the owner decides, with no fixed bar (1); the story study prints rates per band and per round, never one rate over both rounds (3); a test loads two snapshots into one schema (4); the lost-label count is 0 on `canon_v6` today, so a loss is one `canon_v7` made (5); the item check moves to right after `canon run`, before the embedding and the paid build, since a cache hit does not prove the same item (6); "later events fall after the window" is a reason, not a measurement, and the sure gain is pairs up to 10 days apart across the boundary (10); a channel that stops early is reported, and 0.70 is out of the bands (11 and 12, in part); `q` stops labelling and the next run resumes (the User Advocate). Rejected: young view counts on the last days (the first snapshot was captured the same way, and ADR-159 accepts one late sample) (7); tiredness on the high bands (`cluster label` already mixes the strata by `label_order`, and round 3 took about 26 seconds a pair) (8); a channel problem behind the stopped live sweeps (no sweep was run after the live checks) (11, in part); a committed script for the owner's file (the files before it were made the same way) (12, in part). The Constraint Guardian found nothing: about 220 of 5,000 daily requests, about 55 MB for the sample, under $1.

### ADR-204 — `cluster label` counts and steps back inside one open round · accepted

**Short:** `cluster label` loads only the rounds that still hold a pair without a label, earliest round first; it shows `round N · pair K of M`, with K the place of the pair among the pairs of its round and M their count; `b` steps back inside the same round only, and on the first pair of a round shows "this is the first pair"; the end line counts per open round; with every round labelled it says so in one line and asks nothing; the guide starts "This round asks about stories" in place of "Round 3 asks about stories". Rejected: counting over all sample files (ADR-166 as built: round 4 showed "pair 1 of 559" and jumped over the hidden labelled pairs, and `b` could land on a pair of an older round); counting only the pairs still open at the start (a restart would renumber the round, and `b` could not reach an answer of an earlier session).


### ADR-205 — A chain of attacks on one company over a few days is one story · accepted

**Short:** A chain of attacks on one company or organisation over a few days, with its effects, is one story, an event per attack; it is the one exception to "another instance of the subject is another story"; the guide states the rule and gets the example of the attacks on the Yandex data centres in Kaluga and Vladimir; the two round-4 pairs of Kaluga against Vladimir become `s` by an appended line; step 4 sets the limit in days; the topic level above stories stays the keyword groups. Rejected: one story per attack, as the guide read before (about 30 Yandex pairs to relabel, and an effect such as "Pay is down" names no attack, so neither the owner nor a model can place it); a new layer above stories (a design for a level nothing reads, and the keyword groups of ADR-125 to ADR-133 already hold topics such as "war"). Superseded in part by ADR-214 and ADR-215: the rule holds for happenings of any kind aimed at one target, with no limit in days.

### ADR-206 — A label judges the two sentences shown, never the rest of the post · accepted

**Short:** A label, and the story question, judge the two sentences shown, never the other news of their posts, because the event and story stages compare items; the guide gets the line "Judge the two sentences only. The other news of the post do not count."; the Control Resonant pair (`remedia/23379` item 0 against `provod/23534` item 1, the leak against the score) becomes `s` by an appended line; `cluster sample` writes the sentences of each side's other items, and `cluster label` shows them marked `not compared`, for later rounds only. Rejected: judging the whole posts (the labels would no longer measure the stages, and a post with three news has no single answer).

### ADR-207 — Round 4 is enough: step 4 comes next, no round 5 now · accepted

**Short:** After round 4 the owner chose step 4 of `stories-and-events.md`, the brainstorming of the story prompt, the merge prompt and how the merge question is measured; the story study prints each found rate over all labels and without the Yandex list (`eval/gold/story_yandex_attacks.jsonl`); a round 5 that limits the pairs one story can give stays possible after step 4, with no fixed bar. Rejected: a round 5 first (a design session and about an hour of labelling, and step 4 waits; the two rules of ADR-205 and ADR-206 go into the prompt anyway).

### ADR-208 — The design review of 2026-10-18 of the reading of round 4 · accepted

**Short:** The section "The reading of round 4" of `docs/epics/second-snapshot.md` was reviewed after it was confirmed, verdict REVISE, and the owner accepted every proposed outcome. Rejected by measurement: the list misses Yandex pairs (1; no `story` pair of round 4 names Yandex on one side only); other labels break the new rules (5; every `n` pair with Yandex in both sentences was read, only the two Kaluga pairs are about the attacks, and no `y` or `u` pair is like the Control pair). Accepted as fixes of the file: the guide states the rule and its exception, not only an example (2); one target is one company or organisation, and step 4 sets the days (3); in 9 of the 24 listed pairs one sentence is an effect that names no cause, so a judge reading two sentences can answer "no" in good faith, and the labels stay (4); rounds 3 and 4 counted apart, 13 of 13 is about 77% to 100% and 4 of 4 about 51% to 100% (6); only found rates are printed twice, and the owner decides with no fixed bar (7); the story prompt uses no labelled pair as an example and does not name the attacks on Yandex (8); a round-4 pair can have two lines and counts once, with a test (9); the study prints the count of listed pairs that are no longer `story` (10). Constraint Guardian and User Advocate: no objection; no model call is added, and the guide grows by about three lines.

### ADR-209 — The monthly check asks the story question; a whole-story merge prompt waits for many months · accepted

**Short:** The monthly check asks the story question of ADR-194 with its prompt and input shape: the new story's item closest to the older story against that story's seed and nearest event, so the story study measures it and a pair asked before costs nothing; `merge_stage` stays its own switch, off, and can only be set to the stage of the story question; the file of step 6 lists every merge of the check for the owner; the owner's choice of 2026-10-18; design in `docs/epics/stories-and-events.md`, "The question of the monthly check"; changes ADR-195's merge question of up to 5 events of each story. Rejected: a whole-story merge prompt measured on labels of story pairs (no such labels exist, they need a labelling tool and many months of stories, and the 33 days of `canon_v7` hold one month; kept for later); that prompt checked only by the owner reading the merges (it shows the wrong merges, not the missed ones).

Understanding summary, confirmed 2026-10-18:

- What: the final text of the story prompt, and the question the monthly check asks. Step 4 of `stories-and-events.md`.
- Why: steps 5 and 6 wait for the prompt; the draft of 2026-10-15 lacked the two rules of round 4.
- For whom: the judge of the story question, and the owner reading the study and the file of step 6.
- Constraints: ADR-194, ADR-205, ADR-206, ADR-208 (no labelled pair as an example); cheap at a million posts a month (ADR-189).
- Success: a prompt the story study measures as it is, and a monthly check the same study measures.
- Not in scope: a whole-story merge prompt; the choice of judge and `story_floor` (step 6); topics that never go quiet.

Assumptions written into the design: made-up examples replace the labelled subjects; the input holds no quote; the 7 days count from the latest item shown; a pair asked before reuses its cached answer; the prompt is a new constant and the question of ADR-181 stays for the probe stages; the check's cost is at most 5 questions per new story.

Measured, 2026-10-18, for the session: every example subject of the draft is in `eval/gold/pairs.jsonl`: iPhone 18 in 2 of the 4 `s` labels of round 3, Kanye West and Sift in `story` labels of round 4, GPT-6 and Anthropic in many labels.

### ADR-210 — A chain of attacks is one story when each attack is at most 7 days after the latest item shown · accepted

**Short:** The "few days" of ADR-205 is 7 days: in the story prompt, attacks on one company or organisation, each at most 7 days after the latest item shown in the story, are one story with their effects, an event per attack; the owner's choice of 2026-10-18; not measured, as the only chain in the labels is Yandex, about 2 days between attacks, and every option keeps it one story; the anchor "the latest item shown" comes from the review (ADR-212). Rejected: 3 days (a weekly campaign on one target splits into stories); no number, "a few days" (the judge decides case by case and nothing can test it). Superseded by ADR-214: the owner rejected a fixed number of days as made for one case; the prompt holds no time rule.

### ADR-211 — The story prompt: made-up examples, both rules of round 4, no quote · accepted

**Short:** The story prompt is the draft of 2026-10-15 with made-up companies and products in the six shapes of the owner's examples, because every subject of the draft's examples is in the labels; with the attack exception of ADR-205 and ADR-210 and the line "Judge the given sentences only. The other news of their posts do not count." of ADR-206; its input shows a sentence, names and a time per block, no quote, as the owner labelled from sentences; a decision model gets the same text ending in "the answer is no. Does the new item belong to this story?", as the arbiter's instruction is made; the text is in `stories-and-events.md`, "The story prompt"; confirmed by the owner 2026-10-18. Rejected: the draft's real examples (the judge would be taught on the pairs it is measured on, against ADR-208); the quote in the input (it can carry another news of the post, against ADR-206, and costs tokens). Superseded by ADR-213: the owner rejected this prompt on 2026-10-19 as made for this corpus; the input with no quote is kept.

### ADR-212 — The design review of 2026-10-18 of the story prompt and the monthly check · accepted

**Short:** The sections "The story prompt" and "The question of the monthly check" of `stories-and-events.md` were reviewed after the owner confirmed, verdict REVISE, and the owner accepted every proposed outcome on 2026-10-19. Accepted with a change of the design: the check asks at most `search_width`, 5, candidate stories per new story, closest first, so it never grows with the history (objection 3, the owner agreed to the cap); the older story shows only items published before the new item, so it stays in time order (4); `story_floor` in the check is item against item, as in step 4, never event against event (5); the 7 days count from the latest item shown, which can be an effect (6). Accepted as fixes of the file: closed stories are not measured, as `canon_v7` has 33 days and stories close after 90 (1); 0 wrong of about 300 `n` labels still allows about 1%, thousands of wrong merges a month at scale (2); the study shows one-event stories, and only step 6 shows long ones (9); the check does not repair "when unsure, false", being off and asking the same question (11). Rejected: the exception is too wide (7: a fine is not an attack, and ADR-205 is about the target, whoever attacks); the made-up examples copy the shapes of labelled pairs (8: the shapes are the owner's rules of ADR-194, older than the labels, and the study prints found rates without the Yandex list); a later "yes" after an earlier "no" (10: the story holds more events at the month's end, which is why the check runs then). Constraint Guardian: objection 3 only. User Advocate: no objection.

### ADR-213 — The story prompt is universal: general words, no domain, no real name · accepted

**Short:** The story prompt is written from scratch in general words, for any set of channels: the subject of a story is one specific thing (an object, an occurrence, a decision or a situation), and the story holds it and everything that develops from it; it names no kind of thing of this corpus, no real entity and no labelled pair, and its one example uses abstract roles (entity A, entity B); the input stays a sentence, names and a time per block, with no quote; the text is in `stories-and-events.md`, "The story prompt"; the guide of `cluster label` moves to the same rule; the owner's demand of 2026-10-19 ("We need UNIVERSAL prompt ... generalize from particular on the language level"); supersedes ADR-211. Rejected: the prompt of ADR-211 (it listed products, leaks, prices and concerts, and its only exception covered attacks, a small share of future posts; made for this corpus); concrete made-up examples (they still carry the domains of this corpus).

Understanding summary, confirmed 2026-10-19:

- What: a universal story prompt, written from scratch, and the same prompt reused by the monthly check (ADR-209).
- Why: the prompt of 2026-10-18 listed the things this corpus talks about and would work poorly on other channels.
- Key rule: the subject decides the story, not the actor; a series of one kind of happening against one target is one story.
- Time: no rule in the prompt; the 90-day close of ADR-195 limits a story.
- Constraints: no labelled pair and no real name in the prompt; "when unsure, false"; the given sentences only; cheap at scale.
- Not in scope: the audit of the labels (a new session, the owner's wish), the choice of judge and floor (step 6), a whole-story merge prompt, a level of situations above stories (its own brainstorming).

Assumptions written into the design: one example in abstract roles only; the guide of `cluster label` gets the same rule; the audit of all labelled pairs against the rule comes before the story study reads them; a test checks the prompt for Cyrillic letters and real names.

Risks named: abstract words may confuse a cheap judge, and examples are not added without the owner; the series rule can grow wide, "same kind" is its guard; the labels were given under the earlier guide.

Brainstormed and sent to its own session: a level of ongoing situations above stories, such as a war since 2022, in five approaches (`TODO.md`, `## Discovered`); the owner chose to finish the prompt first, as it does not depend on that level.

### ADR-214 — The story prompt holds no time rule; the 90-day close is the only limit · accepted

**Short:** The prompt says nothing about days between the happenings of a series; a story closes after 90 quiet days (ADR-195), so a happening months after a quiet story starts a new one, and two waves a month apart against one target join one story; the owner's choice of 2026-10-19, against a fixed number made from one case; supersedes ADR-210. Rejected: 7 days in the prompt (a number from the one Yandex chain, and the judge counts days from two shown dates); a vague word such as "closely" (each answer depends on the judge's reading, and nothing measures it).

### ADR-215 — The subject decides a story, not the actor; a series against one target is one story · accepted

**Short:** A story holds its subject and everything that develops from it, whoever acts: plans, rumours and announcements of it, what happens to it, what changes in it, what follows from it, and how others judge it or decide about it (a critics' score of a game is in the game's story, so the owner's `s` on the Control Resonant pair stands); another story is another instance of the same kind, a new action of an acting entity on its own subject even as a reply, or a subject that only shares an entity, a place or a field; happenings of the same kind aimed at the same target, with their effects, are one story, an event per happening, the general form of ADR-205; the owner's choices of 2026-10-19; supersedes in part ADR-194 ("another main actor, also in a reply, is another story") and ADR-205 (attacks only, over a few days). Rejected: the actor decides, as ADR-194 read (a critics' score and many effects split off, against the owner's labels); an ongoing situation as a subject with no limit (a war or sanctions becomes one huge story; that level is the keywords or a later layer); no series rule (the attacks on one target become separate stories, and an effect that names no attack fits none of them; the reader sees them only through a keyword).

### ADR-216 — The labels audited against ADR-215; 45 corrected lines · accepted

**Short:** All 520 labelled pairs were read by hand against ADR-215, two sentences each, no model call (`eval/gold/audit_2026-10-19.md`): 30 disagreed with the rule and 20 were doubtful; the owner accepted every proposed change on 2026-10-19, appended as 45 new lines with the round of the pair, as the corrections of ADR-205 and ADR-206; the six guide pairs, proposed in two directions, take one reading: an official prompting guide for a model is the company's own new subject, not the model's story (`different`), so only 1.74 changes. Rejected: the guide in the model's story (`story`; it follows from the release, but it is a new action of the company on its own subject, and "when unsure, false" favours the split). The 21 changes of rounds 1 and 2 reach the event study only (`TODO.md`, `## Discovered`).

### ADR-217 — The dry runs price only what they would pay for · accepted

**Short:** Decided by the model (Jev 0.68): `canon run --dry-run` prices only the posts with no answer in the cache and prints how many are cached, as `cluster build --dry-run` already does for the first model; `cluster build --dry-run` prints "not priced" for a stage that has no paid `llm_calls` row and a price of 0 from the price table, instead of $0.0000. Rejected: a new estimate of the second model's call count and time.

### ADR-218 — Dropped: round 3 holds only 4 `s` labels · accepted

**Short:** Decided by the model: dropped; round 4 was drawn and labelled after round 3 for the story question, the story study reads rounds 3 and 4 together, and ADR-207 decided that round 4 is enough, so the 4 `s` labels of round 3 alone measure nothing the study relies on. Rejected: a round 5 now (ADR-207 keeps it possible after step 4).

### ADR-219 — The arbiter keeps one order of a pair · accepted

**Short:** Decided by the model (Jev 0.71): nothing changes now; the study and the build both put the earlier post first, so any position bias is inside the cut the study measured, in the order the build uses. Rejected: a study run with the items swapped (a new study flag and paid calls for a bias the fixed order already holds constant).

### ADR-220 — Every command replaces a character its output cannot show · accepted

**Short:** Decided by the model: `main` in `cli.py` sets `errors="replace"` on standard output once, for every command, and the same lines leave `cmd_cluster_label`; a background run with its output in a cp1252 file can no longer end on a Cyrillic letter. Rejected: the setting in `cluster add` and `cluster build` only (the next command that prints a sentence repeats the crash).

### ADR-221 — One document lists the commands the owner runs · accepted

**Short:** One file, `docs/epics/commands.md`, lists every command of `cli.py` and every check the owner runs (`alembic upgrade head`, the key check, the four checks), per group, each with what it does, when to run it, one example line, whether it calls a model, and a link to its epic; `README.md` links to it, and every task that adds or changes a command updates it; the owner's choice of 2026-10-20. Rejected: richer `--help` texts only (the owner asked for one place in the epics).

### ADR-222 — `channel_stats.median_views` stays until the ranker design · accepted

**Short:** Nothing changes: ADR-163 kept the other nine columns of `channel_stats`, the table is empty and nothing reads the column, so the ranker design decides its fate; the owner's choice of 2026-10-20. Rejected: dropping the column now by a migration.

### ADR-223 — The paid story study asks the four judges with the most OpenRouter traffic · accepted

**Short:** Step 6 splits in two: 6a runs `cluster study --schema canon_v7 --stories --arbiters` once with `--max-usd 2.00` and writes its output to a file for the owner; 6b, the replay of `canon_v7` with a story stage and its file, waits for the owner's choice of stage and floor; the study asks four candidates, not six: the four models with the most tokens on OpenRouter in the 30 days to 2026-10-22, by the Data API `datasets/rankings-daily` read with the project key (DeepSeek V4.1 Flash about 125 trillion, Jev 1.13 about 13, Gemini 3.8 Flash about 8.4, Qwen3.8 Flash about 2.3; Qwen3.7 Flash under 1, out of the top 50 on 14 of the 30 days); Qwen3.8 Flash runs without thinking; `story_judge_qwen37` and `story_judge_qwen38_thinking` leave `STORY_CANDIDATES` and `configs/models.yaml`; the owner's choices of 2026-10-23; changes the six candidates of step 5; changed by ADR-224: Jev 1.14 and the DeepSeek snapshot of 2026-10-17 take the places of Jev 1.13 and the snapshot of 2026-09-10; changed by ADR-225: Gemini 3.8 Flash leaves the study. Rejected: all six candidates (the owner's rule of traffic); Qwen3.8 Flash with thinking (a thinking story judge does not fit the time of a month at full scale, "Cost and time at scale"); both Qwen3.8 stages, five judges (it measures a judge that cannot be used at scale).

Understanding summary, confirmed 2026-10-23:

- What: the paid part of step 6, the story study on `canon_v7`, and one file for the owner.
- Why: the story stage and `story_floor` cannot be chosen without real answers of the judges.
- For whom: the owner, who reads the numbers and chooses.
- Constraints: the key ending `8c8` only; a ceiling of $2.00; cost and time a month at full scale beside accuracy.
- Success: each of the four judges measured, or reported as not measured; the file ends with what the owner decides.
- Not in scope: the replay with a story stage (6b), any change of the prompt or of a setting.

Assumptions written into the design: expected cost well under $1 (about 300 labels, four judges, the dearest about $0.0004 a call); no change of code beyond the candidate list; a failed study or a judge failing on most calls is reported, not repaired; a judge with over 10% failed calls is "not measured" (ADR-171); the study proposes nothing; `commands.md` does not change, as no command changes.

Risks named: few `s` labels (4 in round 3, 50 in round 4), so the intervals between judges are wide; the answers of Jev differ a little from run to run, which matters near the cut of 0.5; traffic is not accuracy, so the rule can leave out a judge that would have been better.

### ADR-224 — The story study asks the newest Jev and the newest DeepSeek V4.1 Flash · accepted

**Short:** In the story study only, `story_judge_jev114` (`typesafe/jev-1.14`, TypeSafe, released 2026-10-14) takes the place of `story_judge_jev113`, and `story_judge_deepseek41_1017` (`deepseek/deepseek-v4.1-flash-1017`, the snapshot of 2026-10-17, DeepInfra) the place of `story_judge_deepseek41`; each new stage has the settings of the one it replaces, key for key, and the old stages leave the study; new price rows from OpenRouter of 2026-10-23: Jev 1.14 $0.042 in, $0 out, the same as Jev 1.13; the DeepSeek snapshot at DeepInfra fp8 $0.098 in, $0.294 out, $0.00294 cached, against $0.14, $0.42 and $0.0042 of the snapshot of 2026-09-10; the plain slug `deepseek/deepseek-v4.1-flash` still resolves to the snapshot of 2026-09-10 (OpenRouter `canonical_slug`), so the new one is named by its own slug; the arbiter, `dedup_arbiter`, the second try of the canonicalizer and every other stage keep their models; the owner's choice of 2026-10-23; changes ADR-223. Rejected: the versions the step-5 stages pin (the owner asked for the newer ones); moving the arbiter and the canonicalizer too (not asked; it would change the stored builds).

### ADR-225 — The story study asks three judges: no Gemini 3.8 Flash · accepted

**Short:** `story_judge_gemini38` leaves `STORY_CANDIDATES` and `configs/models.yaml`; the story study asks Jev 1.14, DeepSeek V4.1 Flash of 2026-10-17 and Qwen3.8 Flash without thinking; the owner's instruction of 2026-10-23, "drop Gemini", given while the run of step 6a was asking Qwen3.8 Flash; that run was stopped before its first Gemini call, after 339 answers of Jev, 339 of DeepSeek and 168 of Qwen3.8 for about $0.03, all in the cache; the study then ran again from the start, so the file holds one whole run of the three judges; changes ADR-223. Rejected: the four judges of ADR-223 (the owner's instruction).

## Classification

### ADR-018 — Four facet axes · accepted

**Short:** Four facet axes: `domain` (max 3), `industry`, `event_type` (single), `geo` (single); English slugs; the LLM assigns them inside the canonicalizer call. Rejected: a flat tag list; entity-level values such as "LLM" as facets. Superseded in part by ADR-125: free keywords and computed groups replace `domain` and `industry`; `event_type` and `geo` stay.

### ADR-019 — Per-assignment confidence · accepted

**Short:** Each facet assignment has a confidence; `topics.min_confidence` sets the bar per topic. Superseded for subjects by ADR-125: the share of an item's keywords in a group takes its place; it stays for `event_type` and `geo`.

### ADR-020 — Vocabulary grows only through an admin decision · accepted

**Short:** The vocabulary grows only by an admin decision, after ≥5 items from ≥3 channels in 14 days; the model only proposes, into `tag_candidates`. Superseded for subjects by ADR-125: keywords and groups grow with no admin decision; the rule stays for `event_type` and `geo`.

The model must choose from the live vocabulary. Anything else goes to
`proposed_tags` with a justification and accumulates in `tag_candidates`.
Promotion requires ≥5 items from ≥3 distinct channels within 14 days, **and** an
admin decision. Model output is normalized through `tag_aliases` before writing.

Phase 3 starts collecting the evidence (ADR-064, ADR-066): the canonicalizer writes
`tag_candidates` and `tag_candidate_items`, and recomputes the two counts on every run so a
replay cannot inflate the threshold. The queue, the decision and the backfill stay phase 8.

### ADR-021 — Near-duplicate check before promotion · accepted

**Short:** Before promotion a candidate is compared with existing facet values; a near-duplicate becomes an alias; an accepted value gets a mandatory backfill. Superseded for subjects by ADR-125: nothing is promoted there, and the join replaces the backfill.

### ADR-064 — An unknown domain becomes `other`, never a dropped post · accepted

**Short:** An unknown domain becomes `other`, with the model's proposal in `tag_candidates`; fallbacks: `event_type` → `other`, `geo` → `global`, `industry` → dropped. Rejected: dropping or filtering off-topic posts (loses information, hides filter mistakes); forcing a wrong domain. Superseded in part by ADR-125: the `domain` and `industry` fallbacks end with those axes, and an item with no fitting subject has no group; no post is dropped, as before.

`domain` gains a twelfth-plus-one value, `{slug: other, label_ru: "Другое"}`. When the
canonicalizer wants a domain the live vocabulary does not have, the item is assigned
`other` and the model's own proposal goes to `tag_candidates` alongside it. The post is
never dropped and never forced into a wrong domain. Each axis gets a defined fallback:
`domain` → `other`, `event_type` → `other` (already present), `geo` → `global`,
`industry` → the value is dropped, since that axis is allowed to be empty.

**Why this was not already true:** `event_type` had an `other` escape hatch from the
start and `domain` did not, although `domain` is equally required. Nothing in ADR-018
said what to do when none of the twelve tech domains fit.

**The measurement that forced the question.** On the frozen corpus, the three largest
channels — `whackdoor`, `provod`, `technomotel` — are 41% of all 1,839 posts, and much
of what they publish is not tech news: an Emmy sweep for an Apple series, a Viking metal
festival in Norway, a Genshin stress-ball figurine, a Smeshariki K-pop single. In a
random sample of 16 posts with text, about 6 were tech or AI news. None of ai, software,
hardware, chips, telecom, crypto, robotics, biotech, space, energy, transport or science
describes a music festival. `industry` has `media` and `gaming`, but it is optional and
cannot stand alone.

**Why keep them rather than filter them out.** A filter at canonicalization time throws
away information that cannot be recovered without paying the LLM again, and it hides its
own mistakes: an event missing from a digest looks like a clustering failure rather than
a filter that was too eager. Marking them keeps the corpus whole, makes the share
countable, and turns the model's repeated proposals into evidence about what the
vocabulary is missing. This is the shape ADR-014 already uses for ads — flagged and
penalized downstream, never dropped from storage.

**No migration.** `facet_values.slug` is a plain text column with a uniqueness
constraint per axis and no CHECK, so a new value is a `configs/facets.yaml` edit plus a
re-seed.

**The cost, recorded rather than resolved.** Roughly 900 items will carry `domain=other`.
They share the vector space phase 5 clusters over and they sit in every phase 7
denominator, so phase 5 will most likely need a `domain != other` filter on its
clustering input. That is a phase 5 decision and this entry does not make it.

**ADR-020 is unchanged.** The model proposes; it never writes a new value. Promotion
still needs ≥5 items from ≥3 channels within 14 days *and* an admin decision. A future
sub-system that populates the vocabulary more automatically would have to amend ADR-020
first; the evidence phase 3 collects is the same either way.

*(Accepted 2026-09-29, from the phase 3 brainstorming session. Extends ADR-018; leaves
ADR-020 and ADR-021 intact.)*

### ADR-022 — Channel identity is the canonical username · accepted

**Short:** Channel identity is the canonical username from `data-post`, lowercased; alternates go to `channel_aliases`.

### ADR-023 — Channel role is derived, reviewed, and never gates ingestion · accepted

**Short:** Channel role is derived from 30-day counters plus one LLM profile pass per month, reviewed by the admin, and never gates ingestion. Rejected: a hand-set label (goes stale); gating ingestion by role (stops the data that would overturn it).

## Query and output

### ADR-024 — Query resolution runs two paths · accepted

**Short:** Query resolution runs two paths: a facet filter where the query maps cleanly, vector search always, then merge and re-rank.

### ADR-025 — Cache-miss policy · accepted

**Short:** Cache miss: ~10 catalogue topics; above a confidence threshold serve the cached digest, below it build an ad-hoc digest from the vector path, rate-limited; every query is logged to `topic_demand`.

### ADR-026 — Digest format · accepted

**Short:** Digest format: week 7±2 items of 90–130 words, day 4±1 items of 60–80 words; at most three extra links; rendered output capped at 3,800 characters.

### ADR-027 — Periods: day and week only; week is rolling · accepted

**Short:** Periods are day and week; the week is a rolling 7 days rebuilt daily, plus a Monday edition. Rejected: monthly digests in v1 (deferred).

### ADR-028 — Validator normalizes before matching · accepted

**Short:** The validator matches names and numbers against the skeleton over normalized forms: lemmas, numerals, transliteration. Rejected: plain substring matching (false alarms).

## Infrastructure

### ADR-029 — Polite scraping · accepted

**Short:** Polite scraping: one global token bucket at ~0.3 req/s, a per-host circuit breaker on throttle signals, a daily request budget. Rejected: per-channel parallelism; UA rotation (evasion).

One **global** token bucket at ~0.3 req/s, not per-channel parallelism — a full
sweep of 14 channels takes ~45s. HTTP/2, one connection pool, a plain realistic
user agent, `Accept-Language: ru`. No UA rotation.

Throttle detection reads `fetch_log`: HTTP 429 or 403; **a 200 that parses to zero
posts** (soft block); response time above 3× the rolling median; a `?before=`
cursor returning an identical page. Any of those trips a per-host circuit breaker
held in Redis — exponential backoff with jitter from 60s, capped at 30 min, plus an
alert to the admin. A hard daily request budget in config prevents a bug from
hammering the source. Corpus backfill runs once, overnight, at 1 req/5s.

**Why no UA rotation:** that is evasion posture, and it is the wrong relationship to
have with the source.

A fifth signal, for a fetch that gets no response at all, is added by ADR-050.
The response-time signal no longer trips on its own: ADR-057 requires three slow
fetches in a row, for the same reason ADR-050 requires three silent ones.

*(Raised as Q7; accepted 2026-09-24.)*

### ADR-030 — Crawl and snapshot cadence · accepted

**Short:** New-post sweep every 30 min per channel; a 10-min worker batches due metric snapshots by channel. Amended by ADR-155: every stored page also writes its samples, so the worker is not the only writer. ADR-158: the worker is phase 9 work.

New-post sweep every 30 min per channel. A worker every 10 min finds posts whose
+1h/+6h/+24h/+72h mark has come due and batches them by channel — one page fetch
covers up to 20 posts, so many due snapshots collapse into one request. Subscriber
count is taken from the page header on the day's first fetch, at no extra cost.

**Measured basis:** the busiest channel in the corpus posts ~54 times a day, and a
page holds 5–20 posts, so a 30-minute sweep cannot miss posts.

That holds for an unbroken cadence only. A sweep that stops early, or the first one after
a pause, is covered by ADR-106.

### ADR-031 — Page size is never assumed · accepted

**Short:** Pagination follows observed message ids; page size is never assumed.

### ADR-032 — Post text excludes nested text nodes · accepted

**Short:** Post text is extracted inside each message container and excludes nested link-preview and reply-quote text.

### ADR-033 — LLM provider and model pinning · accepted

**Short:** OpenRouter; models pinned to dated versions; provider pinned with `allow_fallbacks: false`; every call logged to `llm_calls`; an `LLMProvider` interface. Rejected: floating aliases; unpinned providers (8× price spread, some without structured outputs). Amended by ADR-069 for the canonicalizer.

### ADR-034 — No batch endpoints in v1 · accepted

**Short:** No batch endpoints in v1; the interface stays batch-capable. Rejected: batch now (dearer on the cheap tier, 24h SLA).

### ADR-035 — Stack · accepted

**Short:** Stack: Python 3.12+, aiogram 3, Postgres + pgvector, Redis, arq, Docker Compose, httpx + selectolax, FastAPI + SQLAdmin; enum-like columns are text with CHECK; SQLAlchemy `<2.1`; no `.python-version`. Rejected: APScheduler; Go for the scraper; native PG enums.

### ADR-044 — Local service lifecycle and the port variable · accepted

**Short:** `postgres` and `redis` restart `unless-stopped`; `app` does not. `POSTGRES_PORT` is read twice, so free the host port rather than change the variable.

### ADR-045 — `mypy --strict` is a gate on `src/meshbowl`, and JSONB types follow their producer · accepted

**Short:** `mypy --strict` on `src/meshbowl` is a gate; a JSONB column takes its producer's type, else `dict[str, Any]` with the phase that will tighten it. Rejected: per-module `strict = false`; guessed shapes for unbuilt phases; `tests/` in the gate.

### ADR-046 — The decision log lives in `docs/epics/` · accepted

**Short:** The decision log lives at `docs/epics/decision-log.md`. Rejected: `docs/decisions.md` (the workflow skills read `docs/epics/`).

### ADR-048 — A content hash decides when a stored post changed · accepted

**Short:** `posts.content_sha256` over the parsed content fields decides when a stored post changed; a new hash resets `canonicalized_at`; a NULL stored hash is only filled in. Rejected: `raw_html_sha256` for this (moves with view counts); capturing the `edited` label (no timestamp).

### ADR-049 — The collector writes `is_ad` and `erid` · accepted

**Short:** The collector fills `is_ad` and `erid` by scanning text and links for an `erid` token. Rejected: a legal-disclosure text rule (adds nothing); text only (misses half the ads); detection in an adapter.

### ADR-050 — Silence is a throttle signal, after three in a row · accepted

**Short:** A fetch with no response counts per host; the third in a row trips the breaker as `no_response`; `throttle_signal` is written only on the tripping fetch. Rejected: trip on the first failure (noise skips the sweep).

### ADR-051 — The parser repairs Telegram's double-escaped hrefs · accepted

**Short:** The parser unescapes each `href` one further level, because `t.me/s` double-escapes `&`. Nothing else about a link changes. Rejected: touching the forward href (no query string there).

### ADR-056 — `db/models.py` declares every index, and a test proves the migrations agree · accepted

**Short:** `db/models.py` declares every index, also raw-SQL ones; a test compares `alembic upgrade head` with the models. Rejected: excluding the index in `env.py` (models stay wrong); `alembic check` as a manual step.

### ADR-057 — A slow page is a throttle signal, after three in a row · accepted

**Short:** A slow page trips the breaker only after three in a row (`detection.slow_consecutive`); slow fetches stay out of the baseline; the capture manifest records `duration_ms`. Rejected: an absolute millisecond floor; one shared threshold with silence; a signal on a non-tripping fetch.

### ADR-059 — The check list names the commands, not a test count · accepted

**Short:** The check list names the commands, not a test count; the count lives in `CHANGELOG.md`. Rejected: a count in `CLAUDE.md` (drifted); a machine-checked floor (guards nothing new).

### ADR-060 — A tolerated silent fetch logs at warning, a tolerated slow one at info · accepted

**Short:** A tolerated silent fetch logs at warning, a tolerated slow one at info, because only the silent one loses the rest of a channel. Rejected: one helper for both; both at one level; a signal on the tolerated fetch.

### ADR-065 — The LLM cache is a provider decorator, and every call is logged · accepted

**Short:** The LLM cache is a `CachedProvider` decorator; every call writes one `llm_calls` row, cache hits too; only validated answers are cached; prices live in one map keyed by model id. Rejected: a cache inside the provider or inside each stage; the provider's reported cost. Amended by ADR-146 and ADR-147: the billed cost is stored beside the table cost as a check, and a price row holds a price for cached input. Amended by ADR-150: the one row of a retried call holds the sum of its attempts.

### ADR-066 — A canonicalization run is concurrent, capped in dollars, and replaces per post · accepted

**Short:** `canon run` sends 8 requests in flight, stops at `--max-usd`, replaces news per post in a transaction, and recomputes tag-candidate counts. Rejected: sequential calls (90 minutes); replace per snapshot (wipes other channels); incremented counts. Amended by ADR-076: the 8 are a sliding window, not groups.

### ADR-067 — Ruff is in the gate, and the formatter leaves Markdown alone · accepted

**Short:** `ruff check .` and `ruff format --check .` are in the gate; `line-length = 100`; the formatter skips `*.md`. Rejected: lint only; dropping ruff; formatting Markdown; a hook or CI. Amended by ADR-068.

### ADR-068 — Cyrillic is allowed to look like Latin · accepted

**Short:** `allowed-confusables` lists the 23 Cyrillic lookalike letters; RUF001–RUF003 stay on. Rejected: rewording the words; ignoring the rules outright; escaping each letter.

### ADR-069 — The canonicalizer runs Qwen3.7 Flash with thinking off · accepted

**Short:** The canonicalizer runs `qwen/qwen3.7-flash` on Alibaba with reasoning off; the pin is provisional and has no dated version; the price table was re-verified. Rejected: DeepSeek V4 Flash (reasoning tokens, $10.62 per corpus); a `max_output_tokens` cap alone; raising the cost criterion. The provisional status ends with ADR-095, and ADR-094 adds a second model for posts with an unverified quote.

### ADR-070 — A response is bounded in tokens and in time · accepted

**Short:** A response is bounded: 4,000 output tokens and 120 s for the canonicalizer; truncation is not retried; the cap is in the cache key. Rejected: the cap alone; the deadline alone; a lower read timeout; fewer attempts.

### ADR-071 — The fragment is mandatory, and the match tolerates typography · accepted

**Short:** `fragment` is required and non-empty; a null now means the quote failed verification; the match normalizes typography and stays an exact substring; the model's text is stored. Rejected: null as a legal answer; a fragment derived in code; whitespace-only matching; a fuzzy match; `maxLength`.

### ADR-072 — Where Qwen3.7 Flash fails, three other configurations are recorded, not used · accepted

**Short:** `canon probe` re-asks three other configurations on posts that fail two SQL gates and writes the answers to a committed file under `eval/probes/`; nothing goes to `news`; `reasoning` joins the cache key. Rejected: thinking as a production fallback; a full-corpus A/B; probe answers in the database.

### ADR-073 — Instructions are English, the post keeps its language · accepted

**Short:** Canonicalizer instructions are English; the post and `canonical_sentence` keep the post's language; the vocabulary shows slug plus `label_en`; the quote is one contiguous span. Rejected: sentences always Russian or always English; bare slugs; Russian labels; a per-language vocabulary; Jev for facets. Its "no schema text" part is superseded by ADR-074. Its "rule 3 names no language" part is superseded by ADR-111: the model translated about 1.6% of sentences into English.

### ADR-074 — The schema text stays in the prompt · accepted

**Short:** The JSON schema text stays at the end of the system prompt, compact, about 420 tokens a call. Rejected: no schema text (empty `domain` on most items); `minItems: 1` (not measured); a rule line naming `domain`; accepting the empty axis.

### ADR-075 — The test database is dropped and recreated every session · accepted

**Short:** The test database is dropped with `WITH (FORCE)` and recreated every pytest session. Rejected: rebuilding the `public` schema; rebuilding only on detected drift; building it with `alembic upgrade head`.

### ADR-076 — `canon run` keeps a sliding window of calls, and an entity's name ignores order · accepted

**Short:** `canon run` replaces each finished call at once, up to `concurrency` open, and writes posts in finish order; an entity's display name is the spelling that sorts first in code-point order; at the dollar ceiling open calls are awaited and discarded. Rejected: groups of 128 (ceiling overshoot up to 127 calls); a window with writes buffered into list order (unbounded buffer, most code); accepting display names that differ between cold runs (noise in run diffs); cancelling open calls at the ceiling (pays for an answer and loses it).

### ADR-077 — A tag candidate's text ignores write order · accepted

**Short:** A pending tag candidate keeps the `proposed_label_ru` and the `justification_ru` that sort first in code-point order, each field picked separately; a decided candidate's text is frozen. Rejected: the text of the earliest post (the upsert must compare post dates); storing every proposal's wording (a migration for a screen that does not exist); leaving first-seen (text differs between cold runs); keeping the two fields as a pair from one proposal (a pair can have an empty half, more logic).

### ADR-078 — The prompt drops the channel's own promotion links, and a rule covers the signature · accepted

**Short:** `build_user_prompt` drops links to the post's own channel, every invite link and every boost link; rule 9 says a footer or signature is not news and the publishing channel is not the actor, except an organisation speaking about itself; stored text and `posts.links` are unchanged. Rejected: links only (both wrong sentences come from the text signature); cutting repeated signature lines in code (depends on the channel's other posts, so cache keys drift and replay is no longer free); a hand-kept signature list per channel (maintenance for ~40 channels); leaving it and amending the epic.

### ADR-079 — The dry-run output estimate is the measured mean · accepted

**Short:** `ESTIMATED_OUTPUT_TOKENS_PER_POST` becomes the mean output tokens of the non-replayed successful canonicalizer calls of the latest full run (`canon_v3`), with the source and date in its comment. Rejected: keeping the flat 350 (prices the corpus about 1.6x high against the 220 measured in `canon_v1`); a per-post model of the distribution (not needed for an estimate).

### ADR-080 — `llm_call_failed` logs the attempts actually made · accepted

**Short:** `llm_call_failed` reports the number of attempts the call made, not `MAX_ATTEMPTS`. Rejected: leaving the constant (a truncated response is not retried since ADR-070, so a one-attempt failure read as three).

### ADR-081 — The empty-answer share is the corpus, not rule 2 · dropped

**Short:** No work on the 26% of posts that return an empty array: a sample of 40 of the 468 held memes, jokes, ads and channel promotion with at most three arguable news posts, as the canonicalizer epic records, and rule 2 stays. Rejected: a counter for "wrongly empty" (nothing mechanical can tell it apart); changing rule 2.

### ADR-082 — Replay converges on the third run, and the note in `PLAN.md` is enough · dropped

**Short:** The phase 3 criterion is not reworded: `PLAN.md` already records that replay is free and byte-identical from the third run, because a failed call is never cached and a cap failure is not deterministic (15 of 16 recovered in pass 2). Rejected: caching failures (loses the recovery); rewriting the criterion of a closed phase.

### ADR-083 — Byte-identical posts are a recorded measurement, not work · dropped

**Short:** 15 of 1,836 posts (0.8%) share their exact text with another post in the frozen corpus and still become separate items, since `content_sha256` carries the permalink; this is evidence for the hard-dedup stage of ADR-015 and needs no work now. Rejected: a queue entry for it (a measurement, not a defect).

### ADR-084 — The 4% prompt-cache share of `canon_v1` is no longer true · dropped

**Short:** The provider's prompt cache served 4% of input tokens under the Russian prompt of `canon_v1` and 56% under the English prompt of `canon_v2`, so the "cache almost never engages" finding is closed; the unexplained cause stays with the `canon_v2` entry in `## Discovered`. Rejected: an explicit cache marker in the request body (nothing to fix at 56%).

### ADR-085 — The unused `industry` axis is one fact with the `domain` leak · dropped

**Short:** The "0 `industry` rows in `canon_v1`" entry is closed as a duplicate: the `canon_v2` entry on `industry` values written into `domain` (298 claims, one `industry` row) carries the same fact with its cause, and stays in `## Discovered` as `[design]`. Rejected: keeping both entries (one fact in two places).

### ADR-086 — Jev for facets stays rejected · dropped

**Short:** No work on moving facet assignment to Jev: ADR-073 already rejected it, and ADR-018 keeps the facets inside the canonicalizer call. Rejected: reopening it on a three-post measurement (Jev writes no text, so `proposed_tags` of ADR-020 would still need the call).

### ADR-087 — `canon run` charges every paid call · accepted

**Short:** `Canonicalize` charges the budget for every call it absorbs, before the failure checks, so the reported cost and `--max-usd` include failed and rejected calls. Rejected: charging only accepted answers (read 6% low in `canon_v2`: $0.1308 reported against $0.1393 in `llm_calls`); charging the calls discarded at the ceiling (ADR-076 leaves them unlogged and uncharged).

### ADR-088 — The cause of the 56% prompt-cache share is not pursued · dropped

**Short:** The provider's prompt cache serves 56% of input tokens on the English prompt and nothing is broken, so the unknown cause is not investigated; ADR-084 holds the numbers. Rejected: a study of the provider's cache (no decision depends on it).

### ADR-089 — Dates written by a run are UTC dates · dropped

**Short:** The entries dated 2026-10-04 while the local clock read 2026-10-03 18:51 are correct: the machine is on Pacific time, the code stamps with `datetime.now(UTC)`, and 18:51 PDT is 01:51 UTC the next day. Rejected: rewriting the dates to local time (the probe file name carries the same UTC date).

### ADR-090 — `canon run` also prints the totals of the whole schema · accepted

**Short:** After the pass line, `canon run` prints one line read from the schema: all items, the verified share and the `domain=other` share; the pass line and `CanonReport` keep their per-pass meaning. Rejected: leaving it (pass 2 of `canon_v3` printed "12 items, 91.7% verified" for 13 retried posts while the schema held 1,575 items at 93.2%, found only by SQL); making the pass line cumulative (a cache hit is still a post of this pass, and the per-pass cost and call counts are what a retry is judged on).

### ADR-091 — The forward share of `cyberpolice_rus` waits for the role queue · dropped

**Short:** No work on `cyberpolice_rus` being 40% forwards: the figure is 4 of 10 posts on one sampled page, and the channel-role queue of phase 8 measures every channel on real counters. Rejected: a queue entry until then (nothing can be decided from ten posts).

### ADR-092 — Forward origins as a discovery list is already in `PLAN.md` · dropped

**Short:** The entry on forward origins pointing outside the corpus (e.g. `lapshamedia`) is closed as a duplicate: phase 9 of `PLAN.md` already grows the corpus toward the ~40 channels of ADR-013 "seeded from observed forward origins". Rejected: keeping both (one fact in two places).

### ADR-093 — `corpus load` writes the aliases of its channels from the seed file · accepted

**Short:** `corpus load` files, for every channel found in `posts.jsonl`, the aliases `configs/channels.yaml` lists under that canonical username, after all channels are resolved, with and without `--schema`; a name clash or an unreadable seed file fails the load and writes nothing; the output line prints the aliases held and the aliases created. Rejected: aliases recorded in the manifest (a new manifest version and a hand edit of two read-only snapshots, ADR-061, for 2 aliases and 4 posts); `seed-channels --schema` as a separate step (a forgotten step fails silently, which is the defect); skipping a clashing alias with a warning (the same silent defect, raised in review).

### ADR-094 — A post with an unverified quote gets a second try on DeepSeek V4.1 Flash · accepted

**Short:** In `canon run`, a post whose first answer holds an item with an unverified quote is asked again, same prompt, on `deepseek/deepseek-v4.1-flash` (stage `canonicalizer_retry`, DeepInfra, reasoning off); the second answer replaces the first only when it has at least one item and every quote verifies, otherwise the first is stored as today. Rejected: a second try also for long empty posts (DeepSeek's items there are mostly brand promotion, about 5 real news posts of 43); DeepSeek for the whole corpus (4 to 5 times the price on every post, which does not hold at 200+ channels); accepting a second answer that is merely better (no rule for "better" without hand labels).

### ADR-095 — The model comparison is closed: Qwen3.7 Flash with thinking off stays · accepted

**Short:** The canonicalizer's first model stays `qwen/qwen3.7-flash` with reasoning off, and the pin of ADR-069 is no longer provisional; the probe file of ADR-072 was the evidence and no full-corpus A/B is run. Rejected: reasoning on (40 of 113 gate 1 posts fixed, 11 times the output tokens, three calls at the 8,000-token cap); Qwen3.8 Flash (98 of 113, weaker than DeepSeek V4.1 Flash at a similar price); a full-corpus run of DeepSeek V4.1 Flash (about $0.66, declined by the owner: the price does not hold at 200+ channels); a run of both challengers (about $1.30).

### ADR-096 — Cheaper endpoints for the second try are measured before any switch · accepted

**Short:** The second try of ADR-094 ships on DeepInfra, the endpoint the probe measured; up to three cheaper OpenRouter endpoints of `deepseek/deepseek-v4.1-flash` with structured outputs are then run on the same posts and recorded, and the owner picks the provider from that table. Rejected: starting on the cheapest endpoint (quantization differs per host and is undisclosed, ADR-033, and no cheaper endpoint has answered a single post); skipping the test (requested by the owner, and the endpoints span 0.003 to 0.45 in and 0.18 to 3.12 out).

### ADR-097 — A second call at the 4,000-token cap is not handled · dropped

**Short:** No work on second calls that hit the 4,000-token cap, are billed in full and give nothing: on `deepseek/deepseek-v4.1-flash` it happened 0 times of 107 at DeepInfra, the endpoint the second try stays on (ADR-096), against 9 at InferenceNet ($0.0111 of $0.0238) and 8 at Sail Research, measured 2026-10-04; ADR-070 already says truncation is not retried. Rejected: a lower cap or a retry for the second call (nothing to fix on the endpoint in use).

### ADR-098 — Endpoints are compared by cost per call, not by price per token · dropped

**Short:** No work on endpoints of one model counting tokens differently: for the same 105 second calls DeepInfra billed 152,053 input tokens and Decart 218,518, measured 2026-10-04, so a price per token alone does not compare two endpoints and any later comparison uses the billed cost of the same calls; the endpoint choice of ADR-096 is made and no open decision depends on it. Rejected: a queue entry until the next comparison (the fact and its numbers are held here).

### ADR-099 — Phase 4 embeds the whole frozen corpus and runs one channel live · accepted

**Short:** Phase 4 is done when every item of `canon_v4` has a vector and one channel's week has gone `sweep` → `canon run` → `embed run` in `public`; the owner's choice. Rejected: the frozen corpus only (the live path on the working database stays unproven until phase 9); one live channel only, as `PLAN.md` said (phase 5 would have to embed the corpus before it could start).

### ADR-100 — `embed run` is its own command, with a fixed list and a commit per batch · accepted

**Short:** `embed run [--schema] [--channel] [--limit] [--refresh]` embeds items whose vector is null or whose label `IS DISTINCT FROM` the configured one; the id list is read once at the start; each batch is an `UPDATE` by id and its own commit; nothing in scope loads no model and exits 0; a vector of the wrong size, with a non-finite number or not of length 1 stops the run and writes nothing of its batch. Rejected: a command that chains crawl, canonicalize and embed (the schedule is phase 9); re-reading the scope per batch (`--refresh` would not end); skipping a bad vector (a wrong vector stored is worse than a stopped run); a worker thread for the model call (nothing else runs on the loop).

### ADR-101 — The embedder is local, its revision is pinned, and the label carries all that changes a vector · accepted

**Short:** Qwen3-Embedding-0.6B runs through `sentence-transformers` from the optional `embed` extra, on CPU until a CUDA `torch` is installed; the Hugging Face revision `97b0c614be4d77ee51c0cef4e5f07c00f9eb65b3` is pinned in `configs/models.yaml`; `news.embedding_model` holds `model@<12 characters of the revision>`, and anything that later changes a vector joins that label; the loaded model is annotated `Any` so `mypy --strict` reads the same with and without the extra. Rejected: an embeddings API (a cost and a network call per item for a model that runs locally); the model name alone as the label (two revisions in one schema would be a mixed corpus no query shows); a CUDA build now (the corpus is 1,593 short sentences); the libraries as hard dependencies (about 4 GB for every checkout).

### ADR-102 — Every item is embedded, with no instruction text · accepted

**Short:** `embed run` embeds every item, `domain=other` included, and puts no task hint in front of the sentence. Rejected: leaving `other` out (it would decide a phase 5 question early, ADR-064); a hint now (no labelled pairs exist to measure it against; phase 5 may test one, and the label rule of ADR-101 keeps the change visible).

### ADR-103 — Vectors live only in the database, and replay is not byte-identical · accepted

**Short:** `canon export` does not carry vectors and is unchanged by embedding; the replay criterion for this stage is that a second run embeds nothing. Rejected: vectors in the export (about 1,024 floats per item in a file kept byte-stable, for data a run rebuilds); byte-identical vectors as a criterion (float results differ in the last digits between devices and library versions).

### ADR-104 — Soundness is measured on linked pairs, and the real-model test runs on request · accepted

**Short:** After the corpus run, the median cosine of the cross-channel item pairs whose posts share a non-`t.me` link (192 pairs on 2026-10-04) must be above the median of all cross-channel pairs, else stop and report; the one test that loads the real model has the marker `model`, is deselected by default, never downloads, and checks a fixed paraphrase margin of 0.15 and that a sentence gets the same vector alone and in a batch. Rejected: the ten closest pairs as the check (they are near-copies under any embedder, so it cannot fail; kept only as a reading aid); a real-model test in the normal suite, skipped when the model is not cached (every `pytest` would load the model on one machine and skip on another).

### ADR-105 — Two library skills join the project at phase 4 · accepted

**Short:** `python-testing-patterns` (the fake embedder, the opt-in test marker) and `similarity-search-patterns` (the exact similarity query now, neighbour search in phase 5) are copied into `.claude/skills/`; the owner's choice, 2026-10-04. Rejected: `vector-index-tuning` (nothing to tune at 1,593 vectors); `async-python-patterns`, `postgres-best-practices`, `python-pro` (three phases were built consistently without them); `hugging-face-cli` (one download); `embedding-strategies` (the model is chosen, ADR-016).

### ADR-106 — A sweep that stops early records its gap, and later sweeps close it · accepted

**Short:** A sweep that stops before it meets its stored posts writes the gap down, and later sweeps close it with no person involved; any early stop counts — the page limit, a throttle signal, an open breaker, a spent daily budget, a failed fetch; no age limit on a gap; an open gap is not an error; the owner's choice, 2026-10-05. Rejected: all or nothing per channel (a cut sweep wastes its requests, and a gap larger than the page limit fails every time); report only and repair by hand (nobody watches a scheduled sweep). Its assumption that a sweep commits once at its end is changed by ADR-118: a sweep commits after each channel.

### ADR-107 — Gaps live in their own table, one row per cut, and never merge · accepted

**Short:** `channel_gaps` holds one row per gap — channel, cursor, floor, a stalled count, the time it opened — added by migration `0004`; a second cut while a gap is open makes a second row and leaves the first alone. Rejected: two columns on `channels` with a merge of the new cut into the old gap (the cursor jumps back to the top, so every cut throws away the repair done so far and a gap that keeps being cut never closes; review objection S1); reusing `channels.backfilled_to_msg_id` (one number cannot hold a cursor and a floor).

### ADR-108 — The page limit bounds each pass, and only the source stops the repair pass · accepted

**Short:** `--pages` allows that many pages of new posts and that many again of saved gaps; pass 2 runs after pass 1 finished or was cut by the page limit, not after a throttle signal, an open breaker, a spent budget or a failed fetch; it takes the newest gap first and the next one when pages are left. Rejected: one limit shared by both passes (pass 1 always spends a page, so the default of 1 could never close a gap); no repair after any cut (a channel that is always behind is never repaired; review objection S1); the oldest gap first (the newest gap joins the posts a weekly digest needs).

### ADR-109 — A gap with no progress three sweeps in a row is abandoned · accepted

**Short:** A pass 2 page with no posts, or with posts not below the cursor asked for, is no progress: the cursor stays and the gap's stalled count goes up; progress sets it to 0; at 3 the row is deleted, `sweep_gap_abandoned` is logged at warning, and the sweep exits with 1; a failed fetch, an open breaker and a spent budget do not count. Rejected: keeping the gap forever (each sweep would send one request that reads as `empty_page`, open the breaker and skip the channels after it; review objection S2); closing on the first empty page (one answer cannot tell a deleted history from a soft block). Amended by ADR-119: a page with an HTTP error status is a failed fetch and does not count.

### ADR-110 — A translated sentence starts the second try · accepted

**Short:** A sentence with no Cyrillic letter, on a post whose text has at least one, fails a language check in code; a failed sentence starts the one second call of ADR-094, and the second answer wins only when it also has no failed sentence; the sentence is stored as written and the report counts what is left; the owner's choice, 2026-10-05. Rejected: accepting the English sentences and setting `lang` from the sentence (phase 5 would cluster two languages, and English would reach the digest editor); the prompt rule alone (one post of 25 stayed English in the trial, and nothing would count the rest); "more Cyrillic than Latin letters" as the test of a Russian post (9 Russian posts of the corpus fail it and would go unchecked; review objection S5); a win rule that weighs a bad quote against a translated sentence (under one post a run; review objection S7). Amended by ADR-128: an item whose keywords are all Latin also starts the second call.

### ADR-111 — Rule 3 names Russian · accepted

**Short:** Rule 3 of the canonicalizer prompt gains "Never translate: a Russian post gets a Russian sentence."; nothing else in the prompt changes; the owner's choice, 2026-10-05; supersedes the part of ADR-073 that kept the rule free of any language. Rejected: a wording that names no language ("in the same language as the post text, even though these instructions are in English. Do not translate it." left 10 of 25 trial posts in English); the second try alone (the second model rewrites the whole answer and changed the item count of 3 of 25 trial posts, and the cause would stay in the prompt).

### ADR-112 — The corpus is canonicalized again now, into `canon_v5`, behind three stop rules · accepted

**Short:** The rule change runs cold into `canon_v5` and is embedded before phase 5 starts, because the hand labels of phase 5 are keyed to a hash that holds the sentence (ADR-038); the run stops and reports at more than 12 posts tried again for language, at more than 5 sentences still not Russian, or at a verified share under 97%; the `kod_ru` items of `public` are refreshed only after it passes. Rejected: shipping the rule with a later prompt change (every label made meanwhile would break); a larger trial before the run (the run costs about $0.17 and answers the same question; review objection S2); one stop rule on the count that is left (it cannot fail for the prompt rule while the second try repairs; review objection S1); refreshing all of `public` (13 channels there were never canonicalized, ADR-099).

### ADR-113 — The three unbuilt stages keep a placeholder model, and the file says so · accepted

**Short:** Decided by the model (Jev 0.65): no model changes now; a comment above the three unbuilt stages in `configs/models.yaml` (`dedup_arbiter`, `editor`, `channel_profiler`) says their model `deepseek/deepseek-v4-flash-0731` is a placeholder from before ADR-069 and that each stage picks its model by measurement when it is built. Rejected: moving the three stages to Qwen3.7 Flash now (no prompt and no volume exists to measure against).

### ADR-114 — No Jev filter in front of the canonicalizer · dropped

**Short:** Decided by the model (Jev 0.66): no Jev filter in front of the canonicalizer; by the entry's own prices, asking Jev about all 1,836 posts costs about $0.044 and the 468 empty calls it could save cost about $0.033, so even a perfect filter loses money. Rejected: building the filter (a second model that can drop real news, for a net loss).

### ADR-115 — The `deepseek/deepseek-v4-flash-0731` price row stays, with a warning on it · accepted

**Short:** Decided by the model (Jev 0.75): the numbers of the row stay (0.01 in / 1.28 out); a comment on it in `configs/models.yaml` says it matches neither pinned endpoint (DeepInfra 0.06 / 0.18, OpenInference 0.0198 / 1.664 on 2026-10-04) and must be verified again before a stage uses it. Rejected: rewriting the row now (the stages pin two providers at two prices, so no single row is right).

### ADR-116 — What Alibaba's Qwen3.7 Flash endpoint does with `strict` is not pursued · dropped

**Short:** Decided by the model (Jev 0.68): nothing changes; the endpoint lists `response_format` and not `structured_outputs`, but the code checks every answer against the schema whatever the endpoint does with `strict`, and in `canon_v5` none of the 1,824 answered first calls was rejected. Rejected: turning `structured_outputs` off for the stage; moving the canonicalizer to Qwen3.8 Flash.

### ADR-117 — The unused column `channels.backfilled_to_msg_id` is removed · accepted

**Short:** The unused column `channels.backfilled_to_msg_id` leaves the model with a new migration `0005`; nothing reads or writes it and ADR-107 already refused to reuse it; the owner's choice, 2026-10-05. Rejected: leaving the dead column in place.

### ADR-118 — A sweep commits after each channel · accepted

**Short:** `Collector.sweep` commits after each channel, so an exception loses only the channel it happened in and the gap rows of a channel still commit together with its posts; the exception still stops the sweep; the owner's choice, 2026-10-05; changes the assumption of ADR-106 that a sweep commits once at its end. Rejected: one commit per sweep as before; catching the exception and going on to the next channel.

### ADR-119 — An HTTP error status is a failed fetch for the collector · accepted

**Short:** The collector handles a page with an HTTP status other than 200, 429 and 403 as a failed fetch: the channel's result carries the error `HTTP <status>`, the sweep exits 1, and in pass 2 it does not count against the gap; the owner's choice, 2026-10-05; narrows the "page with no posts" of ADR-109. Rejected: a new throttle signal that opens the breaker (a 404 or a 500 does not prove throttling); leaving it (three such answers in a row abandon a gap).

### ADR-120 — `canon run` counts the posts that keep items of an earlier run · accepted

**Short:** `canon run` counts the posts whose call failed or whose answer was rejected while they still hold items of an earlier run, prints that count in its pass output when it is above 0, and logs each post id; the old items stay; the owner's choice, 2026-10-05. Rejected: deleting the old items on a failure (they are kept on purpose); a run id on `news` (a schema change).

### ADR-121 — The sweep line names no alias for a channel that no page named · accepted

**Short:** Decided by the model: `_print_sweep` adds ` (as <requested>)` only when a page named the channel and that name differs from the requested one; a channel stopped before its first page prints its requested name alone. Rejected: leaving it (`provod (as provod)` reads as an alias that does not exist).

### ADR-122 — Jev is a candidate for the clustering arbiter, measured when the arbiter is built · accepted

**Short:** Decided by the model (Jev 0.70): no model change now; the comment above `dedup_arbiter` in `configs/models.yaml` gains one line that names Jev as a candidate to measure when the arbiter is built, which is when ADR-113 says the stage picks its model. Rejected: moving the arbiter to Jev now (no prompt and no labelled pairs exist to measure it against). Corrected by ADR-178: the Jev to measure is the decision model `typesafe/jev-1.13`, not the router `typesafe/jev-router`.

### ADR-123 — Jev is a candidate for the query parser, and nothing changes now · dropped

**Short:** Decided by the model (Jev 0.78): nothing changes now; the query parser is phase 8 work and has no stage or prompt yet, so this decision records Jev as a candidate to measure when the parser is built. Rejected: fixing Jev as the parser's model now (no queries to measure it on).

### ADR-124 — `canon run` counts the second calls that failed · accepted

**Short:** `canon run` counts the second calls that failed in a new number of its report and prints one more line in the pass output when the number is above 0, as ADR-120 does for old items; the post is still written with its first answer and only `--refresh` tries it again; the owner's choice, 2026-10-05. Rejected: putting such posts back in scope of a plain `canon run` (it needs a stored mark on the post, a schema change, or would call again every post whose second answer honestly lost).

### ADR-125 — Subjects are free keywords written by the main model, with computed groups above them · accepted

**Short:** An item's subjects are free Russian keywords that the main model writes in the canonicalizer call, and groups computed from those keywords by a local command; nobody keeps a subject vocabulary by hand, and an item's groups are read by a join, so old items follow every change of the groups with no paid call; the owner's choice, 2026-10-06. Supersedes for subjects: the `domain` and `industry` axes of ADR-018, the per-value confidence of ADR-019, the admin decision of ADR-020, the promotion check and backfill of ADR-021, and the `domain` fallback of ADR-064; `event_type` and `geo` stay fixed lists under those decisions. Rejected: a wide fixed list of about 25 values kept by hand, and one merged subject axis (the owner rejected hand work on the vocabulary); groups set once by the owner with keywords attached to them (still a list kept by hand); names as the keywords (Apple sits on 45 items of `canon_v5` under six `domain` values); keywords written by the embedding model (its best "keywords" were pieces of the sentence); groups for an item from its sentence vector (48.5% agreement with the main model on 1,183 items); a model run over old posts when the groups change (about $0.10 per 1,000 posts). Its open point for phase 5 is closed by ADR-168: clustering takes every item, also the items with no group.

### ADR-126 — Rule 10 asks for keywords: the wide area first, "usually five or more", no name and no event · accepted

**Short:** The canonicalizer prompt gains rule 10 in the wording of `docs/epics/keywords-and-groups.md`: Russian words in Cyrillic letters, dictionary form, one to three words each, the wide area first, "List every subject the item really has: usually five or more. Never add a keyword only to reach a number; a short item may have fewer. Never leave out a subject because the list is already long", a subject and never what happened, never a name; the owner's choice, 2026-10-06, on a trial of 200 posts: 6.1 keywords per item, 62% of items over five, none under five, and 5% of keywords marked unsupported by a second model. Rejected: "at least five" (86% of items got exactly five, and 7% of keywords were unsupported); no number at all (3.3 per item, which is not many); a range from "two or three" to "five to ten" (5.2 per item, 7% unsupported); the narrow subject first (the cap of ADR-128 would cut the wide words; review objection S8); a list of known keywords in the prompt (the prompt must be the same bytes for every post).

### ADR-127 — `entities` and `keywords` are required, and the old axes leave the prompt in the same change · accepted

**Short:** One prompt change adds `keywords`, puts `entities` and `keywords` into the schema's `required` list, and takes `domain` and `industry` out of the vocabulary block, the schema and the proposals; the corpus is canonicalized once, into `canon_v6`, behind seven stop rules, and the rows of the old axes stay in the databases until ADR-131. Rejected: `entities` left optional (with `keywords` required, 0 of 425 trial items carried `entities`, against 2.46 names per item in `canon_v5`); the old axes and keywords together in the prompt until the owner's look (2 of 100 trial calls died at the token cap and 5 answers broke, against none of 600 without the axes; and the keywords would change again when the axes left, since the same posts share only half of their keyword texts under the two prompts; review objection S6); a second corpus run after the look (one prompt, one run); `maxItems`, `minItems` or `minLength` on keywords (an answer that breaks the schema loses the whole post; review objection S8).

### ADR-128 — Code limits keywords, and Latin-only keywords start the second try · accepted

**Short:** `parse_items` puts each keyword into a normal form (NFKC, casefold, `ё` to `е`, edge punctuation stripped, `+` and `#` at the end kept), drops repeats, drops a keyword over 64 characters, drops a keyword equal to a `company`, `product` or `person` name of the same item, keeps the first 15, and counts every drop; an item whose keywords hold no Cyrillic letter, on a post that has one, fails a check that starts the one second call of ADR-094, and the second answer wins only when it has no such item either; extends ADR-110. Measured on trials: 4.8% of keywords equal a name of their item; 10 of 200 posts got Latin-only keywords, mostly by chance, and the second model repaired 7 of them. Rejected: counting Latin-only items with no second try (about 5% of items would have no usable keyword); dropping a keyword equal to a name of kind `other` (the model files words like «ИИ» there); a dictionary-form library in code (a phrase reduced word by word stops agreeing); stripping every sign from the ends (`c#` would become `c`; review objection S14).

### ADR-129 — Groups are clusters of keyword vectors, built from nothing by `keywords build` · accepted

**Short:** `keywords build` embeds each keyword with an instruction text in front, removes the mean vector in memory, clusters the keywords carried by at least three items by average linkage at one cut, lets each other keyword join the nearest group centre at a similarity of 0.40 or more, replaces the group tables, asks the main model for each group's name, and checks the result — at least 85% of items with a group, no main group over 40% of items, at least 8 groups — with exit code 1 on a failure; a keyword is in one group or in none; every build starts from nothing, and group numbers are not kept. Measured on a trial of 215 items: 13 groups at the cut with the most groups, 90% of items with a group, largest main group 17%. Rejected: plain vectors (unrelated words score 0.5, so the clusters jump from many tiny groups to one that touches 45% of items); builds that add to the last one, and groups that keep their number (a group that only grows can swallow the rest, the result depends on its past, and nothing reads a group number before phase 6; review objections S3, S9, S12); a second group for one keyword (no reader, and it swells every group; review objection S13); an approximate index for the nearest centre (it can answer differently on another day); a cut fitted to the old axes (ADR-130).

### ADR-130 — The owner accepts the groups on `canon_v6`, behind bars that need no old axis · accepted

**Short:** On `canon_v6` the cut is the one that gives the most groups, and the work stops and reports when a check of ADR-129 fails, when under 70% of the posts that were `other` only in `canon_v5` have a group, or when more than 20% of the names failed; then the owner reads one committed file — the bars in words, a topic test of twelve topics asked the way the bot will ask, the `other` posts, every group, forty joined keywords, what is left out — and says yes or no; "no" deletes nothing. The comparison with the old areas and the movement of the groups between seven and fourteen days are recorded with no bar. Rejected: a bar on F1 against the old areas (one keyword alone reaches the mean F1 of a group, 0.51 against 0.50 on the trial; review objection S1); no number on the `other` items (review objection S2); the largest group counted by any keyword (one wide word sits on 26% of items; review objection S4); keeping the old axes until phase 6 reads a group (two systems in every prompt; the rejected part of review objection S7).

### ADR-131 — The old axes are deleted after the owner's yes, and going back has a price · accepted

**Short:** After the owner's yes a migration deletes the axes `domain` and `industry` with their values, aliases, item assignments and proposals, and narrows the axis check to `event_type` and `geo`; then the live channel `kod_ru` is canonicalized again, embedded and built. Going back is free for a post canonicalized before the prompt change, whose old answer is in the cache, and about $0.10 per 1,000 posts for a later one; `canon_v5` is never touched. Rejected: deleting the rows together with the prompt change (nothing would be left to go back to before the owner's look); keeping the rows for good (dead data that no prompt fills).

### ADR-132 — Keywords with one meaning are not merged · dropped

**Short:** No merge step: `keywords` holds every distinct text as written. Measured on 25 known Russian pairs: two forms of one word score 0.94 to 0.98, but real synonyms and short forms do not («ии» and «искусственный интеллект» 0.69, «гейминг» and «видеоигры» 0.52, inside the range of unrelated pairs, 0.49 to 0.59), so a threshold finds forms and not synonyms; and nothing reads a merged keyword, because two forms of a word sit in one group. Rejected: two thresholds with the model deciding the band between them (the model would judge its own merges with no label to check it, and one pair in twenty over the upper threshold would merge against the model's own "no"; review objections S5 and S10).

### ADR-133 — Names stored under two kinds are not merged; a topic by name matches the normalized name · dropped

**Short:** `entities` keeps its key of kind and normalized name; a phase 6 topic that selects by name matches the normalized name whatever the kind, which needs no merge. Measured on `canon_v5`: 64 names are stored under two or three kinds and 30 more are split by spacing or quotes, 96 rows of 2,033. Rejected: one row per name whatever its kind (it can join two different things under one name, it changes what phase 5 reads, and nothing reads it before phase 6; review objection S14).

### ADR-134 — Parents: a wider cut of the tree proposes, and a model checks each proposal twice · accepted

**Short:** After the names, `keywords build` cuts the tree of the head once more, at `parents.cut` 0.815; the groups that fall into one wider cluster are a proposal; the judge of ADR-135 is asked about each proposal twice, with the groups in opposite order, and a group stays only when neither answer puts it outside; a proposal with at least two groups left is a parent with the judge's name, one level only, in `keyword_parents` with `keyword_groups.parent_id`, replaced at every build; a digest on a parent brings the items of all its groups; the owner's choices, 2026-10-07. Measured on `canon_v6`: 25 proposals, the two answers agree on all 25, 14 parents, 13 after the merge of ADR-136. Rejected: parents from the computation alone (cut 0.80 gives 23, with «Военные конфликты» beside «Спорт и соревнования»); parents from shared items (it puts «Мобильные устройства» under «Технологии и инновации»); the owner decides each parent (a list kept by hand, rejected in ADR-125); a question about one pair of groups (the order changed the answer on 20% of 173 pairs, and finance with taxes came out "separate"); cut 0.80 (no «Наука», gadgets split in two, cars and aviation alone); cut 0.85 (three doubted parents, and two parents named «Видеоигры»; review objection S6); cut 0.90 (a proposal of 12 tech groups gets no parent, and the answers differ on 3 of 22); three cuts from wide to narrow (three times the calls, not measured as a whole); a parent as a row of `keyword_groups` (a group row with no keyword); a check on parents at every build (a small database has none; review objection S4).

### ADR-135 — The judge is Gemini 3.8 Flash with thinking on, and its question is strict · accepted

**Short:** The stage `group_judge` is `google/gemini-3.8-flash` on `google-ai-studio`, with no fallback, structured outputs, temperature 0, thinking on, 6,000 output tokens and 240 seconds; its instruction, word for word in the epic, asks which groups of a proposal are outside one common section, with the test "a reader who asks for a digest of the section expects the news of every group in it" and the rule that a section as wide as "technology", "society", "business", "culture" or "internet" is not one; the owner's choices, 2026-10-07, with quality before price. Measured on the 23 proposals of cut 0.80, each asked in two orders: the two answers agree on 23 for Gemini 3.8 Flash, 22 for Muse Spark 1.3, 21 for GPT-6.1 Sol, and 13 for Qwen3.7 Flash with thinking on, 14 with it off; the strict question keeps 13 parents where the loose one keeps 19. The judge is paid at nearly every build, about $0.13 at the size of the corpus, and the owner accepted that in the review. Rejected: Qwen3.7 Flash (not stable); GPT-6.1 Sol (it kept «Сбои и ошибки» with «Дорожные происшествия» and named up to 7 parents «Технологии»); Muse Spark 1.3 (the same weak names at five times the cost); Sonnet 5.5 and Opus 5.5 (the owner left them out of the comparison); the loose question (parents that are only "tech in general"); one answer per proposal (the order changes the answer for the weaker models, and for 3 of 22 proposals of cut 0.90 on this one).

### ADR-136 — Groups with one name under one parent are merged · accepted

**Short:** Inside one parent, groups whose names are equal after casefolding become one group: all their keywords, the shared name, the lowest group number, with no model call; a parent left with one group is deleted; groups with one name under different parents or under none, and two parents with one name, are reported and stay; the report counts the groups that share a name, where it counted the names; the owner's choice, 2026-10-07. On `canon_v6`: the three «Игровая индустрия» become one group of 64 keywords and 210 items, the two «Кибербезопасность» one of 35 keywords and 196 items, and 97 groups are left. Rejected: a model call that gives such groups different names (the split is weak: the second «Игровая индустрия» also holds «индустрия» and «отрасль»); leaving them (one name on several groups was the owner's note); merging parents with one name (at cut 0.85 it would put «Обновления и бета-тесты» into the games parent; review objection S6).

### ADR-137 — A group is narrowed by any keyword of its own items, and by `geo` and `event_type`; phase 6 builds it · accepted

**Short:** The filters of a group or a parent come only from its own items: countries from their `geo` values, actions from their `event_type` values, and any keyword they carry that is not the group's own, where a keyword of another group counts as one word; nothing is hidden when a field and a keyword name the same thing; phase 6 builds the function and fixes the item set, the floor, the cap and the order by its own measurement; the owner's choices, 2026-10-07. Measured on `canon_v6`: of the 75 keywords on 3 or more of the 226 «Искусственный интеллект» items only 18 are in no group; «россия» is a keyword on 68 items and `geo` `ru` is on 589. Rejected: only keywords with no group (two of the owner's own examples, «релиз» and «обновление», are in a group, and under half of the «ИИ» items could be reached); countries and actions from keywords alone («ИИ» + «россия» finds one Russian item in nine); the model always writes the country as a keyword (it changes rule 10, so the corpus runs again); hiding a keyword that a field covers («китай» is on 28 items and only 17 carry `geo` `cn`; review objection S8); the function built in step 4 (nothing reads it before phase 6, which has not said which items a topic holds; review objections S7, S10 and S14).

### ADR-138 — MeshBowl pays for model calls with its own OpenRouter key only · accepted

**Short:** Every model call of this project, a throwaway script of a brainstorming session included, uses the key in `.env`, which ends with `8c8`; the user environment variable `OPENROUTER_API_KEY` holds another key, which ends with `26a` and belongs to Jev and other work, and it wins over `.env` in `Settings`, so it is cleared in the same shell call before any command that can call a model, and the ending is checked first; the rule is in `CLAUDE.md`; the owner's instruction, 2026-10-06. The first trial of ADR-134, 1,974 calls for $0.0193, was paid from the wrong key. Rejected: nothing was weighed against it; a change of the code so that `.env` wins is not designed, and the fact waits in `TODO.md ## Discovered`. Superseded by ADR-149 in its mechanism: the code reads the key from the project's own variable name, so the shell variable is no longer cleared; the rule "the project's key only" stays.

### ADR-139 — `canon run` prints the drop counts of the keywords · accepted

**Short:** Decided by the model: `_print_canon` prints one more line after the `keywords:` line, always in a run that is not a dry run, with the five counts of ADR-128 that `CanonCounters` already holds: empty, too long, repeated, equal to a name, over the cap. Rejected: storing the counts in the database (a schema change that no reader asks for).

### ADR-140 — The cap of 15 keywords stays in two places, held together by a test · dropped

**Short:** Decided by the model (Jev 0.69): nothing changes; the comment in `configs/keywords.yaml` and the epic already say that the canon run reads the cap from `MAX_KEYWORDS_PER_ITEM`, and a test fails when the two numbers differ, so a change in one place cannot go unseen. Rejected: removing the line from the file; making the canon run read the file.

### ADR-141 — `scikit-learn` joins the `dev` group, and the tests of `keywords build` always run · accepted

**Short:** Decided by the model (Jev 0.72): `scikit-learn` also joins the `dev` dependency group in `pyproject.toml`, so `uv run pytest` always runs the 63 tests of `tests/test_keywords.py`, and the skip of the module is removed; the `embed` extra keeps its line. Rejected: leaving the skip (the test gate of `CLAUDE.md` then passes with 63 tests not run).

### ADR-142 — `canon probe` lines carry the keywords of each item · accepted

**Short:** `_item` and `baseline_answers` in `pipeline/probe.py` add the key `keywords` to each item, in the order the model wrote them, as the export does, so a new probe file has the shape of the export; the committed probe file of 2026-10-04 is not rewritten; the owner's confirmation of the model's proposal, 2026-10-07. Rejected: leaving the lines without keywords and correcting only the docstring.

### ADR-143 — A word in two scripts is repaired by a letter table, and dropped when it stays mixed · accepted

**Short:** In the normal form of a keyword, a word that holds both a Latin and a Russian letter gives up the script with fewer letters: look-alike letters are swapped in both directions (`a`/«а», `c`/«с», `e`/«е», `o`/«о», `p`/«р», `x`/«х», `y`/«у»), `s` and `l` become «с» and «л» in a word that is mostly Russian, equal counts swap nothing, and a keyword that still holds a mixed word is dropped and counted between "empty or long" and "repeats"; `canon run` prints the keywords dropped as mixed and the keywords repaired; the owner's choice, 2026-10-07. Measured on `canon_v6`: 16 of 2,888 keywords on 24 of 9,725 uses; the rule repairs 13 on 21 items, drops 3, and changes no other keyword. Rejected: look-alike letters only (16 items lose a keyword and «связь» gains 1 item, not 8); dropping every mixed keyword (the 21 repairable uses are lost); leaving them (the wrong words stay in the owner's files and in a later keyword filter); a second model call for the post (a paid call that replaces a whole answer for one keyword in six).

### ADR-144 — The fix for mixed words ships as code; `canon_v6` waits for the next full build · accepted

**Short:** ADR-143 is built and tested, and proved by a replay of the cached answers into the scratch schema `adr143_check` under a ceiling of $0.05; `canon_v6` stays as the owner accepted it on 2026-10-06, with its 16 mixed keywords, until a full build is made for another reason; the owner's choice, 2026-10-07. Rejected: a new corpus `canon_v7` with vectors and a full `keywords build` now (about $0.13 for the judge, new numbers for every group and parent, and two new files for the owner to read, for 0.25% of the uses that the groups already place beside the right words).

### ADR-145 — The posts that lose or gain items at a prompt change are not pursued · dropped

**Short:** No work on the 48 posts that stopped producing items between `canon_v2` and `canon_v3`: a prompt change makes the model decide every post again, and each of the last three prompt changes moved 30 to 50 posts each way (48 and 30, 33 and 29, 34 and 45), while the one run with no prompt change moved 0 and 1; of the 1,836 posts with text, 1,288 give items in all six runs, 337 in none and 211 in some, mostly borderline posts of `whackdoor`, `provod` and `exploitex`; `whackdoor/31577` has an item again in `canon_v6`; the numbers are in the canonicalizer epic, the cause of a single flip stays unmeasured, and the event recall of ADR-040 is where a missed event shows; the owner's choice, 2026-10-07. Rejected: a run of the same prompt with the cache off (about $0.17 for the share of flips by chance, which decides nothing by itself); a second try for an empty answer (about 425 more calls per corpus run, more jokes become items, and it reverses ADR-081).

### ADR-146 — The cost OpenRouter billed is stored beside the table cost, and a run names a pair that differs · accepted

**Short:** `llm_calls` gains `billed_usd`, read from `usage.cost` of each answer; `canon run`, `keywords build` and `canon probe` print the billed sum and name every model and provider whose billed sum is more than 5% away from the table sum, and count paid calls with no bill; the table stays the one source of `cost_usd`, of the dollar ceiling and of `--dry-run`; the owner's choice, 2026-10-07. Rejected: one price row per model and provider (more rows to keep by hand, and it sees neither a changed price nor one provider with several prices); no code change, with a written rule that a row is the price of the pinned provider (a wrong row stays silent, as before ADR-069). Amended by ADR-150: the bill of a row is the sum over the attempts its tokens come from, not the bill of the last attempt.

### ADR-147 — A price row holds the price of cached input, and the table cost follows the rule of the bill · accepted

**Short:** A row of `prices:` may hold a third number, `cached`, and the table cost is fresh input at `in`, input the provider served from its own prompt cache at `cached`, and output at `out`; a row without `cached` prices that input at `in`, as before; `--dry-run` stays an upper bound and old rows are not rewritten; the owner's choice, 2026-10-07. Rejected: leaving the table and naming a pair only when the bill is above it (a row that is too low hides behind the discount, and the logged cost stays 20% to 80% above the real one); leaving the table and comparing only calls with no cached input (7 of 378 calls at DeepInfra, so a run can have nothing to compare).

### ADR-148 — A command refuses a scratch schema that is out of date · accepted

**Short:** `prepare_schema` compares an existing scratch schema with the tables and columns of the models, by name, and stops the command with one line that names the schema and what it lacks, before any read, write or model call; a new schema is created as before, a table or column the code does not know passes, no flag skips the check, read commands are refused too, and no schema is changed or deleted; the owner's choice, 2026-10-07. Rejected: a command that upgrades a schema (the old schemas record no version, and migration `0008` would delete the `domain` and `industry` rows that make them a record); `public` taken off the search path (the `vector` type lives there, and the failure would come at the first use of a table, which can be after paid model calls).

### ADR-149 — The project reads its OpenRouter key from its own variable name · accepted

**Short:** `Settings` takes the key only from `MESHBOWL_OPENROUTER_API_KEY`; the field itself is renamed to `meshbowl_openrouter_api_key`, so `OPENROUTER_API_KEY` is read neither from the shell nor from `.env`; `build_llm_provider` stops a command with one line when the key is empty, before anything else, a dry run and a cache replay included; the line in `.env` and `.env.example` gets the new name; the rule of `CLAUDE.md` keeps "the project's key only, it ends with `8c8`" and loses the step that clears the shell variable; the owner's choice, 2026-10-07. Rejected: `.env` wins over the shell for the key only (unusual behaviour, and the key can no longer be swapped from the shell for one run); `.env` wins for every setting (the `app` service of `docker-compose.yml` sets `POSTGRES_HOST` and `REDIS_URL` through the environment); nothing changes in the code (a command the owner starts by hand pays from the key of Jev with no sign, and one forgotten line does the same in a session); the field keeps its name and gains an alias (measured: with `populate_by_name` the shell variable `OPENROUTER_API_KEY` is still read, and without it `Settings(openrouter_api_key=...)` drops the argument with no error).

### ADR-150 — A retried call stores the sum of its attempts, in one row · accepted

**Short:** The result of a call holds the tokens, the table cost and the bill summed over every attempt whose answer reported tokens, so `llm_calls`, the cost line and the dollar ceiling count them all; one call still writes one row, and the new column `paid_attempts` says how many attempts are in the sum; the answer text, the provider and the error stay those of the last attempt; old rows are not rewritten; the owner's choice, 2026-10-07. Rejected: one row per attempt, with a status `retried` (every row would describe one real answer, but "one row per call" ends, three commands must charge and store the extra rows, and a query that counts rows as calls must skip them); no change (the measured loss is about $0.02 of $1.15, but the ceiling stays blind in a run where every call is retried, the run it was built for). Amended by ADR-154: the provider of the row is that of the last attempt that named one, not that of the last attempt.

### ADR-151 — The `deepseek/deepseek-v4-flash-0731` price row is not corrected now · dropped

**Short:** No work on the row 0.01 in / 1.28 out, which matches neither endpoint its stages pin: read live on 2026-10-07, DeepInfra is 0.06 / 0.18 with cache read 0.015 and OpenInference is 0.0198 / 1.408 with cache read 0.0198, and the out price of OpenInference was 1.664 on 2026-10-04; no built stage uses the row, its three stages hold a placeholder model (ADR-113), and since ADR-146 a run names a wrong row on its first use; ADR-115 stands, with its comment in `configs/models.yaml` unchanged, and a new command that calls a model must print the billed check itself; the owner's choice, 2026-10-07. Rejected: the row set to the DeepInfra price (output priced 7.8 times too low, and the ceiling with it, when OpenInference answers); the row set to the higher number of the two (a DeepInfra call logged up to 7.8 times too high, and its pair named on every run).

### ADR-152 — The price table gets no price by prompt size and no cache write price · accepted

**Short:** The table keeps `in`, `out` and `cached`, and the three kinds of price the live list also holds are not added: a cache write price (no measured call was charged one), the higher prices Alibaba bills for `qwen/qwen3.7-flash` from 32,000 and from 256,000 prompt tokens (the largest prompt of about 10,500 stored paid calls has 3,036 tokens), and the field `discount` (calls to both providers that show one were billed the listed price to the last digit); a comment on the `qwen/qwen3.7-flash` row says it is valid below 32,000 prompt tokens, and the check of ADR-146 is the guard; the owner's choice, 2026-10-07. Rejected: the prices by prompt size added to the table now (a new price rule in code and more numbers kept by hand, for no call made today; the real bill is the same either way, and only the dry run and the ceiling of a stage not built yet would be right one run earlier).

### ADR-153 — `canon probe` charges every call of the chunk that crosses the ceiling · accepted

**Short:** `Probe._charge` adds every result of a chunk to the dollar ceiling and to the billed check, also the results after the one that crosses the ceiling, and the run stops after that chunk as before; so the `cost $` line of a stopped run equals the sum of its three arms, and the billed check holds every call that is in the file; the epic and the docstring already said so, and `canon run` and `keywords build` already charge every call they keep; the owner's choice, 2026-10-07. Rejected: leaving the code and correcting the docstring (the calls are paid and are in the file, so the cost line of a stopped run would stay up to 23 calls low, and the billed check of ADR-146 would compare a part of the run).

### ADR-154 — The provider of a retried call is the last one that named itself · accepted

**Short:** Decided by the model (review fact:decisions): the provider of a result is the provider of the last attempt that named one, and it is null only when no attempt of the call named a provider; so a paid answer of Alibaba followed by two HTTP 503 stores `Alibaba` beside its tokens and its bill, and `BilledCheck` puts the call into the pair of Alibaba; the answer text, the status and the error stay those of the last attempt, and no column, no migration and no stored row changes; measured 2026-10-07, no row of the 17 schemas has tokens and a null provider. Rejected: the provider of the last counted attempt (the column would mean "who was paid" with tokens and "who answered last" without, a good answer with no tokens would be cached under the name of another answer, and a counted answer with no name would still erase an earlier name; review objections S2, S4, S8); no code change, with one more row in the edge table (the bill stays at "an unnamed provider", and the pair of the real provider is compared without that call); `BilledCheck` fills a null provider from the provider order of the stage (a guess, and a stage may list two providers).

### ADR-155 — Every stored page writes its samples to `post_metrics` · accepted

**Short:** Decided by the model (review fact:decisions): one writer, `write_samples` in `pipeline/metrics.py`, puts one `post_metrics` row per post for every page the collector stores, in both passes of a sweep, and for every post of a `corpus load`, in the transaction of the page; a corpus post takes the `fetched_at` of the manifest page record whose time range holds it, and gets no row when no record matches; the valence table is read and checked once before the first request and the first write, and a bad file stops the command with one line; `corpus load` of `2026-09-14_2026-09-27` runs once into `canon_v6` behind a read-only comparison of the 19 written columns; no table, no column, no migration, no request and no model call; amends ADR-030, whose worker is no longer the only writer. Rejected: waiting for the worker of ADR-030 (every sweep until phase 9 keeps dropping what it parsed, and the ranker of phase 5 has no data); a table of every observation (changes ADR-008 for no present need); the manifest's `started_at` for a post that matches no page (an invented time with no mark; review objection S4).

### ADR-156 — A sample goes to the highest mark the post has passed, and the first one stays · accepted

**Short:** Decided by the model (review fact:decisions): the age of a post is `captured_at - published_at` in whole seconds; its sample goes to the highest of the marks 1h, 6h, 24h and 72h that the age has reached, so a bucket holds an age from its mark up to the next mark and `72h` has no upper limit; a post under 1 hour gets no row; the first sample of a bucket stays, by `ON CONFLICT DO NOTHING`, and no stored row is ever changed; the writer sets no limit on how late a sample may be, `age_seconds` holds the real age, and a missing row means "not sampled"; refines ADR-008, which named the four ages and not the window of each. Rejected: the nearest mark, with a closer sample replacing a stored one (it overwrites rows, and a reading before the mark looks at the post too early); a row for a post under 1 hour (no ranking reads an age below the first mark, and it would hold the `1h` bucket against the better sample); a fixed limit in the writer (a dropped sample is gone, and the ranker can still ignore a kept one; review objection S6).

### ADR-157 — `post_metrics.reactions` is the list of `posts.jsonl`, and the weighted sum is written at capture · accepted

**Short:** Decided by the model (review fact:decisions): `reactions` holds a list of `{"emoji", "count", "is_rounded"}` in page order, the shape `posts.jsonl` already has, and an empty list for a post without reactions; `reactions_total` is the sum of the counts; `reactions_weighted` is the sum of count × valence with the table of `configs/ranking.yaml` as it is at capture, where an unknown emoji weighs 0; the list is the truth, a later change of the table changes no stored row, and no reader may take the stored number as current after such a change; the model type becomes `list[dict[str, Any]] | None`, with no migration; this settles the comment "Shape is phase 5's call" in `db/models.py`. Rejected: a map of emoji to count (it drops the rounding flag of ADR-010); leaving `reactions_weighted` at 0 or dropping the column (it is NOT NULL with no server default in 17 schemas, and alembic migrates `public` only); a field that names the valence table of a row (a new column for a number the list can rebuild; review objection S8).

### ADR-158 — The due-sample worker of ADR-030 is built in phase 9 · accepted

**Short:** Decided by the model (review fact:decisions): the worker that fetches a page for a post whose mark came due is not built now; phase 9 designs it together with its schedule, the request limit shared by two processes, a rule for a deleted post that stays due and an age after which no sample is asked for; it then only needs the posts that left the first page before a mark came due; until then a post gets a sample only from a page a sweep stores, so a post off the first page of its channel gets no later sample, a `1h` or `6h` row exists only when a sweep ran at that age, and with a 30-minute sweep a `1h` sample is up to 30 minutes late. Rejected: building it now as a command run by hand (no schedule exists to run it, and its rules depend on phase 9 facts that are still open); a third pass of the sweep for due posts (it changes the 10-minute cadence of ADR-030 without the owner).

### ADR-159 — The frozen snapshot keeps its one late sample per post · accepted

**Short:** Decided by the model (review fact:decisions): `2026-09-14_2026-09-27` is not captured again, no second snapshot is built in phase 5, and no early sample is computed from a growth curve; every ranking of the snapshot has the sample cut-off of the manifest's `finished_at`, 2026-09-28T23:55:23.899248Z; nothing is built, and no row changes; lost on this snapshot: the velocity weight and a day ranking on +6h are not tested, the ER term is tested on samples of 26 to 355 hours only, the first week has no `24h` row at all, and no ranking can be shown as it looked on its day; design in `docs/epics/ranker-samples.md`. Rejected: a second snapshot from sweeps on a schedule now (it needs the schedule of phase 9, the request limit shared by two processes, and two weeks of waiting); a new capture of the same window (it reads the same posts at 11 to 25 days); early samples from a growth curve (the snapshot has no early reading, so the rows would be guesses that look like data); the ranker moved after phase 9 (coverage, authority and recency need no sample, and coverage alone weighs 0.45). Superseded in part by ADR-201: a second snapshot is built in phase 5 for the story labels; it adds no early sample, so the rest of this decision stands.

### ADR-160 — A period reads its own bucket, then each later one · accepted

**Short:** Decided by the model (review fact:decisions): the ranker reads the first usable row of a list, which is the period's own bucket of `rank_snapshot_age` and then each later bucket in order, so a week reads `24h` then `72h` and a day reads `6h`, then `24h`, then `72h`; a row is usable when its `views` is above 0 and its `captured_at` is not after the sample cut-off of the ranking; the cut-off is one moment, a live ranking takes the moment it is built, and a ranking is re-made with the cut-off it had; the sample is compared with the baseline of its own bucket and channel, as ADR-009 says; a post with no usable row gets an ER term of 0, the median post of its channel; no earlier bucket is added and no config key changes; left to the ranker design: what a baseline is made from and its smallest size, where a baseline per bucket is stored, how late a sample may be, whether an earlier bucket may be read, where the cut-off is kept and which clock the recency term uses; on the snapshot a week reads 157 `24h` rows and 1,681 `72h` rows; refines ADR-009. Rejected: the own bucket only (1,682 of 1,839 posts of the snapshot would have an ER term of 0, so the ER term could not be tested); the latest sample a post has (it reads `72h` where a `24h` row exists, the mix of ages ADR-009 avoids); a low value for a missing sample (not sampled is not unpopular, `post-metrics.md` rule 3); an earlier bucket for a young post, decided here (the snapshot has no early sample to measure it with).

### ADR-161 — Without both early samples the velocity term is 0 · accepted

**Short:** Decided by the model (review fact:decisions): a post without a `1h` row and a `6h` row inside the sample cut-off gets a velocity term of 0; a post with both rows may still get 0 by a rule of the ranker design, which also says how velocity is computed from two real ages; the weight 0.15 and the formula stay, and the other four weights are not scaled up; on the frozen snapshot the term is 0 for every post, so the velocity weight is not one of the two fitted parameters there, and a report of a fit on it says in one line that the weight was not tested; refines ADR-012. Rejected: scaling the other weights for a post without velocity (no order changes on the snapshot, and on live data the same difference in coverage would count more for such a post); a formula without the velocity term (the term works as soon as early samples exist, and the formula is the owner's); a velocity from the one late sample (one reading has no change in it).

### ADR-162 — No table holds the ER baseline: the ranker computes it inside the sample cut-off · accepted

**Short:** Decided by the model (review fact:decisions): no table holds the ER baseline of a channel; the ranker computes one median and one MAD per channel and bucket when it builds a ranking, from the `post_metrics` rows whose `captured_at` is not after the sample cut-off (ADR-160), once per ranking and through one function in code; a ranking that is made again gets the same baseline when the cut-off and the config are the same and no row inside the cut-off was added or deleted since; "the baseline that was true then" of ADR-009 is read as "made of the samples that existed then", not "by the rule and the weights of then"; ruled out is only a table that something writes by day, apart from a ranking, and that the ranker reads as its source; left to the ranker design: the clock of the 30 days, the smallest baseline and a MAD of 0, how late a sample may be, which reactions number the ER uses, the baseline of the velocity term, and whether a ranking keeps a record of the numbers it used; measured 2026-10-09 on `canon_v6`: 28 baselines in 5 to 11 ms, and in 48 to 208 ms on the same rows repeated to 45,950, the size of 40 channels over 30 days; lost: no table shows a baseline, and a deleted or late row of `post_metrics` changes the baseline of an old ranking; amends ADR-009; design in `docs/epics/er-baseline.md`. Rejected: a table with one row per channel, day and bucket (it needs a writer on a schedule, which is phase 9, a day is not the cut-off moment, and the row goes stale with every change of the baseline rule, which is still open); the bucket in the key of `channel_stats` (its seven counters have no bucket); eight columns, two per bucket (every new bucket is a migration); a cache of computed baselines (the slowest form of the query took 208 ms).

### ADR-163 — `er_median_30d` and `er_mad_30d` leave `channel_stats` · accepted

**Short:** Decided by the model (review fact:decisions): migration `0012` drops the two columns from `channel_stats`, and its downgrade adds them back, nullable and empty; `ChannelStat` loses the two fields, and its docstring names two readers and says where the baseline comes from (ADR-162); the upgrade first counts the rows with a value in one of the two columns and raises without dropping anything when the count is above 0; no data is deleted: measured 2026-10-09, the table has 0 rows in all 17 schemas, and no code reads or writes it; alembic migrates `public` only, so the 16 other schemas keep two empty nullable columns that the model does not name, as 14 schemas still keep the column of ADR-117; the other nine columns of the table and the `30d` comment in `configs/ranking.yaml` stay. Rejected: the two columns left until the ranker design (one pair per day cannot hold a baseline per bucket, so no ranker design can use them); a count by hand before the upgrade, as for ADR-117 (it holds for one database on one day; review objection S7); the statements of the migration run by hand in the 16 other schemas (16 changes for two columns that nothing reads).

### ADR-176 — Two library skills join the project at phase 5, and one waits for phase 7 · accepted

**Short:** `advanced-evaluation` (the comparison of the four arbiter candidates on labelled pairs: LLM-as-judge, pairwise comparison, position bias) and `llm-evaluation` (the two label rounds and the study report: human labels beside computed measures) are copied into `.claude/skills/`; the description of `llm-evaluation` names no trigger, so `CLAUDE.md` gets one line for it; `agent-evals` (golden datasets and regression gates) is not copied now and joins when phase 7 opens, which `PLAN.md` notes; the owner's choice, 2026-10-10. Rejected: `statsmodels` (the study needs one interval formula of about five lines).

### ADR-177 — A result of a model call keeps the model that answered, and the study names it for Jev · accepted

**Short:** `LLMResult` gains the optional field `answered_model`: the `model` field of the answer, or nothing; `OpenRouterProvider` fills it as it fills `provider` (ADR-154); the cache file keeps it, a file without it is still a hit and gives nothing, and `CACHE_VERSION` and the cache key do not change; `model` stays the model of the stage, so the price table, the dollar ceiling and `llm_calls.model` do not change, and there is no new column; `cluster study` prints under Jev one line with each model that answered and its count; the owner's choice, 2026-10-11; it carries out the line of ADR-171 that the code could not. Rejected: naming the providers that answered (a provider is not a model, and the design text would change); dropping the line (nothing would show what a router used, and that matters for the owner's decision on ADR-033). Extended by ADR-178: the router is gone, and the line is printed under each decision candidate, where it shows the dated release that answered.

### ADR-183 — A stage can call a decision model: `api: decisions` · accepted

**Short:** A stage of `configs/models.yaml` gets the key `api`, `chat` when absent and `decisions` for a model that returns a probability and no text; for such a stage `OpenRouterProvider` posts `model`, `state` (the `user` of the request), one question `q` of type `noul` with the `system` of the request as its instruction, and the provider pin, to the path the first two calls found, `/api/v1/systemone` first and `/api/alpha/decisions` second; the probability becomes the content `{"noul": 0.93}`, checked on this side against the schema of the request, so the cache, `llm_calls`, the dollar ceiling and the billed-cost check do not change; an HTTP 200 answer with no number from 0 to 1 fails after one attempt; `LLMRequest` gets `repeat`, 0 by default, which is not sent and makes a second answer of the same request cacheable; the cache key gains `api` only for `decisions` and `repeat` only above 0, so no chat key and no `CACHE_VERSION` changes; a `decisions` entry that names `temperature`, `structured_outputs`, `reasoning` or `max_output_tokens` raises at load; one request holds one question; the API is known from documents only, so two real calls by a throwaway script come before any code, and with no good answer of Jev 1.13 the work stops; price rows `typesafe/jev-1.13` and `microsoft/microsoft-decision-1`, both `{in: 0.042, out: 0}`; design in `docs/epics/arbiter-candidates.md`. Rejected: a second provider class (the key, the headers, the retries, the bill and the log are the same); a new result type for a probability (the cache and `llm_calls` would need a second shape); several questions in one request (a study answer would not be the build's answer in the cache); keys that do nothing accepted in silence (they would read as if they worked).

### ADR-184 — Where a decision model fits: a map, measured phase by phase · accepted

**Short:** Read on 2026-10-12 against every stage and phase, at the owner's request: a decision model answers yes or no, one of up to 255 options, or a score, reads text only and writes none; it fits by shape the clustering arbiter (measured by ADR-178), the query parser of phase 8 (ADR-025 wants a confidence bar; ADR-123), "the same story?" for the phase 6 editor (first number by ADR-181) and the channel role of phase 8; the gain is small for the parent check of `keywords build` (it cannot name the parent; ADR-135) and for the near-duplicate check of a tag candidate; a check of the digest text and an eval judge are open, with no design that asks for them; it does not fit the canonicalizer, the second try, the group namer, the editor skeleton and the renderer, which write text (ADR-086, ADR-114), nor the ranker; "fits by shape" says nothing about quality, the documents of Jev say nothing about Russian, and each use is measured when its phase is built; the table is in `docs/epics/arbiter-candidates.md`. Rejected: measuring the other uses now (their stages and prompts do not exist); moving any stage to a decision model on this map (no call stands behind it).

## Evaluation

### ADR-036 — Frozen corpus stores raw HTML, not just normalized rows · accepted

**Short:** The frozen corpus keeps raw HTML, a manifest and `posts.jsonl`, so a parser change can be replayed. Rejected: normalized rows only. Partly superseded by ADR-052: raw HTML is not committed.

### ADR-037 — Deterministic replay via a content-addressed LLM cache · accepted

**Short:** Replay through a content-addressed LLM cache under `eval/llm_cache/`, keyed by a hash of model, prompt, schema and params; misses are counted.

### ADR-038 — Gold labels are JSONL keyed by content hash · accepted

**Short:** Gold labels are JSONL keyed by content hash or permalink. Rejected: database row ids (change on re-import).

### ADR-039 — Metrics and the runner · accepted

**Short:** `eval.run` replays the pipeline into a scratch schema and writes metrics with `n=`; `eval.diff` prints metric deltas and a text diff of the digests.

### ADR-040 — Labeling is scoped to four hours · accepted

**Short:** Labeling is scoped to four hours and ~120 labels over a 14-day corpus, two independent weeks; event recall is labeled from a candidate list. Rejected: recall from memory (3× slower).

### ADR-041 — First four test digests · accepted

**Short:** The first four test digests: AI releases, Russian tech sector, AI in medicine, hardware and chips; chosen to break the schema.

### ADR-047 — Every field of `_probe_meta.json` is asserted, or declared unassertable · accepted

**Short:** Every field of `_probe_meta.json` is asserted by a test or marked as capture provenance; `fwd` counts the forward container class. Rejected: unasserted expectation fields (two were silently wrong).

### ADR-052 — Raw corpus HTML is kept on disk, not in git · accepted

**Short:** Raw corpus HTML is git-ignored; `posts.jsonl` and `manifest.json` with a sha256 per raw file are committed. Rejected: committing everything (permanent size in every clone); database-only freezing (no parser replay).

### ADR-053 — Capture writes files; a separate command loads the database · accepted

**Short:** `corpus capture` writes only files; `corpus load` inserts posts through `upsert_posts`. Rejected: writing posts during the crawl (a second writer to the same table).

### ADR-054 — The manifest is the resume journal · accepted

**Short:** The manifest is the resume journal: each page is appended and flushed atomically; a re-run skips recorded pages. Rejected: a separate journal file.

### ADR-055 — The window is filtered in the normalized file, not in the stored bytes · accepted

**Short:** The window filter applies to `posts.jsonl`, not to stored raw pages; `posts.jsonl` holds full `RawPost` with views and reactions, in a deterministic serialization. Rejected: trimming pages before storing.

### ADR-058 — One capture owns a snapshot, and says so in a heartbeat · accepted

**Short:** One capture owns a snapshot through `capture.lock` with a heartbeat; a marker younger than 120 s blocks a second capture; `verify` reports orphan raw files. Rejected: a `--force` flag; merging manifests; a process-id check; several workers.

### ADR-061 — A complete snapshot is read-only, and `finished_at` says the corpus is complete · accepted

**Short:** A complete snapshot is read-only: `run` checks completeness from `stops` before writing, identical manifest writes are skipped, `finished_at` is stamped only when complete. Rejected: refusing to run on a finished manifest (needs a flag); a second `completed_at` field.

### ADR-062 — The corpus is half the size every estimate assumed · accepted

**Short:** Measured corpus: 164 pages, 1,839 posts, 131 posts/day, 3.78 MB raw, about $0.14 to canonicalize; half of every estimate. ADR-013, ADR-040 and ADR-052 stand. Rejected: a 28-day window or more channels to restore volume; a test on the documented rates.

### ADR-063 — The news layer lives in the database; its export is not committed · accepted

**Short:** The canonicalizer writes the news layer to the database; `canon export` dumps sorted JSONL for byte comparison; `eval/exports/` is git-ignored. Rejected: a file as the primary store (a second loader); committing the export (grows with the channel count).

The canonicalizer reads `posts` rows and writes `news`, `news_facets`, `entities`,
`news_entities` and `tag_candidates`. `meshbowl canon export` dumps those rows as sorted
JSONL, and that dump is what the "byte-identical twice" criterion compares.
`eval/exports/` is git-ignored, beside `eval/llm_cache/` and `eval/runs/*.json`.

**Why the database and not a file, unlike phase 2.** ADR-039 already specifies that the
eval runner replays the pipeline into a scratch schema. `corpus load --schema` exists for
that. Writing the news layer to a file first would mean a second loader for the same rows
and two formats to keep in step, and phase 4's "store" step would still be waiting. Phase
2 wrote files because `raw/` is git-ignored and `posts.jsonl` is the only durable record of
a capture; nothing in phase 3 has that problem.

**Why the export exists anyway.** Comparing two database states byte for byte needs a
canonical serialization. The export is that, and it follows `posts.jsonl`'s rules — sorted
by channel, message id and item index, sorted keys, tight separators, `ensure_ascii=False`
— because without them "identical twice" is untestable. It omits row ids and timestamps,
which are not reproducible, and carries the post permalink instead.

**Why it is not committed, with numbers.** Measured on a realistic export generated from
the frozen corpus: 2.6 MB on disk for ~3,000 items, 443 KB on first commit, and about
+215 KB per later commit that rewrites every sentence — git delta-compresses JSONL well,
so the fear of "+2.6 MB every time" is unfounded. Twenty prompt iterations would cost about
4.5 MB against a repository that is 2.2 MB today. That is affordable; the reason to decline
it is that the file scales with the channel count, not with the iteration count. At the ~40
channels of ADR-013 the same window is roughly 7 MB per snapshot and at 100 channels closer
to 18 MB, with one file per frozen week and no way to prune git history afterwards.

**What is given up, and what already covers it.** A committed export would make a prompt
change a reviewable diff. ADR-039 already owns run-to-run text diffing, in `eval/runs/`
with an `eval.diff` command, and a local `diff` of two exports covers the rest. The other
loss is that a fresh clone cannot rebuild the layer for free, since the cache is
git-ignored too. That costs one cold run — $0.15 to $0.28.

*(Accepted 2026-09-29, from the phase 3 brainstorming session. Follows ADR-039; the
git-size reasoning parallels ADR-052.)*

---

## Scope and legal

### ADR-042 — Out of scope for v1 · accepted

**Short:** Out of scope for v1: voice stylization, audio, multi-language, mini app, payments, personalization, Telethon, Go.

### ADR-043 — We do not republish posts · accepted

**Short:** We do not republish posts; a digest is original text plus a link to the source.
