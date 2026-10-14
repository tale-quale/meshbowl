# More arbiter candidates, and decision models

Phase 5. Four more candidates for the clustering arbiter, measured before the owner's
decision of ADR-172. Two of them are decision models, which need a second way to call a
model.

**Status, 2026-10-12:** designed with the owner, reviewed, and confirmed by the owner
after the review. The decisions are ADR-178 to ADR-185 in `decision-log.md`; ADR-185 holds
the objections of the review and their outcome.
**Built and run, 2026-10-14:** the first two calls are made, and both models answered on
`/api/v1/systemone`. The decision call path, the seven candidates, the new tables of the
study and the cut of the build are built. The study ran: the proposal is
`arbiter_probe_qwen38_thinking`, and both decision models are usable. The trial build and
the file `eval/clusters/canon_v6_2026-10-14.md` wait for the owner's decision.

This file adds to `clustering.md`, "Step 3 — the study" and "Step 4 — the owner's
decision", and to `llm-layer.md`. Where this file and the part "Jev" of `clustering.md`
disagree, this file is right: that part describes the router.

---

## Words used here

| Word | Meaning |
|---|---|
| arbiter | A model that reads one pair of news items and answers: the same happening, yes or no |
| candidate | A model the study asks about every labelled pair, to compare it with the others |
| chat model | A model that answers with text. The project asks it for JSON: `{"same": true}` |
| decision model | A model that writes no text. It gets a text and a question, and returns the probability of "yes" |
| probability | The number a decision model returns, from 0 to 1 |
| cut | The probability from which an answer counts as "yes" |
| middle zone | Two numbers, low and high. A probability between them counts as "not sure" |
| two-model mode | A decision model answers the pairs outside the middle zone, and a chat model answers the pairs inside it |
| wrong merge | A "yes" on a pair the owner labelled `story` or `different` |
| found | A "yes" on a pair the owner labelled `same` |
| the labels | 220 pairs labelled by the owner: 143 `same`, 38 `story`, 39 `different`, 0 `unsure` |
| proposed `t_high`, proposed `t_low` | The two values the study computes from the labels at every run (`clustering.md`). On 2026-10-11 they were 0.85 and 0.60 |
| usable | Said of a decision candidate: it is measured, and at the cut 0.5 it found at least half of the `same` pairs under the proposed `t_high` |

---

## Why this exists

The study of 2026-10-11 compared four candidates on the labels (ADR-171). The owner then
asked for two more candidates before the decision, and for a fair run for Jev.

Reading the model pages on 2026-10-12 showed three things.

1. **The study asked the wrong Jev.** `typesafe/jev-router` is a chat router: it uses Jev to
   pick another chat model for each request. 202 of its 220 calls failed, and its 18 answers
   came from Gemini, DeepSeek and GPT-6 Luna. Jev itself is `typesafe/jev-1.13`, a decision
   model. The owner uses Jev as a judge in other work and meant that model.
2. **Microsoft-Decision-1 is a decision model too.** The owner took it for Jev. It is the
   same kind of model from another maker.
3. **The project cannot call a decision model.** `OpenRouterProvider` posts to
   `/chat/completions` only. A decision model has another path and another body.

---

## Read on 2026-10-12

From `https://openrouter.ai/api/v1/models/<id>/endpoints`, with no key and no model call.
"Provider" is the `provider_name` of the endpoint, which is what `provider_order` takes.

| Model | Provider | In, per million tokens | Out | Context | Kind |
|---|---|---|---|---|---|
| `qwen/qwen3.8-flash` | `Alibaba`, endpoint `qwen3.8-flash-20260826` | $0.15 | $0.47 | 1,000,000 | chat; takes `reasoning` and `structured_outputs` |
| `typesafe/jev-1.13` | `TypeSafe`, endpoint `jev-1.13-20260917` | $0.042 | $0 | 64,000; 32,000 for the prompt | decision |
| `microsoft/microsoft-decision-1` | `Azure`, endpoint `microsoft-decision-1-20261009` | $0.042 | $0 | 32,768 | decision |
| `typesafe/jev-router` | none: the list of endpoints is empty | not known | not known | | chat router |

From the OpenRouter and TypeSafe documentation, read through a helper. Quotes are word for
word. No call was made, so all of this is a claim of the documents until "The first two
calls" below.

