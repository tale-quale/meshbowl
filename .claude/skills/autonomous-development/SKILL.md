---
name: autonomous-development
description: Execute the current PLAN.md outcome in small, verified increments. Invoked by the user, typically inside a /goal loop.
disable-model-invocation: false
---

# Autonomous Development

Execute the current unfinished outcome in `PLAN.md`. Only that. This skill implements decisions; it does not make them.

**Earliest phase first.** When `## Now` holds work attributed to more than one phase, take the earliest incomplete phase before any later one, whenever the current outcome doesn't depend on it. Fixes from an earlier phase outrank new work, so tails don't accumulate. Say which phase you're working in when you report.

## Goal condition

`/goal` sets a completion condition and re-runs you until a small evaluator judges it met. The condition is the directive, so it must name this skill and must make waiting a terminal state — otherwise the loop keeps pushing turns at you while you wait for an answer, and the pressure is to answer yourself. One condition covers every run:

```
/goal Follow the autonomous-development skill: implement the current outcome
from PLAN.md and TODO.md ## Now until its acceptance criteria pass and
verification is green. The goal is equally met when the response ends with the
literal line AWAITING USER DECISION. End with a report of what changed, the
evidence, and any new ## Discovered entries with their phase.
```

Draining the `## Discovered` queue needs no goal of its own — that is design dialogue, run under `brainstorming`. Once those entries reach `## Now`, this same condition picks them up, because of the ordering rule below.

## Start

Read `PLAN.md`, project `CLAUDE.md`, `TODO.md` (both sections), and only the relevant `docs/epics/`. Inspect the implementation before changing it.

If the outcome has no concrete acceptance criteria, don't invent them: that is an ambiguity, so hand it to `brainstorming`, the only skill that writes `## Now`.

## Iteration

1. Take the smallest meaningful unit advancing the outcome.
2. Define its acceptance criterion and verification method.
3. Inspect or measure current state when relevant.
4. Implement it completely.
5. Verify actual behavior.
6. On failure, fix the underlying cause before continuing.
7. Never weaken tests, assertions, validation or quality gates to pass.
8. Update `CHANGELOG.md` and `docs/epics/` only when actual state or durable knowledge changes. In `PLAN.md` record status only — never add or redefine an outcome.
9. Re-read `PLAN.md` before the next unit.

Prefer complete vertical slices. Don't expand scope for cleanup, refactoring, optimization, speculative features or polish. Implement dependencies early only when they genuinely unblock the outcome. Preserve architecture and invariants unless the outcome changes them.

## Out-of-scope findings

Don't fix, don't ask, don't propose a solution anywhere. Append the facts to `TODO.md ## Discovered`, tagged with the phase they belong to (format in global `CLAUDE.md`), and continue the iteration unchanged. Never a reason to interrupt it.

## Decisions

Routine choices settled by `PLAN.md`, project `CLAUDE.md`, `## Now`, `docs/epics/`, existing code or conventions: decide and continue.

Product, architectural, requirement or behavioral choices — including anything that would change existing architecture or contradict a documented decision: stop. Measuring the alternatives does not make such a choice routine. Gather the evidence, then hand the decision over; never pick an option and report it shipped.

To hand it over, invoke `brainstorming` with the blocking question and the evidence, ask its first question, and stop. Once the decision is settled and persisted, resume implementation from where it stopped — a new `/goal` may be needed, since the goal clears when you stop.

## Verification

Strongest applicable evidence, in order: automated tests or smoke suites, deterministic runtime checks, runtime inspection, reproducible manual verification, static inspection. For bug fixes, reproduce the failure and verify it's gone. For measurable changes, record before and after. Compilation is not behavioral proof. Project procedures: `verification.md`.

## Stop

Stop when the outcome is complete; a decision is required; the environment can't establish correctness; continuing needs materially more scope; a regression can't be resolved confidently; an invariant would be violated with no rule resolving it; or the user interrupts.

Repeated failure or architectural deadlock: `recovery.md`.

Report in plain language (global `CLAUDE.md`): what now works differently, what it cost, what's left. Keep the evidence to what backs those claims; the rest stays in the files unless I ask. Always state whether `TODO.md ## Discovered` is empty — a goal evaluator reads only what you surface in the transcript, never the files.

Every stop that waits on the user ends with the `AWAITING USER DECISION` line (global `CLAUDE.md`).

## Discovered queue

Don't drain the queue on your own initiative — the user decides when to spend time on it.

When the run ends, list what `## Discovered` holds, grouped by phase, earliest first, so the user can see the tails. Then stop. Turning an entry into real work is design, and design runs under `brainstorming` when the user asks for it.

## Completion

An iteration is complete when its acceptance criteria pass and it leaves no known defect. The outcome is complete when its intended behavior is implemented and verified — not when it compiles, and not merely because further improvement is possible.