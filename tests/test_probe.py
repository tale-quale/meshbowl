"""`canon probe` against the committed fixture snapshot.

No test calls a real model. The schema is first canonicalized through `FakeProvider`, so
the gates have rows to read, and the probe then runs on a second `FakeProvider`.

The canned quote in `tests.test_canon.news_item` is in no post, so every item the first
run writes has a null fragment. That is what gives gate 1 something to select.
"""

from __future__ import annotations

import json
from dataclasses import replace
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest
import pytest_asyncio
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from structlog.testing import capture_logs

from meshbowl.cli import _print_probe
from meshbowl.db.base import Base
from meshbowl.db.models import Channel, News, Post
from meshbowl.llm.base import LLMRequest, LLMResult
from meshbowl.llm.routing import Routing
from meshbowl.pipeline.canon import Canonicalize
from meshbowl.pipeline.corpus import load_snapshot
from meshbowl.pipeline.facets import Vocabulary, seed_facets
from meshbowl.pipeline.probe import (
    GATE_EMPTY,
    GATE_FRAGMENT,
    PROBE_ARMS,
    PROBE_MIN_TEXT_CHARS,
    Probe,
    gate_posts,
    probe_path,
    snapshot_window,
    write_probe,
)
from tests.conftest import FakeAnswer, FakeProvider
from tests.test_canon import (
    FIXTURE_POSTS,
    KEYWORDS,
    QUOTE_IN_NO_POST,
    add_alias,
    answer,
    cached,
    fixture_snapshot,
    news_item,
)
from tests.test_canon import TWO_UNVERIFIED as TWO_ITEMS

#: An order the model wrote that is not the order of the alphabet.
WRITTEN_KEYWORDS = ("технологии", "безопасность", "искусственный интеллект")

#: Two unverified items again: the first with keywords, the second with none.
WITH_AND_WITHOUT_KEYWORDS = answer(
    news_item(
        "Компания выпустила новую модель.",
        keywords=WRITTEN_KEYWORDS,
        fragment=QUOTE_IN_NO_POST,
    ),
    news_item(
        "Регулятор ограничил использование моделей.",
        keywords=(),
        fragment=QUOTE_IN_NO_POST,
    ),
)


async def canonicalize(session: AsyncSession, root: Path, content: str) -> None:
    """Load the fixture snapshot, seed it, and give every post the same answer."""
    await load_snapshot(session, fixture_snapshot())
    await seed_facets(session, Vocabulary.load())
    fake = FakeProvider(FakeAnswer(content=content))
    await Canonicalize(cached(fake, root), session, routing=Routing.load()).run()


@pytest_asyncio.fixture
async def canonicalized(committing_session: AsyncSession, tmp_path: Path) -> AsyncSession:
    """The fixture snapshot, seeded, with two unverified items on every post."""
    await canonicalize(committing_session, tmp_path / "canon", TWO_ITEMS)
    return committing_session


async def post_ids(session: AsyncSession) -> list[tuple[str, int, int, int]]:
    """Every post as (channel, msg_id, id, text length), in probe order."""
    rows = (
        await session.execute(
            select(Channel.username, Post.msg_id, Post.id, func.length(Post.text))
            .join(Channel, Channel.id == Post.channel_id)
            .order_by(Channel.username, Post.msg_id)
        )
    ).all()
    return [(username, msg_id, post_id, length or 0) for username, msg_id, post_id, length in rows]


async def table_counts(session: AsyncSession) -> dict[str, int]:
    counts: dict[str, int] = {}
    for table in Base.metadata.sorted_tables:
        counts[table.name] = (
            await session.execute(select(func.count()).select_from(table))
        ).scalar_one()
    return counts


def probe(session: AsyncSession, fake: FakeProvider, root: Path, **kwargs: Decimal) -> Probe:
    return Probe(cached(fake, root), session, routing=Routing.load(), concurrency=4, **kwargs)


# ------------------------------------------------------------------------------- gates