- **The path.** `POST https://openrouter.ai/api/v1/systemone`. A second path,
  `https://openrouter.ai/api/alpha/decisions`, takes the same body and is marked alpha.
- **The body.** `model`, `state` and `questions` are required. `provider` is optional.
  There is no `messages`, no `temperature`, no `max_tokens`, no `response_format`, no seed.
- **A yes/no question** has `type: noul` and `instructions`. Its `criteria` are optional.
- **The answer.** `answers.<name>.noul` is a number: the probability of "yes". `usage` has
  `input_tokens`, `output_tokens` and `cost`. `model` names the dated release, and
  `provider` the provider.
- **Billing.** "Output tokens are free. You pay per input token."
- **Not the same on two runs.** "Your probabilities will differ slightly from run to run."
  No page gives a number for "slightly".
- **Independent questions.** "All questions in the request are answered in parallel and
  cannot see each other's answers."
- **The cut.** "Use 0.5 when yes and no are equally easy to act on." "Raise it when acting
  on a false yes is expensive." "Values in the middle can go to a person rather than either
  code path." The worked example uses 0.8 and 0.2.
- **Limits.** No page gives a limit for the length of `instructions`.
- **Languages.** No page says anything about Russian or about input that is not English.
  Every example is English.
- **Microsoft-Decision-1.** Its page says: "Weights are updated continually while the API
  shape stays the same." No page shows a request to this model, and its entry does not name
  the path. Other makers' entries say they use "the same /v1/systemone schema".

The example of the documentation for `/api/v1/systemone`:

```
{"model": "jev-1.13",
 "state": "I was charged twice for my subscription.",
 "questions": {"refund": {"type": "noul",
                          "instructions": "Is the customer asking for money back?"}}}
```

```
{"id": "gen-dec-1789738314-X5e5eKGQdvR9rblyX250",
 "model": "typesafe/jev-1.13-20260917",
 "provider": "TypeSafe",
 "answers": {"refund": {"type": "noul", "noul": 0.98}},
 "usage": {"input_tokens": 275, "output_tokens": 20, "cost": 0.00003}}
```

This example names the model `jev-1.13`. The example for `/api/alpha/decisions` names it
`typesafe/jev-1.13`, which is the id of the model list.

---

## The order of the work

1. The first two calls, by a throwaway script. No code of the project changes before them.
2. The new call path, the stages, and the study with its new tables. Then the study runs.
3. Only when a decision candidate is usable: the build learns to take a decision model as
   its arbiter.
4. The dry run, the trial build and the file. Then the owner decides.

---

## The first two calls

They are the check of everything "Read on 2026-10-12" took from documents. They come first,
so that no code is built on a wrong shape.

A throwaway script, not committed. It takes the key from `get_settings()`, and the key
check of `CLAUDE.md` prints `8c8` before it runs.

- **The pair** is the first line of `eval/gold/pairs.jsonl`. The `state` is its two
  sentences, as two lines `Item 1: …` and `Item 2: …`. The script reads no database.
- **The body** has `model`, `state`, one question named `q` of type `noul` with the decision
  instruction of this file, and `provider` with `order` and `allow_fallbacks: false`.
- **Jev 1.13.** The script posts the body with `model: typesafe/jev-1.13` to
  `/api/v1/systemone`. When the answer is not HTTP 200, it posts the same body once to
  `/api/alpha/decisions`. The path that answered is the path the code is built for.
- **The answer is good** when it is HTTP 200 and holds a number from 0 to 1 at
  `answers.q.noul`, a number at `usage.input_tokens` and a number at `usage.cost`.
- **Jev with no good answer on either path: stop and report.** Nothing is built. A name of
  a field is not guessed from the answer.
- **Microsoft-Decision-1** gets the same body on the path that answered for Jev. With no
  good answer it leaves the list: it gets no stage, no price row and no further call, and
  the study has six candidates. `CHANGELOG.md` says so with the answer it gave.
- The two bodies and the two raw answers are written into this file, under this heading,
  and into `CHANGELOG.md`. Where a real answer differs from "Read on 2026-10-12" in a way
  the rules above allow, this file is corrected.

The cost is two to three calls of about 300 input tokens: under one cent.

### Made on 2026-10-14

Both models gave a good answer on the first path, `POST /api/v1/systemone`. The alpha path
was not called. **The code is built for `/api/v1/systemone`.** Microsoft-Decision-1 stays
on the list, and the study has seven candidates.

