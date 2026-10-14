# The two-model arbiter

Phase 5. The arbiter of `cluster build` as two models: a decision model answers every
pair, and a chat model answers the pairs where the decision model is not sure.

**Status, 2026-10-14:** designed with the owner, reviewed, and confirmed by the owner
after the review. The decisions are ADR-186 to ADR-190 in `decision-log.md`; ADR-190
holds the objections of the review and their outcome. Built on 2026-10-14, from "How a
pair gets its answer" to "Testing" (`CHANGELOG.md`). The trial build ran on 2026-10-14:
1,052 clusters, and 478 of the 1,707 pairs Jev answered were in the middle (28%, against
18% of the labelled pairs). Its file is `eval/clusters/canon_v6_2026-10-14.md`. The owner
said yes on the same day (ADR-191): the settings hold `dedup_arbiter` and
`dedup_arbiter_middle`, and `canon_v6` is built from them with no flag.

This file adds to `clustering.md`, "The arbiter" and "Joining", and to
`arbiter-candidates.md`, "The build with a decision model". It designs the mode that
ADR-180 left open.

---

## Words used here

| Word | Meaning |
|---|---|
| arbiter | The model step that reads one pair of items and answers: the same happening, yes or no |
| decision model | A model that returns the probability of "yes" and writes no text (`arbiter-candidates.md`) |
| chat model | A model that answers with text; the project asks it for `{"same": true}` |
| the first model | The decision model of this mode: Jev 1.13 |
| the second model | The chat model of this mode: Qwen3.8 Flash with thinking |
| middle zone | Two numbers, low and high. A probability strictly between them is "not sure" |
| fallback | A pair whose first-model call failed, so the second model answers it |
| wrong merge | A "yes" on a pair the owner labelled `story` or `different` |
| found | A "yes" on a pair the owner labelled `same` |

---

## Why this exists

The study of 2026-10-14 compared seven candidates on 220 labelled pairs. Under the
proposed `t_high` 0.85 (49 `same` pairs, 70 that are not):

| Arbiter | Wrong merges | Found | Per million pairs |
|---|---|---|---|
| Qwen3.8 Flash, thinking, alone | 2 | 40 | about $381 |
| Jev 1.13 alone, cut 0.5 | 5 | 43 | about $40 |
| Jev 1.13, zone 0.2 to 0.8, Qwen3.8 thinking in the middle | 2 | 40 | about $114 |

On these 220 labels, the mix matched the counts of the strong chat model for less than a
third of its cost. 2 wrong merges against 5 is close to noise on 70 pairs; the owner's
reading of a trial build is the check from outside (ADR-172). The owner chose the mode on
2026-10-14, and set the project rule of `CLAUDE.md`, "Scale and cost": the corpus will
grow to tens of thousands of posts, so each model stage must be the cheapest solution that
keeps accuracy as high as possible.

The owner chose, on the data of the study:

- **the zone 0.2 to 0.8** (ADR-187). Zone 0.3 to 0.7 cost about $95 per million pairs
  with the same counts; the wider zone is a margin where Jev is least sure;
- **Qwen3.8 Flash with thinking as the second model** (ADR-188). Zone 0.2 to 0.8 with each
  chat candidate, from the cache:

| Second model | Wrong merges | Found | Per million pairs |
|---|---|---|---|
| Qwen3.7 Flash | 5 | 46 | about $43 |
| DeepSeek V4.1 Flash | 5 | 45 | about $53 |
| Qwen3.8 Flash, no thinking | 4 | 46 | about $53 |
| Qwen3.8 Flash, thinking | 2 | 40 | about $114 |
| Gemini 3.8 Flash | 3 | 40 | about $255 |

"Per million pairs" is the billed cost of a Jev call, plus the share of the labelled pairs
from 0.60 to 0.85 that falls in the middle, times the billed cost of a call of the second
model. The labelled pairs are not a random sample of the pairs of a build, so these are
rough.

**Where the wrong merges of the mix come from.** On all 220 pairs the mix makes 3 wrong
merges: two from Jev's confident "yes" (0.91 and 0.86), and one from the second model in
the middle. Under 0.85 it is one of each. No zone and no second model removes a confident
"yes" of the first model.

