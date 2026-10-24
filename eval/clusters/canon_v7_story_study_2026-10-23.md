# `canon_v7`: the paid story study, 2026-10-23

Step 6a of `docs/epics/stories-and-events.md` (ADR-223 to ADR-225). One run of
`cluster study --schema canon_v7 --stories --arbiters --max-usd 2.00`. It wrote no cluster
and changed no setting: `story_stage`, `story_floor` and `merge_stage` stay null.

## What the owner decides

1. The story stage: one of the three judges below, or none.
2. `story_floor`: one of 0.40, 0.45, 0.50, 0.55, 0.60.
3. Or stop: no story stage, each event stays its own story.

Step 6b, the replay of `canon_v7` with that stage and floor, waits for this choice.

## Where each number stands

- **The floor.** The block `story_floor`: per floor, the `story` labels the floor loses
  (step 4 never asks them), and the story questions a replay would ask, per item and per
  month at full scale.
- **Accuracy of a judge.** Its block, line `round 4`: "wrong yes" on `different` labels,
  "found story" on `story` labels, also without the Yandex list, and "found same". Round 3
  has only 4 `story` labels. The lines `band_...` split each round by similarity.
- **Cost and time of a judge.** Its first line: dollars and seconds a call. Its last line:
  dollars a month at full scale for the floors 0.60 to 0.40, and the share of a month the
  calls take with 8 in flight.
- **The cost of this run.** The last two lines.

## The judges, and the model that answered

Read from the cache file of each of the study's 339 requests per judge:

| judge | asked for | answered as |
|---|---|---|
| `story_judge_jev114` | `typesafe/jev-1.14` | `typesafe/jev-1.14-20261014`, 339 of 339 |
| `story_judge_deepseek41_1017` | `deepseek/deepseek-v4.1-flash-1017` | `deepseek/deepseek-v4.1-flash-1017`, 339 of 339 |
| `story_judge_qwen38` | `qwen/qwen3.8-flash` | `qwen/qwen3.8-flash`, 339 of 339; the answer names no date |

All three are measured: 0 failed calls, 0 not asked. Gemini 3.8 Flash is not measured: the
owner dropped it during the run (ADR-225).

## How the run went

1. One call to each new stage checked the shape first: both answered in the expected
   shape, and `llm_calls` recorded `typesafe/jev-1.14` and
   `deepseek/deepseek-v4.1-flash-1017`. $0.0001.
2. The first run asked Jev 1.14 and DeepSeek about all 339 pairs and Qwen3.8 Flash about
   168. Then the owner said "drop Gemini", and the run was stopped before its first Gemini
   call. About $0.03. Its answers stayed in the cache.
3. The study ran again from the start with three judges. The output below is that run
   alone, whole. It paid only the rest of Qwen3.8 Flash, so its own cost line is $0.0083,
   and the per-call numbers of Jev and DeepSeek come from the paid rows of the first run.

All three steps together: $0.0389 billed.

## The output