What the calls showed beyond "Read on 2026-10-12":

- The id of the model list, `typesafe/jev-1.13`, is taken in `model`. The short name of
  the documentation example was not tried.
- Microsoft-Decision-1 answers on the same path with the same body. Only `model` and
  `provider.order` differ.
- The answer also holds `id`, as the documentation example shows. `model` names the dated
  release, and `provider` the provider, as the documents say.
- `usage.cost` is the input tokens times $0.042 per million, to the last digit, for both
  models. Output tokens are free, as the documents say.
- The same text counts as 639 input tokens for Jev and 309 for Microsoft-Decision-1.
- Jev gives a probability with two digits, Microsoft-Decision-1 with sixteen.

The `state` of both bodies, written here once:

```
Item 1: На конференции Yandex Scale представлены новые решения Yandex B2B Tech, включая ИИ-агента Алиса AI Про для бизнеса, сервис кибербезопасности Yandex Security, платформу DataLens Platform и автономный агент SourceCraft.
Item 2: На конференции Yandex Scale 2026 представлены новые продукты и сервисы, включая Алису AI Про для бизнеса, платформу DataLens Platform, ИИ-разработчика в SourceCraft и сервис Yandex Security.
```

The `instructions` of both bodies are the decision instruction of "The arbiter with a
decision model". This is the text sent, with its line breaks:

```
The input is two news items from Telegram channels. Each has a one-sentence summary, a
quote from its post, the names it mentions, and the time its post was published. Decide
whether both items report the same happening: one thing that happened once. Two items
that give different details of that one thing are the same happening. A late report of
that thing is the same happening. Two items are not the same happening when one of them
reports an earlier or a later step of the story: a leak and the release, the date of an
event and the event itself, a plan and its cancellation, a release and a reaction to it,
a fact and its correction. Two items about the same company, product or person are not
the same happening for that reason alone. When the items do not give enough to decide,
the answer is no. Do both items report the same happening?
```

Jev 1.13, to `https://openrouter.ai/api/v1/systemone`, HTTP 200:

```
{"model": "typesafe/jev-1.13",
 "state": "<the state above>",
 "questions": {"q": {"type": "noul", "instructions": "<the decision instruction>"}},
 "provider": {"order": ["TypeSafe"], "allow_fallbacks": false}}
```

```
{"model":"typesafe/jev-1.13-20260917","answers":{"q":{"type":"noul","noul":0.89}},"usage":{"input_tokens":639,"output_tokens":20,"cost":0.000026838},"id":"gen-dec-1791981754-02XrN0xpPrUKjszUzunK","provider":"TypeSafe"}
```

Microsoft-Decision-1, to `https://openrouter.ai/api/v1/systemone`, HTTP 200:

```
{"model": "microsoft/microsoft-decision-1",
 "state": "<the state above>",
 "questions": {"q": {"type": "noul", "instructions": "<the decision instruction>"}},
 "provider": {"order": ["Azure"], "allow_fallbacks": false}}
```

```
{"model":"microsoft/microsoft-decision-1-20261009","answers":{"q":{"type":"noul","noul":0.9986749764288143}},"usage":{"input_tokens":309,"output_tokens":1,"cost":0.000012978},"id":"gen-dec-1791981754-DUr9c502iw198yF1C9bk","provider":"Azure"}
```

The pair is labelled `same`. Both answers are a "yes" at the cut 0.5. One pair says nothing
about quality.

---

## The candidates

Seven stages, asked in this order. The first three were measured on 2026-10-11, and their
answers come from the cache.

| Stage | Model | Notes |
|---|---|---|
| `arbiter_probe_qwen37` | `qwen/qwen3.7-flash`, Alibaba, thinking off | measured |
| `arbiter_probe_deepseek41` | `deepseek/deepseek-v4.1-flash`, DeepInfra, thinking off | measured |
| `arbiter_probe_gemini38` | `google/gemini-3.8-flash`, `google-ai-studio`, thinking on | measured; the proposal of 2026-10-11 |
| `arbiter_probe_jev113` | `typesafe/jev-1.13`, TypeSafe | new; a decision model |
| `arbiter_probe_msdecision1` | `microsoft/microsoft-decision-1`, Azure | new; a decision model; never the proposal |
| `arbiter_probe_qwen38` | `qwen/qwen3.8-flash`, Alibaba, thinking off | new |
| `arbiter_probe_qwen38_thinking` | `qwen/qwen3.8-flash`, Alibaba, thinking on | new |