---

## How a pair gets its answer

1. The first model answers. Its answer is a probability `p`.
2. `p` at the high number or over it: "yes". `p` at the low number or under it: "no".
3. `p` in the middle: the second model is asked, and its answer is the answer of the pair.
4. The first model's call failed: the second model is asked (the fallback).
5. The pair has no answer when the second model's call failed in cases 3 and 4, or when the
   ceiling left the call it needs unasked.

The answer of a pair is so still "yes", "no" or no answer. **The joining rules do not
change** (ADR-170). **The rule for a pair with no answer does not change** (ADR-173): over
`max_unanswered_share` of the pairs sent with no answer, the build writes nothing.

What this means for a pair with no answer, now that such pairs gather in the middle: it
does not merge by itself, and it cannot stop another join, as a "no" can. The report
counts the pairs with no answer by step (below), so a build where they gather is visible.

A failed call is never cached. The next build asks it again and can get another answer.
So "a second build asks no model" holds for a build in which no call failed, as it does
today.

## The order of asking

1. The first model, for every pair the table sends to the arbiter, in the fixed order of
   the build, in chunks.
2. The second model, for the pairs of step 1 in the middle or with a failed call, in the
   same order, in chunks.
3. During the joining, a weakest pair is asked one at a time, as today: the first model,
   then the second model when its answer is in the middle or its call failed. The ceiling
   is checked before each call. They are few: 21 of 1,706 in the trial build of
   2026-10-14.

The dollar ceiling stops a chunk from starting, as today.

---

## The settings

`configs/clustering.yaml` gets three keys:

```yaml
middle_stage: null      # the chat stage that answers the middle; `dedup_arbiter_middle` after the decision
middle_low: 0.2
middle_high: 0.8
```

- The zone is checked at every load: `0 < middle_low < middle_high < 1`, or the load
  raises, whether `middle_stage` is set or not.
- With `middle_stage` set, `arbiter_stage` must be a decision stage and `middle_stage` a
  chat stage; else the build stops at its start with one line.
- With `middle_stage` set, the zone replaces the cut. A cut from the flag or from the file
  is refused at the start with one line: a value that does nothing would read as if it
  worked (ADR-183). So `arbiter_cut` may be `null`, and the committed file holds `null`
  instead of the 0.5 of ADR-182. A build with one decision model and no middle stage
  takes its cut from `--arbiter-cut` or the file, and is refused at the start with one
  line when neither holds one. This changes ADR-182 (ADR-190, objection 6).

`cluster build` gets `--middle-stage`, `--middle-low` and `--middle-high`, which replace the
file for one run, as the other flags do. The trial build needs them while the owner's
settings are empty. `--middle-low` or `--middle-high` with no middle stage, from the flag or
the file, is refused at the start with one line.

`configs/models.yaml`, after the owner's decision: `dedup_arbiter` takes the settings of
`arbiter_probe_jev113`, and a new stage `dedup_arbiter_middle` those of
`arbiter_probe_qwen38_thinking`, key for key. The cache key holds the model and its
settings, not the stage name, so identical settings reuse every answer of the trial build.

## The cache and `llm_calls`

Each call is a call of its own stage, with its own cache entry and its own `llm_calls`
row. Nothing new is stored. A changed zone asks the second model only about pairs that are
new to the middle; a second build asks no model when no call failed.

## The report and the dry run

- The line of merges names the mode and the zone, and the pairs the second model answered,
  split into the middle and the fallback:
  `556 of 1567 by the arbiter (zone 0.20 to 0.80; second model: 190 in the middle, 3 after
  a failed first call)`.
- The line of pairs with no answer counts them by step: failed or not asked at the first
  model, failed or not asked at the second.
- The cost lines are per stage, as `llm_calls` holds them.
- The report prints the time the build took.
- The dry run prices a first-model call for every pair the table sends, plus a second-model
  call for the share in the middle. The share is the share of the pairs from `t_low` to
  `t_high` with a cached first answer that is in the middle, when there are such pairs; else
  the share of the labelled pairs in that range. The line says which, and how many pairs it
  rests on. The calls of the weakest-pair check and of the fallback come on top, as the
  dry run says today for the weakest pairs. If the first model fails on many pairs, the
  dollar ceiling is the guard.

