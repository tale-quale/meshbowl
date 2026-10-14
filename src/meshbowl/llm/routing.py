"""``configs/models.yaml`` in: which model each stage gets, and what it costs.

Design in ``docs/epics/llm-layer.md``; the decisions are ADR-033, ADR-065, ADR-066,
ADR-146 and ADR-147.

Three rules live here, and each one exists because the quiet failure is worse than
the loud one.

**A stage whose model has no price raises at load time.** Not at call time, and not
as a zero. A stage that costs nothing is indistinguishable from a stage nobody ran.

**Cost is computed from this table only.** Never from a figure the provider reports.
A renamed field on their side would turn the cost history into silent zeros, and
nobody reads a cost dashboard closely enough to notice it going flat. The cost
OpenRouter billed is stored beside it and compared with it (ADR-146): a check, never
the source.

**The ceiling is a hard stop, exactly like the daily request budget.** Its job is to
bound the damage from a prompt edit that makes the model verbose, and a warning does
not bound anything. Cache hits cost zero, so a replay can never trip it.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path
from typing import Any

import yaml

from meshbowl.llm.base import LLMRequest, LLMUsage

CONFIG_PATH = Path(__file__).resolve().parents[3] / "configs" / "models.yaml"

PER_MILLION = Decimal(1_000_000)

DEFAULT_MAX_USD_PER_RUN = Decimal("2.0")

#: The two kinds of call a stage can make (ADR-183). A chat model answers with text; a
#: decision model returns the probability of "yes" and writes no text.
CHAT = "chat"
DECISIONS = "decisions"
APIS = (CHAT, DECISIONS)

#: Keys a `decisions` stage may not name. The API takes none of them, and a key that does
#: nothing would read as if it did.
NOT_FOR_DECISIONS = ("structured_outputs", "temperature", "reasoning", "max_output_tokens")


class BudgetExceeded(RuntimeError):
    """The dollar ceiling for this run is spent."""

    def __init__(self, spent: Decimal, budget: Decimal) -> None:
        super().__init__(f"run budget exceeded: ${spent:.4f} of ${budget:.2f}")
        self.spent = spent
        self.budget = budget


@dataclass(frozen=True, slots=True)
class Price:
    """USD per million tokens, as published."""

    input_per_mtok: Decimal
    output_per_mtok: Decimal
    #: Input the provider served from its own prompt cache (ADR-147). ``None`` prices
    #: that input at ``input_per_mtok``, as every row did before.
    cached_per_mtok: Decimal | None = None

    def of(self, usage: LLMUsage) -> Decimal:
        """The table cost, by the rule of the bill: fresh input, cached input, output.

        Cached input is capped at the input tokens, so a provider that reports more of
        it than it was sent cannot push the fresh part below zero.
        """
        cached = min(usage.cached_tokens, usage.input_tokens)
        cached_rate = self.input_per_mtok if self.cached_per_mtok is None else self.cached_per_mtok
        return (
            Decimal(usage.input_tokens - cached) * self.input_per_mtok
            + Decimal(cached) * cached_rate
            + Decimal(usage.output_tokens) * self.output_per_mtok
        ) / PER_MILLION


@dataclass(frozen=True, slots=True)
class StageRouting:
    """One entry under ``stages:`` — routing only, no prices (ADR-065)."""

    stage: str
    model: str
    provider_order: tuple[str, ...] = ()
    allow_fallbacks: bool = False
    #: Absent means off. The renderer writes Russian prose, not JSON, and a
    #: response_format it never asked for would be sent on its behalf.
    structured_outputs: bool = False
    temperature: float = 0.0
    #: Passed to httpx, which applies it to connect, read, write and pool alike. It is
    #: therefore a gap-between-bytes timeout, not a deadline: a slow but continuous
    #: response never trips it. ``total_timeout_s`` is the deadline (ADR-070).
    timeout_s: float | None = None
    #: Wall clock for one attempt, end to end. Bounds the case ``timeout_s`` cannot see.
    total_timeout_s: float | None = None
    #: Ceiling on the response, in tokens. Nothing else bounds one: a 43-character post
    #: produced 237,288 characters of truncated JSON, three times over (ADR-070). A
    #: request may override it; the stage value is the floor under every call.
    max_output_tokens: int | None = None
    #: Thinking mode. ``None`` sends nothing and leaves the model's own default;
    #: ``False`` turns it off. A reasoning model bills the tokens it thinks with even
    #: though they never come back as content, which is what ADR-069 measured. Keeping
    #: it a plain tri-state is what makes the thinking on/off A/B a config flip.
    reasoning: bool | None = None
    #: ``chat`` when the entry names none, ``decisions`` for a decision model (ADR-183).
    api: str = CHAT


@dataclass(frozen=True, slots=True)
class Routing:
    """Everything in ``configs/models.yaml`` that governs a model call."""

    version: int = 1
    stages: dict[str, StageRouting] = field(default_factory=dict)
    prices: dict[str, Price] = field(default_factory=dict)
    max_usd_per_run: Decimal = DEFAULT_MAX_USD_PER_RUN

    @classmethod
    def load(cls, path: Path | None = None) -> Routing:
        raw = yaml.safe_load((path or CONFIG_PATH).read_text(encoding="utf-8"))
        prices = {
            str(model): _price(str(model), entry)
            for model, entry in (raw.get("prices") or {}).items()
        }
        stages: dict[str, StageRouting] = {}
        for name, entry in (raw.get("stages") or {}).items():
            stage = _stage(str(name), entry)
            if stage.model not in prices:
                raise ValueError(
                    f"stage {stage.stage!r} routes to {stage.model!r}, "
                    f"which has no entry under prices:"
                )
            stages[stage.stage] = stage
        budget = raw.get("budget") or {}
        return cls(
            version=int(raw.get("version", 1)),
            stages=stages,
            prices=prices,
            max_usd_per_run=Decimal(str(budget.get("max_usd_per_run", DEFAULT_MAX_USD_PER_RUN))),
        )

    def stage(self, name: str) -> StageRouting:
        try:
            return self.stages[name]
        except KeyError:
            raise KeyError(f"no stage {name!r} in configs/models.yaml") from None

    def price(self, model: str, usage: LLMUsage) -> Decimal:
        """What those tokens cost on that model, from the table and nowhere else."""
        try:
            return self.prices[model].of(usage)
        except KeyError:
            raise KeyError(f"no price for model {model!r} in configs/models.yaml") from None


def _price(model: str, entry: Any) -> Price:
    if not isinstance(entry, dict) or "in" not in entry or "out" not in entry:
        raise ValueError(f"price for {model!r} needs both `in` and `out`")
    cached = entry.get("cached")
    if cached is not None and (
        isinstance(cached, bool)
        or not isinstance(cached, (int, float))
        or not math.isfinite(cached)
        or cached < 0
    ):
        raise ValueError(
            f"price for {model!r} has a `cached` that is not a number at or above zero: {cached!r}"
        )
    return Price(
        input_per_mtok=Decimal(str(entry["in"])),
        output_per_mtok=Decimal(str(entry["out"])),
        cached_per_mtok=None if cached is None else Decimal(str(cached)),
    )


def _stage(name: str, entry: Any) -> StageRouting:
    if not isinstance(entry, dict) or "model" not in entry:
        raise ValueError(f"stage {name!r} needs a `model`")
    api = entry.get("api", CHAT)
    if api not in APIS:
        raise ValueError(f"stage {name!r} has `api: {api}`, and it can be chat or decisions")
    if api == DECISIONS:
        # Only a key written in the file counts, not a default of this loader.
        named = [key for key in NOT_FOR_DECISIONS if key in entry]
        if named:
            raise ValueError(
                f"stage {name!r} calls a decision model, which takes no {', '.join(named)}"
            )
    timeout = entry.get("timeout_s")
    total_timeout = entry.get("total_timeout_s")
    cap = entry.get("max_output_tokens")
    reasoning = entry.get("reasoning")
    return StageRouting(
        stage=name,
        model=str(entry["model"]),
        provider_order=tuple(str(item) for item in entry.get("provider_order") or ()),
        allow_fallbacks=bool(entry.get("allow_fallbacks", False)),
        structured_outputs=bool(entry.get("structured_outputs", False)),
        temperature=float(entry.get("temperature", 0.0)),
        timeout_s=None if timeout is None else float(timeout),
        total_timeout_s=None if total_timeout is None else float(total_timeout),
        max_output_tokens=None if cap is None else int(cap),
        reasoning=None if reasoning is None else bool(reasoning),
        api=str(api),
    )


def output_cap(stage: StageRouting, request: LLMRequest) -> int | None:
    """The token ceiling this call actually gets: the request's, else the stage's.

    One function rather than the same ``or`` in two files, because the body and the
    cache key have to agree. A cap changes the answer — a truncated response is a
    different answer — so it belongs in the key as much as the temperature does.
    """
    if request.max_output_tokens is not None:
        return request.max_output_tokens
    return stage.max_output_tokens


@dataclass(slots=True)
class CostBudget:
    """A running total checked against the ceiling, one call at a time.

    ``charge`` records what was spent and *then* raises, so the caller's report says
    where the run stopped rather than pretending the last call was free. The run stops
    cleanly the way ``corpus capture`` stops on a spent request budget: what is written
    stays written, and the exit code is non-zero.
    """

    limit: Decimal
    spent: Decimal = field(default_factory=lambda: Decimal(0))

    @classmethod
    def from_routing(cls, routing: Routing, limit: Decimal | None = None) -> CostBudget:
        return cls(limit=routing.max_usd_per_run if limit is None else limit)

    @property
    def remaining(self) -> Decimal:
        return self.limit - self.spent

    def charge(self, amount: Decimal) -> None:
        self.spent += amount
        if self.spent > self.limit:
            raise BudgetExceeded(self.spent, self.limit)