- The two decision models are asked before the two Qwen3.8 stages. The cost of the stage
  with thinking is not known, and a ceiling must not cut the models this work is for.
- Qwen3.8 Flash is asked with thinking off and with thinking on. It costs cents, and the
  one candidate that thinks had the fewest wrong merges on 2026-10-11.
- **The router leaves the study.** The stage `arbiter_probe_jev` and the price row
  `typesafe/jev-router` are removed from `configs/models.yaml`. Its rows stay in
  `llm_calls`, which stores the cost of a call and prices nothing again. `CHANGELOG.md`
  keeps the report of its run.
- **Jev is a candidate like any other.** It has one provider, a price row and a dated
  release. So the rules "asked last", "never the proposal" and "stops nothing" of ADR-171
  end, and the stop rules lose the words "other than Jev".
- **Microsoft-Decision-1 is never the proposal.** Its weights change under one name, so it
  cannot be pinned as ADR-033 asks. It is measured and shown, and its line says why it is
  not proposed. Whether it may be the arbiter is the owner's decision after the study.

The new stages, in full:

```yaml
arbiter_probe_jev113:
  api: decisions
  model: typesafe/jev-1.13
  provider_order: [TypeSafe]
  allow_fallbacks: false
  total_timeout_s: 60

arbiter_probe_msdecision1:
  api: decisions
  model: microsoft/microsoft-decision-1
  provider_order: [Azure]
  allow_fallbacks: false
  total_timeout_s: 60

arbiter_probe_qwen38:
  model: qwen/qwen3.8-flash
  provider_order: [Alibaba]
  allow_fallbacks: false
  structured_outputs: true
  temperature: 0.0
  reasoning: false
  max_output_tokens: 100
  total_timeout_s: 60

arbiter_probe_qwen38_thinking:
  model: qwen/qwen3.8-flash
  provider_order: [Alibaba]
  allow_fallbacks: false
  structured_outputs: true
  temperature: 0.0
  reasoning: true
  max_output_tokens: 6000
  timeout_s: 240
  total_timeout_s: 240
```

Two more stages, `story_probe_jev113` and `story_probe_msdecision1`, are copies of the two
decision stages. They ask the story question, so its rows in `llm_calls` have their own
stage name.

Two new price rows: `typesafe/jev-1.13: {in: 0.042, out: 0}` and
`microsoft/microsoft-decision-1: {in: 0.042, out: 0}`. The row of `qwen/qwen3.8-flash`
exists.

---

## Calling a decision model

A change to the model layer (`llm-layer.md` points here).

### The stage

A stage of `configs/models.yaml` gets one new key, `api`. It is `chat` when absent, and
`decisions` for a decision model. Any other value raises at load time.

A `decisions` entry that names `structured_outputs`, `temperature`, `reasoning` or
`max_output_tokens` raises at load time. The API takes none of them, and a key that does
nothing would read as if it did. A default of the loader is not such a key: only a key
written in the file counts.

### The request and the answer

`LLMRequest` gets one field, `repeat`, which is 0 unless "Stability" below sets it. For a
`decisions` stage the provider reads a request this way:

| `LLMRequest` | The body |
|---|---|
| `user` | `state`, as a plain string |
| `system` | `questions.q.instructions` |
| | `questions.q.type` is `noul`; no `criteria` |
| the stage | `model`, and `provider` with `order` and `allow_fallbacks` |
| `schema`, `repeat` | not sent |

The provider posts the body to the path the first two calls found, with the same headers
and key as a chat call.

The answer becomes the `content` of an `LLMResult`, as JSON text: `{"noul": 0.93}`. So the
cache, `llm_calls`, the dollar ceiling and the check of the billed cost work with no
change.

- The request carries the schema of that content: an object with one required number
  `noul`, from 0 to 1, and no other field. It is checked on this side, as a chat answer is.
- `usage.input_tokens` and `usage.output_tokens` fill `LLMUsage`. `usage.cost` is the
  billed cost. `provider` and `model` fill `provider` and `answered_model` (ADR-154,
  ADR-177).
- An HTTP 200 answer with no number at `answers.q.noul`, or with a number outside 0 to 1,
  is a failed attempt and is not tried again: the same body would be billed for the same
  answer.