```
labels in Qwen/Qwen3-Embedding-0.6B@97b0c614be4d: round 3: 0 same, 4 story, 135 different, 0 unsure; round 4: 7 same, 50 story, 143 different, 0 unsure; 0 whose items are not in the schema
Yandex list: 24 pairs, 0 of them no longer story
story_floor: the story labels under it, which step 4 never asks; the story questions a replay of the schema would ask, at most
  0.40: lost round 3 0 of 4, round 4 0 of 50; 10147 questions, 2.73 an item, 3,001,264 a month at full scale
  0.45: lost round 3 0 of 4, round 4 1 of 50; 7535 questions, 2.03 an item, 2,228,691 a month at full scale
  0.50: lost round 3 0 of 4, round 4 2 of 50; 4584 questions, 1.23 an item, 1,355,848 a month at full scale
  0.55: lost round 3 1 of 4, round 4 8 of 50; 2507 questions, 0.67 an item, 741,517 a month at full scale
  0.60: lost round 3 2 of 4, round 4 16 of 50; 1236 questions, 0.33 an item, 365,582 a month at full scale
candidates: a "yes" is right on same and story, and wrong on different
story_judge_jev114 (typesafe/jev-1.14): 339 asked, 339 from the cache, 0 failed, 0 not asked; $0.000039 a call, 0.2 s a call
  round 3: wrong yes 3 of 135, 0.02 (0.01 to 0.06); found story 2 of 4, 0.50 (0.15 to 0.85), without the Yandex list 2 of 4, 0.50 (0.15 to 0.85); found same no label
    band_0.40: wrong yes 0 of 69, 0.00 (0.00 to 0.05); found story no label, without the Yandex list no label; found same no label
    band_0.45: wrong yes 0 of 16, 0.00 (0.00 to 0.19); found story no label, without the Yandex list no label; found same no label
    band_0.50: wrong yes 0 of 10, 0.00 (0.00 to 0.28); found story 0 of 1, 0.00 (0.00 to 0.79), without the Yandex list 0 of 1, 0.00 (0.00 to 0.79); found same no label
    band_0.55: wrong yes 1 of 20, 0.05 (0.01 to 0.24); found story 1 of 1, 1.00 (0.21 to 1.00), without the Yandex list 1 of 1, 1.00 (0.21 to 1.00); found same no label
    band_0.60: wrong yes 0 of 12, 0.00 (0.00 to 0.24); found story 1 of 2, 0.50 (0.09 to 0.91), without the Yandex list 1 of 2, 0.50 (0.09 to 0.91); found same no label
    band_0.65: wrong yes 1 of 5, 0.20 (0.04 to 0.62); found story no label, without the Yandex list no label; found same no label
    band_0.70: wrong yes 1 of 2, 0.50 (0.09 to 0.91); found story no label, without the Yandex list no label; found same no label
    band_0.75: wrong yes 0 of 1, 0.00 (0.00 to 0.79); found story no label, without the Yandex list no label; found same no label
  round 4: wrong yes 8 of 143, 0.06 (0.03 to 0.11); found story 37 of 50, 0.74 (0.60 to 0.84), without the Yandex list 20 of 26, 0.77 (0.58 to 0.89); found same 7 of 7, 1.00 (0.65 to 1.00)
    band_0.40: wrong yes 0 of 9, 0.00 (0.00 to 0.30); found story 0 of 1, 0.00 (0.00 to 0.79), without the Yandex list no label; found same no label
    band_0.45: wrong yes 0 of 9, 0.00 (0.00 to 0.30); found story 1 of 1, 1.00 (0.21 to 1.00), without the Yandex list 1 of 1, 1.00 (0.21 to 1.00); found same no label
    band_0.50: wrong yes 0 of 39, 0.00 (0.00 to 0.09); found story 3 of 6, 0.50 (0.19 to 0.81), without the Yandex list 2 of 3, 0.67 (0.21 to 0.94); found same no label
    band_0.55: wrong yes 1 of 36, 0.03 (0.00 to 0.14); found story 7 of 8, 0.88 (0.53 to 0.98), without the Yandex list 2 of 3, 0.67 (0.21 to 0.94); found same 1 of 1, 1.00 (0.21 to 1.00)
    band_0.60: wrong yes 4 of 32, 0.12 (0.05 to 0.28); found story 10 of 13, 0.77 (0.50 to 0.92), without the Yandex list 6 of 8, 0.75 (0.41 to 0.93); found same no label
    band_0.65: wrong yes 3 of 18, 0.17 (0.06 to 0.39); found story 16 of 21, 0.76 (0.55 to 0.89), without the Yandex list 9 of 11, 0.82 (0.52 to 0.95); found same 6 of 6, 1.00 (0.61 to 1.00)
  a month at full scale, floor 0.60 to 0.40: $14 to $116, 0% to 3% of the month with 8 in flight
story_judge_deepseek41_1017 (deepseek/deepseek-v4.1-flash-1017): 339 asked, 339 from the cache, 0 failed, 0 not asked; $0.000026 a call, 0.6 s a call
  round 3: wrong yes 1 of 135, 0.01 (0.00 to 0.04); found story 1 of 4, 0.25 (0.05 to 0.70), without the Yandex list 1 of 4, 0.25 (0.05 to 0.70); found same no label
    band_0.40: wrong yes 0 of 69, 0.00 (0.00 to 0.05); found story no label, without the Yandex list no label; found same no label
    band_0.45: wrong yes 0 of 16, 0.00 (0.00 to 0.19); found story no label, without the Yandex list no label; found same no label
    band_0.50: wrong yes 0 of 10, 0.00 (0.00 to 0.28); found story 0 of 1, 0.00 (0.00 to 0.79), without the Yandex list 0 of 1, 0.00 (0.00 to 0.79); found same no label
    band_0.55: wrong yes 1 of 20, 0.05 (0.01 to 0.24); found story 1 of 1, 1.00 (0.21 to 1.00), without the Yandex list 1 of 1, 1.00 (0.21 to 1.00); found same no label
    band_0.60: wrong yes 0 of 12, 0.00 (0.00 to 0.24); found story 0 of 2, 0.00 (0.00 to 0.66), without the Yandex list 0 of 2, 0.00 (0.00 to 0.66); found same no label
    band_0.65: wrong yes 0 of 5, 0.00 (0.00 to 0.43); found story no label, without the Yandex list no label; found same no label
    band_0.70: wrong yes 0 of 2, 0.00 (0.00 to 0.66); found story no label, without the Yandex list no label; found same no label
    band_0.75: wrong yes 0 of 1, 0.00 (0.00 to 0.79); found story no label, without the Yandex list no label; found same no label
  round 4: wrong yes 4 of 143, 0.03 (0.01 to 0.07); found story 28 of 50, 0.56 (0.42 to 0.69), without the Yandex list 13 of 26, 0.50 (0.32 to 0.68); found same 7 of 7, 1.00 (0.65 to 1.00)
    band_0.40: wrong yes 0 of 9, 0.00 (0.00 to 0.30); found story 0 of 1, 0.00 (0.00 to 0.79), without the Yandex list no label; found same no label
    band_0.45: wrong yes 0 of 9, 0.00 (0.00 to 0.30); found story 0 of 1, 0.00 (0.00 to 0.79), without the Yandex list 0 of 1, 0.00 (0.00 to 0.79); found same no label
    band_0.50: wrong yes 0 of 39, 0.00 (0.00 to 0.09); found story 1 of 6, 0.17 (0.03 to 0.56), without the Yandex list 1 of 3, 0.33 (0.06 to 0.79); found same no label
    band_0.55: wrong yes 1 of 36, 0.03 (0.00 to 0.14); found story 4 of 8, 0.50 (0.22 to 0.78), without the Yandex list 0 of 3, 0.00 (0.00 to 0.56); found same 1 of 1, 1.00 (0.21 to 1.00)
    band_0.60: wrong yes 2 of 32, 0.06 (0.02 to 0.20); found story 6 of 13, 0.46 (0.23 to 0.71), without the Yandex list 4 of 8, 0.50 (0.22 to 0.78); found same no label
    band_0.65: wrong yes 1 of 18, 0.06 (0.01 to 0.26); found story 17 of 21, 0.81 (0.60 to 0.92), without the Yandex list 8 of 11, 0.73 (0.43 to 0.90); found same 6 of 6, 1.00 (0.61 to 1.00)
  a month at full scale, floor 0.60 to 0.40: $9 to $78, 1% to 8% of the month with 8 in flight
story_judge_qwen38 (qwen/qwen3.8-flash): 339 asked, 172 from the cache, 0 failed, 0 not asked; $0.000050 a call, 4.8 s a call
  round 3: wrong yes 2 of 135, 0.01 (0.00 to 0.05); found story 2 of 4, 0.50 (0.15 to 0.85), without the Yandex list 2 of 4, 0.50 (0.15 to 0.85); found same no label
    band_0.40: wrong yes 0 of 69, 0.00 (0.00 to 0.05); found story no label, without the Yandex list no label; found same no label
    band_0.45: wrong yes 0 of 16, 0.00 (0.00 to 0.19); found story no label, without the Yandex list no label; found same no label
    band_0.50: wrong yes 0 of 10, 0.00 (0.00 to 0.28); found story 0 of 1, 0.00 (0.00 to 0.79), without the Yandex list 0 of 1, 0.00 (0.00 to 0.79); found same no label
    band_0.55: wrong yes 2 of 20, 0.10 (0.03 to 0.30); found story 1 of 1, 1.00 (0.21 to 1.00), without the Yandex list 1 of 1, 1.00 (0.21 to 1.00); found same no label
    band_0.60: wrong yes 0 of 12, 0.00 (0.00 to 0.24); found story 1 of 2, 0.50 (0.09 to 0.91), without the Yandex list 1 of 2, 0.50 (0.09 to 0.91); found same no label
    band_0.65: wrong yes 0 of 5, 0.00 (0.00 to 0.43); found story no label, without the Yandex list no label; found same no label
    band_0.70: wrong yes 0 of 2, 0.00 (0.00 to 0.66); found story no label, without the Yandex list no label; found same no label
    band_0.75: wrong yes 0 of 1, 0.00 (0.00 to 0.79); found story no label, without the Yandex list no label; found same no label
  round 4: wrong yes 5 of 143, 0.03 (0.02 to 0.08); found story 28 of 50, 0.56 (0.42 to 0.69), without the Yandex list 13 of 26, 0.50 (0.32 to 0.68); found same 7 of 7, 1.00 (0.65 to 1.00)
    band_0.40: wrong yes 0 of 9, 0.00 (0.00 to 0.30); found story 0 of 1, 0.00 (0.00 to 0.79), without the Yandex list no label; found same no label
    band_0.45: wrong yes 0 of 9, 0.00 (0.00 to 0.30); found story 0 of 1, 0.00 (0.00 to 0.79), without the Yandex list 0 of 1, 0.00 (0.00 to 0.79); found same no label
    band_0.50: wrong yes 0 of 39, 0.00 (0.00 to 0.09); found story 1 of 6, 0.17 (0.03 to 0.56), without the Yandex list 1 of 3, 0.33 (0.06 to 0.79); found same no label
    band_0.55: wrong yes 2 of 36, 0.06 (0.02 to 0.18); found story 6 of 8, 0.75 (0.41 to 0.93), without the Yandex list 1 of 3, 0.33 (0.06 to 0.79); found same 1 of 1, 1.00 (0.21 to 1.00)
    band_0.60: wrong yes 1 of 32, 0.03 (0.01 to 0.16); found story 5 of 13, 0.38 (0.18 to 0.64), without the Yandex list 3 of 8, 0.38 (0.14 to 0.69); found same no label
    band_0.65: wrong yes 2 of 18, 0.11 (0.03 to 0.33); found story 16 of 21, 0.76 (0.55 to 0.89), without the Yandex list 8 of 11, 0.73 (0.43 to 0.90); found same 6 of 6, 1.00 (0.61 to 1.00)
  a month at full scale, floor 0.60 to 0.40: $18 to $150, 8% to 69% of the month with 8 in flight
model calls: $0.0083
billed $0.0083
```
