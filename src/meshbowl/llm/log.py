"""Every model call becomes one ``llm_calls`` row — cache hits included (ADR-065).

The provider never writes the row. It returns an :class:`LLMResult` and the caller
writes it, adding ``ref_table`` and ``ref_id`` for the object the call was about —
``posts`` and the post id, for the canonicalizer. That keeps a database session out of
the provider, so the provider is testable without Postgres, and it is the pattern
``fetch_log`` already follows.

**Hits are logged too.** "The second run costs nothing" is the phase 3 exit criterion,
and unlogged hits make it a claim nobody can check. The cache-hit rate is also the
first number to look at when a replay unexpectedly costs money.

**Rows are written as the run proceeds, not held to the end.** A run killed halfway
still accounts for what it spent.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import UTC, datetime

from sqlalchemy.ext.asyncio import AsyncSession

from meshbowl.db.models import LLMCall
from meshbowl.llm.base import LLMResult


async def record_calls(
    session: AsyncSession,
    results: Sequence[LLMResult],
    ref_table: str | None = None,
    ref_id: int | None = None,
    *,
    now: datetime | None = None,
) -> None:
    """Insert one row per result, in one batch.

    ``cost_usd`` goes in as a string: the column is ``Numeric(12, 8)`` and routing it
    through a float would round a fraction of a cent away before Postgres ever sees it.
    ``billed_usd`` goes in the same way, and an answer with no bill stays null (ADR-146).
    ``paid_attempts`` says how many attempts those sums hold (ADR-150).
    """
    if not results:
        return
    created_at = now or datetime.now(UTC)
    session.add_all(
        [
            LLMCall(
                stage=result.stage,
                model=result.model,
                provider=result.provider,
                prompt_sha256=result.prompt_sha256,
                input_tokens=result.usage.input_tokens,
                output_tokens=result.usage.output_tokens,
                cached_tokens=result.usage.cached_tokens,
                cost_usd=str(result.cost_usd),
                billed_usd=None if result.billed_usd is None else str(result.billed_usd),
                paid_attempts=result.paid_attempts,
                latency_ms=result.latency_ms,
                status=result.status,
                error=result.error,
                from_cache=result.from_cache,
                ref_table=ref_table,
                ref_id=ref_id,
                created_at=created_at,
            )
            for result in results
        ]
    )
    await session.flush()