- An HTTP error and a timeout follow the rules of a chat call: up to three attempts.
- One request holds one question. Two questions about one pair are two requests.
- The calls run eight at a time, the default of the project. The documentation of Jev
  starts at eight too.

### The cache

The key of a `decisions` request holds two more fields, `api` and `repeat`. The key of a
chat request does not change, and `CACHE_VERSION` does not change: `api` enters a key only
when it is `decisions`, and `repeat` only when it is above 0. The schema is in the key, as
it is today.

The cached content is the probability, not a "yes" or a "no". So another cut costs no call.

A decision model gives slightly different numbers on two runs. The cache holds the first
good answer, so a replay on the same machine is stable. `eval/llm_cache/` is not in git. A
machine with an empty cache asks again and can get another number for the same pair.

---

## The arbiter with a decision model

- **The input** is the same text as for a chat model: the two items, each with its
  sentence, quote, names and post time, the earlier post first. It is the `state`.
- **The instruction.** The chat arbiter's instruction is in `clustering.md`, "The arbiter".
  It ends with these two sentences:

  ```
  When the items do not give enough to decide, answer false. Answer in "same" with true or
  false.
  ```

  The decision instruction is the same text, word for word, with those two sentences
  replaced by these two. Nothing else differs:

  ```
  When the items do not give enough to decide, the answer is no. Do both items report the
  same happening?
  ```

  Both instructions are English and hold no Cyrillic letter. The decision instruction is
  written once, here. It is not changed after an answer is seen.
- **Which instruction a stage gets** follows from its `api`. The functions that build the
  request and read the answer take the stage, not only its name.
- **Reading the answer.** For a chat stage: `same` of the content. For a decision stage:
  `noul` of the content, and it is a "yes" when it is at the cut or over it.

The comparison table so puts a model and its instruction on one line. A chat line and a
decision line differ in both.

---

## The study

`cluster study --arbiters` asks the candidates. For a decision candidate it keeps the
probability of each pair.

### What is asked, in order

1. The question "the same happening?", for the seven candidates in the order of the table.
2. The same question a second time, for each decision candidate ("Stability").
3. The story question, for each decision candidate that is measured.

So a ceiling cuts the story question first, then the second pass.

### The sets

The tables count on the sets of ADR-171: all labelled pairs, the pairs under the proposed
`t_high`, and the stratum `link`. Above the tables the report prints, for each set, its
number of pairs by label. So a count can be read against its total: "3 wrong merges" beside
"28 pairs that are not `same`".

### The comparison table

As on 2026-10-11, with seven lines. A decision candidate is counted at the cut 0.5.

- A pair with a failed call is left out of every count of its candidate, and the failed
  calls have their own column, as today.
- **The billed cost of one call** is the billed dollars of the paid calls of this run for
  the first question, over their number. A candidate with no paid call in this run takes
  the mean `billed_usd` of the rows of its stage in `llm_calls` of the schema that are not
  from the cache, are `ok` and have a bill. With no such row it is "not known", and a
  tie-break counts it as the dearest.

**The proposal** follows the rule of ADR-171: among the candidates that are measured and
found at least half of the `same` pairs under the proposed `t_high`, the one with the
fewest wrong merges there. On a tie the one that found more, then the one with the lower
billed cost of a call. Jev is no longer left out. Microsoft-Decision-1 is.

One line above the table says: a decision candidate is counted at 0.5 here, so the
proposal is not the best line of all tables.

Under each decision candidate the report prints the models that answered, with their
counts (ADR-177). It shows a release name that changed during the run.

### Stability

Each decision candidate answers the first question a second time, with `repeat` at 1. The
body is the same, and only the cache key differs.

Per decision candidate, one line: the pairs with two answers; how many of them change side
at 0.5; the largest difference between the two numbers; and the mean difference.

Every other table uses the first answer. The second pass changes no count and no proposal.
A failed second call leaves its pair out of this line only.

### The table of cuts

For each decision candidate that is measured, one line per cut: 0.5, 0.6, 0.7, 0.8 and 0.9.
On two sets, the pairs under the proposed `t_high` and all pairs: its "yes" answers, its
wrong merges by label, and the `same` pairs it found.

For information. It names no best cut.

### The table of the two-model mode

For each decision candidate that is measured, one line per middle zone: 0.3 to 0.7, 0.2 to
0.8, and 0.1 to 0.9.

- **The second model** is the chat candidate the proposal rule picks among the chat
  candidates alone. With no such candidate the table is not printed, and one line says so.