async def test_gate_1_selects_posts_with_an_unverified_quote_and_nothing_else(
    canonicalized: AsyncSession,
) -> None:
    posts = await post_ids(canonicalized)
    kept = {post_id for _channel, _msg_id, post_id, _length in posts[:3]}
    # Every other post gets a verified quote, so only the first three fail the gate.
    for _channel, _msg_id, post_id, _length in posts[3:]:
        await canonicalized.execute(
            News.__table__.update().where(News.post_id == post_id).values(fragment="цитата")
        )

    selected = await gate_posts(canonicalized)

    assert {entry.post.id for entry in selected} == kept
    assert {entry.gate for entry in selected} == {GATE_FRAGMENT}
    assert [(entry.channel, entry.msg_id) for entry in selected] == [
        (channel, msg_id) for channel, msg_id, _post_id, _length in posts[:3]
    ]


async def test_gate_2_selects_long_posts_with_no_news_and_nothing_else(
    canonicalized: AsyncSession,
) -> None:
    posts = await post_ids(canonicalized)
    long_posts = {post_id for *_rest, post_id, length in posts if length >= PROBE_MIN_TEXT_CHARS}
    short_posts = {post_id for *_rest, post_id, length in posts if length < PROBE_MIN_TEXT_CHARS}
    # The fixture has to hold both kinds, or this test proves nothing about the threshold.
    assert long_posts
    assert short_posts
    await canonicalized.execute(delete(News))

    selected = await gate_posts(canonicalized)

    assert {entry.post.id for entry in selected} == long_posts
    assert {entry.gate for entry in selected} == {GATE_EMPTY}


async def test_a_post_with_verified_quotes_passes_both_gates(canonicalized: AsyncSession) -> None:
    await canonicalized.execute(News.__table__.update().values(fragment="цитата"))

    assert await gate_posts(canonicalized) == []


async def test_a_gate_post_carries_its_channels_username_and_every_alias(
    canonicalized: AsyncSession,
) -> None:
    """An arm reads the prompt the stage read, so it needs the same link filter (ADR-078)."""
    _channel_id, username = await add_alias(canonicalized, "an_alias")

    selected = await gate_posts(canonicalized)

    assert len(selected) == FIXTURE_POSTS
    for entry in selected:
        expected = (username, "an_alias") if entry.channel == username else (entry.channel,)
        assert entry.post.own_usernames == expected


async def test_limit_keeps_the_first_gate_posts_in_order(canonicalized: AsyncSession) -> None:
    everything = await gate_posts(canonicalized)
    limited = await gate_posts(canonicalized, limit=2)

    assert len(everything) == FIXTURE_POSTS
    assert limited == everything[:2]


# --------------------------------------------------------------------------------- run


async def test_three_arms_produce_three_lines_per_post(
    canonicalized: AsyncSession, tmp_path: Path
) -> None:
    fake = FakeProvider(FakeAnswer(content=TWO_ITEMS))
    report, payload = await probe(canonicalized, fake, tmp_path / "probe").run()
    lines = [json.loads(line) for line in payload.decode("utf-8").splitlines()]

    assert report.gates == {GATE_FRAGMENT: FIXTURE_POSTS, GATE_EMPTY: 0}
    assert report.posts == FIXTURE_POSTS
    assert report.lines == len(lines) == FIXTURE_POSTS * len(PROBE_ARMS)
    assert fake.calls == FIXTURE_POSTS * len(PROBE_ARMS)

    by_post: dict[str, list[str]] = {}
    for line in lines:
        by_post.setdefault(line["permalink"], []).append(line["arm"])
    assert len(by_post) == FIXTURE_POSTS
    assert all(arms == list(PROBE_ARMS) for arms in by_post.values())

    routing = Routing.load()
    assert {(line["arm"], line["model"], line["reasoning"]) for line in lines} == {
        (arm, routing.stage(arm).model, routing.stage(arm).reasoning) for arm in PROBE_ARMS
    }
    assert {arm: counts.called for arm, counts in report.arms.items()} == dict.fromkeys(
        PROBE_ARMS, FIXTURE_POSTS
    )
    assert report.cost_usd == sum((counts.cost_usd for counts in report.arms.values()), Decimal(0))
    assert report.ok


