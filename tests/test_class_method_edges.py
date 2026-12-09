"""Class methods the #96 passes never mutated.

The per-module passes filtered mutmut by ``x_*``, which names functions only;
mutmut names a method ``xǁClassǁmethod``. These pin what its run over the
methods of ``quickgo``, ``progress`` and ``cache`` found unread.
"""

from __future__ import annotations

import copy

import pytest

from plant_genomics_mcp import cache, progress, quickgo


def test_the_taxon_name_memo_reports_its_age_and_wait_then_expires_for_good(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    clock = [1000.0]
    monkeypatch.setattr(quickgo, "_clock", lambda: clock[0])
    memo = quickgo._FailureMemo()
    assert memo.active() is None  # never failed: the search with the name is tried

    memo.record("HTTP 500")
    clock[0] += 599
    assert memo.active() == (
        "QuickGO failed the search that asks for taxonName 599 s ago (HTTP 500), so "
        "the search without it was sent instead; the search with it is tried again "
        "1 s from now"
    )
    clock[0] += 1
    assert memo.active() is None  # expired at the TTL
    clock[0] += 1
    assert memo.active() is None  # and stays expired, read again

    memo.record("timeout")
    memo.clear()
    assert memo.active() is None


@pytest.mark.asyncio
async def test_a_reporter_sends_its_total_and_counts_one_per_notify_by_default() -> None:
    sent: list[tuple[float, float | None, str | None]] = []

    async def send(p: float, t: float | None, m: str | None) -> None:
        sent.append((p, t, m))

    reporter = progress.Reporter(send, total=5.0)
    await reporter.notify("a")
    await reporter.notify("b")
    await reporter.notify("c", step=0.5)
    assert sent == [(1.0, 5.0, "a"), (2.0, 5.0, "b"), (2.5, 5.0, "c")]

    untotalled: list[tuple[float, float | None, str | None]] = []

    async def send2(p: float, t: float | None, m: str | None) -> None:
        untotalled.append((p, t, m))

    await progress.Reporter(send2).notify("x")
    assert untotalled == [(1.0, None, "x")]


def test_the_negative_sentinel_names_itself_and_survives_a_deepcopy() -> None:
    assert repr(cache.NEGATIVE) == "<cache.NEGATIVE>"
    assert copy.deepcopy(cache.NEGATIVE) is cache.NEGATIVE