- **The answer of the mix** for a pair: "yes" when the probability is at the high number or
  over it, "no" when it is at the low number or under it, and the answer of the second model
  in between.
- A pair is left out when the decision call failed, or when the probability is in the
  middle and the call of the second model failed. Each line prints how many were left out.
- Each line prints: the labelled pairs in the middle; the "yes" answers, wrong merges and
  found pairs of the mix, on the same two sets; and a rough cost of a build.
- **The rough cost.** The study already counts the pairs a build sends to the arbiter at
  the proposed values, for the table of `t_low`. The rough cost is that number times the
  billed cost of a decision call, plus that number times the share in the middle times the
  billed cost of a call of the second model. The share is counted on the labelled pairs
  from the proposed `t_low` up to the proposed `t_high`. The line says that the labelled
  pairs are not a random sample of the pairs of a build.

For information. The mix is never the proposal. No call is made for this table.

### The question "the same story?"

Each measured decision candidate also answers a second question about every labelled pair,
through its `story_probe_*` stage. It is a first number for phase 6, where the editor
joins the steps of a story into one digest entry (ADR-164). Nothing in phase 5 reads it.

The same `state`, and this instruction, written once:

```
The input is two news items from Telegram channels. Each has a one-sentence summary, a
quote from its post, the names it mentions, and the time its post was published. Decide
whether both items belong to the same story: one chain of happenings that follow each
other, such as a leak and the release, the date of an event and the event itself, a plan
and its cancellation, a release and a reaction to it, a fact and its correction. Two items
that report the same happening belong to the same story. Two items about the same company,
product or person do not belong to the same story for that reason alone. When the items do
not give enough to decide, the answer is no. Do both items belong to the same story?
```

- A "yes" is right on a pair labelled `same` or `story`, and wrong on a pair labelled
  `different`.
- The table has one line per cut from 0.5 to 0.9, on all pairs: the "yes" answers, the
  wrong ones of the 39 `different` pairs, the found ones of the 38 `story` pairs, the found
  ones of the 143 `same` pairs, and the failed calls.
- The chat candidates do not get this question, so the table has no line to compare with.
- A failed story call changes nothing outside this table.

### Not measured, and the ceiling

- A candidate is "not measured" when over 10% of its calls of the first pass failed, or
  when the ceiling stopped that pass.
- A decision candidate that is not measured gets no second pass, no story question, and no
  line in the tables of cuts and of the two-model mode.
- The ceiling of the study is `budget.max_usd_per_run`, $2.00, unless `--max-usd` says
  otherwise. An answer from the cache costs nothing against it.

### Stop and report, do not tune

- there is no proposal for `t_high`;
- every candidate is "not measured";
- no candidate found half of the pairs labelled `same` under the proposed `t_high`.

When a stop rule fires, the code and the cached answers stay, the report is printed, and
nothing after the study is run.

---

## The build with a decision model

Built only when the study shows a usable decision candidate. With none, this part is not
built, and `CHANGELOG.md` says so.

- **The cut.** `configs/clustering.yaml` gets `arbiter_cut: 0.5`, and `cluster build` gets
  `--arbiter-cut`. A value that is not above 0 and under 1 raises at load time. Both are
  read only when the arbiter stage is a `decisions` stage. With a chat stage,
  `--arbiter-cut` is refused with one line, and the build stops at its start. ADR-190
  changed this: the committed value is `null`, one decision model with no cut in the file
  or the flag is refused, and a cut is refused with a middle stage
  (`two-model-arbiter.md`, "The settings").
- The report of a build with a decision stage names the cut in its line of merges.
  `clusters` gets no column for it.
- A failed call is a pair with no answer, as today (ADR-173). The joining rules do not
  change.
- The dry run needs no change. It prices a call by the mean cost of the paid calls of the
  stage in `llm_calls`, and the study has made such calls.
- The build can so run with one decision model as its arbiter. It cannot run the two-model
  mode.

---

## After the study

Points 3 to 5 of "Step 4 — the owner's decision" of `clustering.md` run again, with the
new proposal. `/goal` runs them, as ADR-172 says.

1. The dry run with the proposed `t_high`, `t_low` and candidate as flags. With a decision
   candidate, also `--arbiter-cut 0.5`. An estimate over $6 is reported and not run.