async def test_a_line_carries_the_arm_answer_and_the_stage_baseline(
    canonicalized: AsyncSession, tmp_path: Path
) -> None:
    fake = FakeProvider(FakeAnswer(content=TWO_ITEMS))
    _report, payload = await probe(canonicalized, fake, tmp_path / "probe").run(limit=1)
    line = json.loads(payload.decode("utf-8").splitlines()[0])

    assert line["gate"] == GATE_FRAGMENT
    assert line["status"] == "ok"
    assert line["raw"] == TWO_ITEMS
    assert [item["fragment_verified"] for item in line["items"]] == [False, False]
    assert [item["event_type"] for item in line["items"]] == ["release", "regulation"]
    assert line["items"][0]["facets"][0] == {
        "axis": "event_type",
        "slug": "release",
        "confidence": 0.9,
    }
    assert line["items"][0]["entities"][0]["name"] == "OpenAI"
    assert set(line["usage"]) == {"input_tokens", "output_tokens", "cached_tokens"}
    assert line["cost_usd"] > 0
    assert line["baseline"]["model"] == Routing.load().stage("canonicalizer").model
    assert [item["canonical_sentence"] for item in line["baseline"]["items"]] == [
        item["canonical_sentence"] for item in line["items"]
    ]
    assert line["baseline"]["items"][0]["fragment"] is None


async def test_an_arm_line_carries_the_keywords_in_the_written_order(
    canonicalized: AsyncSession, tmp_path: Path
) -> None:
    """Not sorted like facets and entities, and an item with none carries `[]` (ADR-142)."""
    fake = FakeProvider(FakeAnswer(content=WITH_AND_WITHOUT_KEYWORDS))
    _report, payload = await probe(canonicalized, fake, tmp_path / "probe").run(limit=1)
    line = json.loads(payload.decode("utf-8").splitlines()[0])

    assert [item["keywords"] for item in line["items"]] == [list(WRITTEN_KEYWORDS), []]


async def test_a_baseline_line_carries_the_keywords_in_the_written_order(
    committing_session: AsyncSession, tmp_path: Path
) -> None:
    """What the stage stored, in the stored order, as the export gives it (ADR-142)."""
    await canonicalize(committing_session, tmp_path / "canon", WITH_AND_WITHOUT_KEYWORDS)
    fake = FakeProvider(FakeAnswer(content=TWO_ITEMS))
    _report, payload = await probe(committing_session, fake, tmp_path / "probe").run(limit=1)
    line = json.loads(payload.decode("utf-8").splitlines()[0])

    assert [item["keywords"] for item in line["baseline"]["items"]] == [
        list(WRITTEN_KEYWORDS),
        [],
    ]
    # The arm answered with the keywords of the other answer, and the two do not mix.
    assert [item["keywords"] for item in line["items"]] == [list(KEYWORDS), list(KEYWORDS)]


async def test_a_failed_call_still_writes_its_line(
    canonicalized: AsyncSession, tmp_path: Path
) -> None:
    fake = FakeProvider(FakeAnswer(content="{", status="error", error="response is not JSON"))
    report, payload = await probe(canonicalized, fake, tmp_path / "probe").run(limit=1)
    lines = [json.loads(line) for line in payload.decode("utf-8").splitlines()]

    assert len(lines) == len(PROBE_ARMS)
    assert {line["status"] for line in lines} == {"error"}
    assert {line["error"] for line in lines} == {"response is not JSON"}
    assert all(line["items"] == [] for line in lines)
    assert all(counts.failures == 1 for counts in report.arms.values())


async def test_a_probe_run_leaves_every_table_count_unchanged(
    canonicalized: AsyncSession, tmp_path: Path
) -> None:
    """Not `news`, not facets, not entities, not candidates, not `llm_calls` (ADR-072)."""
    before = await table_counts(canonicalized)
    assert before["news"] == FIXTURE_POSTS * 2

    fake = FakeProvider(FakeAnswer(content=TWO_ITEMS))
    report, _payload = await probe(canonicalized, fake, tmp_path / "probe").run()

    assert report.lines == FIXTURE_POSTS * len(PROBE_ARMS)
    assert await table_counts(canonicalized) == before


async def test_the_file_is_byte_identical_when_written_twice_from_the_same_rows(
    canonicalized: AsyncSession, tmp_path: Path
) -> None:
    first_fake = FakeProvider(FakeAnswer(content=TWO_ITEMS))
    second_fake = FakeProvider(FakeAnswer(content=TWO_ITEMS))
    _first, first = await probe(canonicalized, first_fake, tmp_path / "a").run()
    _second, second = await probe(canonicalized, second_fake, tmp_path / "b").run()

    assert first == second
    one = write_probe(first, tmp_path / "out" / "one.jsonl")
    two = write_probe(second, tmp_path / "out" / "two.jsonl")
    assert one.read_bytes() == two.read_bytes()

    text = first.decode("utf-8")
    assert text.endswith("\n")
    for line in text.splitlines():
        assert line == json.dumps(
            json.loads(line), sort_keys=True, separators=(",", ":"), ensure_ascii=False
        )
    # Cyrillic goes out as itself, the rule `posts.jsonl` and `news.jsonl` follow.
    assert "Компания" in text