## Time per build

The second model is slow. In the trial build of 2026-10-14, Qwen3.8 Flash with thinking
answered about 10 calls a minute with 8 in flight. 39 of the 220 labelled pairs (18%) are in
the middle. At a million pairs that is about 180,000 thinking calls: about 300 hours per
build at today's 8 in flight. The trial build measures the time of both steps and its
report prints it. How many calls run in flight is a separate decision of the owner, made
on that measurement; this design does not change it.

## The study

No change. It already prints the table of the two-model mode (`arbiter-candidates.md`).

## The owner's file

The trial build gets a file as on 2026-10-14 (`clustering.md`, "The file", with the changes
of `arbiter-candidates.md`, "The file"). In addition, every arbiter pair the file shows, in
parts 3 to 7, names the model whose answer counted: Jev with its probability, or Qwen3.8,
with "middle" or "fallback". So the owner judges the mix, not only its clusters.

---

## Testing

Every test uses fake providers. No test calls a model.

- the answer of a pair: at the high number "yes", at the low number "no", in the middle the
  second model's answer; a failed first call asks the second model; a failed or cut-off
  second answer is no answer; a pair outside the middle asks no second model
- the order: all first calls, then the second calls, in the order of the build; a weakest
  pair asks the first model, then the second when needed, one at a time; the ceiling
  between a weakest pair's two calls leaves it with no answer
- the settings: the three keys load; a zone that is not `0 < low < high < 1` raises with
  and without a middle stage; a chat `arbiter_stage` or a decision `middle_stage` is
  refused; a cut from the flag or the file with a middle stage is refused; one decision
  model with no cut anywhere is refused; `arbiter_cut: null` loads; `--middle-low` or
  `--middle-high` without a middle stage is refused
- the build: with fakes it writes clusters; a second build asks no model; a build after a
  failed call asks that call again; a wider zone asks only the second model, and only
  about the new middle pairs; the ceiling leaves pairs with no answer at either step
- the report: the zone, the middle and fallback counts, the no-answer counts by step and the
  time; the dry run's estimate, both ways of finding the share

---

## After it is built

A trial build of `canon_v6` with `t_high` 0.85, `t_low` 0.60, `arbiter_probe_jev113`,
`arbiter_probe_qwen38_thinking` and the zone 0.2 to 0.8 as flags; a new owner's file; the
owner decides `t_high`, `t_low`, yes or no to the clusters, and how many calls run in
flight (ADR-172, ADR-190). Every Jev and Qwen3.8 thinking answer of the labelled pairs and
of the last build is in the cache, so the trial build pays only for pairs it has not asked.

---

## Risks

1. **Fitted on the same labels.** The zone and the second model were chosen on the 220
   labels that also compare them. 2 wrong merges against 4 or 5 is close to noise, and two
   of the mix's three wrong merges come from Jev's confident "yes", which no zone touches.
2. **Both models move between runs.** On a second pass, 3 of 220 Jev answers crossed 0.2 or
   0.8, each by 0.02 at most. The thinking model's repeat rate is not measured.
   `eval/llm_cache/` is not in git, so a machine with an empty cache can give other answers
   (`TODO.md`, `## Discovered`, phase 9).
3. **Scale.** The time of the second model (above), and the pairs themselves: today every
   item is compared with every item in memory, and the pairs grow faster than the posts.
   This design does not change which pairs exist. `TODO.md`, `## Discovered`, phase 5,
   holds that finding; it needs its own design.

Checked against: the study and the trial build of 2026-10-14 (`CHANGELOG.md`); the zone
table with every chat candidate, the source of the wrong merges and Jev's second pass at
0.2 and 0.8, computed from the cache; `join_pairs`, `read_arbiter`, `ClusterBuild._values`,
`_ask_table`, `_ask_weakest` and `_estimate` in `pipeline/clusterer.py`; `cache_key` in
`llm/cache.py`; `configs/clustering.yaml`; `configs/models.yaml`.

## Out of scope

Which pairs exist and how they are found (risk 3). How many calls run in flight. New
labels or new candidates. A cut of a single decision model. A story question in the build.
A change of ADR-173.