2. The trial build of `canon_v6` with the same flags, and `--max-usd` at the estimate plus
   one half. That flag is the dollar limit of the build; the $2.00 above is the limit of
   the study. With the proposal of 2026-10-11 again, every answer comes from the cache and
   the build costs nothing.
3. A throwaway script writes `eval/clusters/canon_v6_<date>.md`. It prints the tables of
   the study through the functions of the module and counts nothing itself. The file of
   2026-10-11 is deleted in the same commit: one file is the truth, and git keeps the old
   one.

The build prints the sentences of a stopped join, and it crashes when its output cannot
hold a Cyrillic letter (`TODO.md`, `## Discovered`). So the build is run in the foreground
with `$env:PYTHONUTF8 = '1'` set in the same PowerShell command.

### The file

The eight parts of `clustering.md`, "The file", with these changes:

- **Part 1, "One page",** gains the line of stability, the table of cuts and the table of
  the two-model mode, after the table of the candidates.
- **A part 9, "For phase 6",** at the end, holds the story table. It is not part of this
  decision.
- **The file ends with "What you decide"**: the points below, each with the tables that
  speak to it.

### What the owner decides

As ADR-172 says, with two more points:

- `t_high` and `t_low`;
- the model of `dedup_arbiter`, and the cut when it is a decision model;
- yes or no to the clusters;
- whether the two-model mode gets a design of its own. It would change the joining rules
  and the rule for a pair with no answer (ADR-170, ADR-173). This file does not design it.

**One trial build exists: the proposal's, and at the cut 0.5 when the proposal is a
decision model.** The owner's "yes" is a yes to those clusters. A choice of another model
or another cut is a new trial build and a new file before the "yes", as a changed value
already is (`clustering.md`, "What the owner decides"). When that choice is a decision
model and the build cannot take one yet, the part "The build with a decision model" is
built first.

---

## Where a decision model fits in this project

The owner asked for this map. It is not work: only the first line is measured here, and
each other use is measured when its phase is built. "Fits by shape" means that the answer
the stage needs is one a decision model can give. It says nothing about quality, and no
call on Russian text stands behind it.

A decision model answers yes or no, one of up to 255 fixed options, or a score of up to 10
levels. It reads text only and writes none.

| Use | Phase | What it would answer | Fit |
|---|---|---|---|
| The clustering arbiter | 5 | The same happening, yes or no | measured here |
| The query parser | 8 | One topic of the list, with a confidence. ADR-025 serves a cached digest above a confidence bar. It is the one call a user waits for | fits by shape; ADR-123 names it |
| "The same story?" for the editor | 6 | Two clusters are steps of one story, yes or no | fits by shape; a first number comes from this work |
| The channel role | 8 | One of the five roles, with a confidence for the admin queue | fits by shape; the volume is tiny, so the gain is the confidence |
| The parent check of `keywords build` | 3 | Per group: inside the common section, yes or no | small: it cannot name the parent, and it saves at most $0.13 a build (ADR-135) |
| A check of the digest text, and an eval judge | 6, 7 | The text says only what the skeleton says, yes or no | open: no design asks for it |
| A near-duplicate check of a tag candidate | 8 | One of the existing values, or none | small: about 124 candidates |
| Canonicalizer, second try, group namer, editor skeleton, renderer | | | none: they write text. ADR-086 and ADR-114 already refused two such uses |
| The ranker | 5 | | none: it calls no model |

---

## Testing

Every test uses a fake transport or a fake provider. No test calls a model.

- the stage: `api` is `chat` when absent; another value raises; a `decisions` entry that
  names `temperature`, `structured_outputs`, `reasoning` or `max_output_tokens` raises, and
  one that names none of them loads
- the body of a `decisions` request: `state`, one `noul` question with the instruction, the
  provider pin; no `messages`, no `temperature`, no `response_format`, no `repeat`
- the path: a `decisions` stage posts to the path the first two calls found, a chat stage
  to `/chat/completions`
- the answer: the probability becomes the content; the tokens, the billed cost, the provider
  and the model that answered are read; an HTTP 200 answer with no number, and one with a
  number outside 0 to 1, fail after one attempt
- the cache: the key of a chat request is the same as before this change, proven on a
  stored key; a `decisions` request and a chat request with the same text have two keys; a
  request with `repeat` 1 has another key than the same request with 0
- the arbiter: a chat stage gets the chat instruction and a decision stage the decision
  instruction; the two differ in their last two sentences only; neither holds a Cyrillic
  letter; a probability at the cut is a "yes" and one under it a "no"