async def test_the_dollar_ceiling_stops_the_run_with_whole_posts_only(
    canonicalized: AsyncSession, tmp_path: Path
) -> None:
    fake = FakeProvider(FakeAnswer(content=TWO_ITEMS))
    report, payload = await probe(
        canonicalized, fake, tmp_path / "probe", max_usd=Decimal("0.000001")
    ).run()

    assert report.budget_exceeded
    assert not report.ok
    assert 0 < report.posts < FIXTURE_POSTS
    assert payload.count(b"\n") == report.posts * len(PROBE_ARMS)


async def test_a_run_stopped_at_the_ceiling_charges_every_call_of_its_chunk(
    canonicalized: AsyncSession, tmp_path: Path
) -> None:
    """The first call of the chunk crosses the ceiling. The eleven after it are in the
    file too, so they are in `cost $` and in the billed check (ADR-153)."""
    fake = FakeProvider(FakeAnswer(content=TWO_ITEMS))
    with capture_logs() as logs:
        report, payload = await probe(
            canonicalized, fake, tmp_path / "probe", max_usd=Decimal("0.000001")
        ).run()
    lines = [json.loads(line) for line in payload.decode("utf-8").splitlines()]

    # One chunk of four posts, the concurrency of `probe`, and the run stops after it.
    assert report.budget_exceeded
    assert report.posts == 4
    assert len(lines) == fake.calls == 4 * len(PROBE_ARMS)

    by_arm = sum((counts.cost_usd for counts in report.arms.values()), Decimal(0))
    assert report.cost_usd == by_arm
    assert report.cost_usd == sum((Decimal(str(line["cost_usd"])) for line in lines), Decimal(0))
    # A fake bill equals the table cost, so the two sums of the check are that sum too.
    assert report.billed.billed_usd == by_arm
    assert sum((pair.table_usd for pair in report.billed.pairs), Decimal(0)) == by_arm
    assert report.billed.unbilled == 0
    # Once for the chunk, with the sum after the whole chunk.
    stops = [line for line in logs if line["event"] == "probe_budget_exceeded"]
    assert [line["spent"] for line in stops] == [str(by_arm)]


async def test_the_report_prints_the_billed_lines_after_its_cost_line(
    canonicalized: AsyncSession, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """One arm is billed twice its table cost, and one carries no bill (ADR-146)."""

    class Billing(FakeProvider):
        async def complete(self, request: LLMRequest) -> LLMResult:
            result = await super().complete(request)
            if request.stage == "probe_deepseek41":
                return replace(result, billed_usd=result.cost_usd * 2)
            if request.stage == "probe_qwen38":
                return replace(result, billed_usd=None)
            return result

    fake = Billing(FakeAnswer(content=TWO_ITEMS))
    report, _payload = await probe(canonicalized, fake, tmp_path / "probe").run(limit=1)
    _print_probe(report, tmp_path / "out.jsonl")

    lines = capsys.readouterr().out.splitlines()
    assert lines[-4:] == [
        # By the table: 0.000244, 0.000224 and 0.000056 for the three arms.
        "cost $0.0005",
        # The bills: none, 0.000448 and 0.000056.
        "billed $0.0005",
        "price row differs: deepseek/deepseek-v4.1-flash at DeepInfra, "
        "table $0.0002, billed $0.0004 (+100.0%)",
        "1 paid call(s) carried no billed cost",
    ]
    assert report.ok


# -------------------------------------------------------------------------------- file


async def test_the_default_file_is_named_after_the_post_window(
    canonicalized: AsyncSession,
) -> None:
    window = await snapshot_window(canonicalized)
    target = probe_path(window, date(2026, 10, 4))

    assert window == "2026-09-21_2026-09-24"
    assert target.name == "2026-09-21_2026-09-24_2026-10-04.jsonl"
    assert target.parent.name == "probes"