- the study: the candidates in the order of this file; the `CANDIDATE_STAGES` tuple holds
  neither the router's stage nor a story stage; `configs/models.yaml` has no stage
  `arbiter_probe_jev` and no price `typesafe/jev-router`; Jev can be the proposal and
  Microsoft-Decision-1 cannot; the billed cost of a candidate whose answers all come from
  the cache is read from `llm_calls`, and "not known" loses a tie
- the tables, on hand-made probabilities: the totals of the sets; the table of cuts; the
  line of stability with a pair that changes side; the mix with each of its three cases, a
  pair left out for a failed decision call, a pair in the middle left out for a failed chat
  call, and a pair outside the middle kept with a failed chat call; the second model is the
  proposal among the chat candidates, and no table without one; the rough cost; the story
  table, with `same` and `story` as right and `different` as wrong
- the order: the first pass, then the second pass, then the story question, and a ceiling
  cuts them from the end; a decision candidate that is not measured gets no second pass and
  no story question; a failed story call and a failed second call do not make a candidate
  "not measured"; each stop rule
- the build, when that part is built: with a decision stage and a fake provider it writes
  clusters; a second build asks no model; another cut on the same cache asks no model;
  `--arbiter-cut` with a chat stage is refused; a cut of 0, of 1 and of 1.5 raises

---

## Cost

Estimates, not measured.

- Jev 1.13 and Microsoft-Decision-1: 660 calls each, of about 450 input tokens. About $0.01
  to $0.03 a model.
- Qwen3.8 Flash with thinking off: 220 calls, about $0.02.
- Qwen3.8 Flash with thinking on: 220 calls. Not known; about $0.10 to $0.30.
- The three measured candidates: nothing, from the cache.
- A build of `canon_v6` with Jev as the arbiter: about 1,700 calls, about $0.03. With
  Gemini it was $1.79.

---

## Risks

1. **A weak line has no named cause.** The documentation of Jev says nothing about Russian.
   A weak line of a decision model can come from Russian input, from the English
   instruction on Russian input, from the cut 0.5, or from the model. The table cannot
   tell them apart.
2. **Fitted numbers.** A cut or a middle zone read from the tables is fitted on the labels
   that also compare the models. The chat candidates get no such fitting. Seven candidates,
   five cuts and three zones are many comparisons for 77 pairs that are not `same`: a
   difference of one or two wrong merges is inside the noise, and the proposal rule still
   picks on it. The owner's reading of the clusters stays the only check from outside.
3. **Stability.** A decision model has no temperature, and its numbers move between runs.
   The second pass measures it once, on 220 pairs. The trial build is one draw too, and
   `eval/llm_cache/` is not in git: a build on a machine with an empty cache can give other
   clusters than the ones the owner accepted. Microsoft-Decision-1 changes its weights under
   one name, so its cached answers can come from two sets of weights with no mark.
4. **An API read from documents.** `/api/v1/systemone` is the path of the design. Every
   example of the documentation is Jev, and the second path is marked alpha. The first two
   calls are the check, and they come before any code.
5. **The story number is a first look.** It is asked of items, not of clusters. Phase 6 may
   ask another question. Only decision models are asked, so nothing stands beside the
   number, and 181 of the 220 pairs are a right "yes".
6. **One trial build.** The clusters the owner reads are those of one model and one cut.

Checked against: the three endpoint lists read on 2026-10-12; the request and answer
schemas of the documentation; `build_body`, `_attempt` and `make_client` in
`llm/openrouter.py`; `cache_key` in `llm/cache.py`; `StageRouting` and `_price` in
`llm/routing.py`; `arbiter_request`, `read_arbiter`, `_estimate`, `score_answers`,
`propose_candidate`, `billed_per_call` and `CANDIDATE_STAGES` in `pipeline/clusterer.py`;
`LLMCall.billed_usd` in `db/models.py`; `.gitignore`; the 220 labels of
`eval/gold/pairs.jsonl`.

---

## Out of scope

No two-model mode in the build. No decision model in another stage. No new label and no
new sample. No change to the proposal rules for `t_high` and `t_low`, to the joining rules
or to the chat arbiter's instruction. No story question for a chat model. No measurement of
a pair in both orders (`TODO.md`, `## Discovered`). No fix of the Cyrillic crash of the
build.
