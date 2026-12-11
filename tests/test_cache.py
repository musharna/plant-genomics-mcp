"""Tests for the in-memory TTL + LRU cache.

Two layers:
  1. Unit tests against ``cache.TTLCache`` directly (lazy expiry, LRU
     eviction, disabled flag, stats counters, key canonicalization).
  2. Integration tests proving the backend modules ACTUALLY consult the
     cache. The integration tests register exactly ONE httpx_mock
     response per URL+params combination and call the wrapped helper
     twice. If the second call bypasses the cache it would either
     attempt to consume a second (unregistered) mock — and pytest-httpx
     would fail the test — or the second mock would go unconsumed,
     which would also fail. So a passing integration test is a real
     mechanism-level check, not just a state assertion.
"""

from __future__ import annotations

import time
from typing import Any

import httpx
import pytest
from pytest_httpx import HTTPXMock

from plant_genomics_mcp import cache, ensembl_plants, europe_pmc, quickgo

# ---------- TTLCache unit tests ----------


def test_get_miss_returns_none_and_bumps_misses() -> None:
    c = cache.TTLCache()
    assert c.get("nope") is None
    assert c.stats()["misses"] == 1
    assert c.stats()["hits"] == 0


def test_set_then_get_round_trips_value() -> None:
    c = cache.TTLCache()
    c.set("k", {"v": 1})
    assert c.get("k") == {"v": 1}
    assert c.stats()["hits"] == 1
    assert c.stats()["size"] == 1


def test_lazy_expiry_drops_entry_on_read() -> None:
    c = cache.TTLCache(default_ttl=0.05)
    c.set("k", "v")
    time.sleep(0.06)
    assert c.get("k") is None
    # Expired-then-evicted should not still be counted as a stored entry.
    assert c.stats()["size"] == 0
    assert c.stats()["misses"] == 1


def test_per_call_ttl_overrides_default() -> None:
    c = cache.TTLCache(default_ttl=600)
    c.set("short", "v", ttl=0.05)
    c.set("long", "v")
    time.sleep(0.06)
    assert c.get("short") is None
    assert c.get("long") == "v"


def test_lru_eviction_drops_oldest_first() -> None:
    c = cache.TTLCache(max_entries=2)
    c.set("a", 1)
    c.set("b", 2)
    c.set("c", 3)
    assert c.get("a") is None  # evicted
    assert c.get("b") == 2
    assert c.get("c") == 3


def test_get_promotes_to_mru() -> None:
    c = cache.TTLCache(max_entries=2)
    c.set("a", 1)
    c.set("b", 2)
    # Touch 'a' so it becomes most-recently-used.
    assert c.get("a") == 1
    c.set("c", 3)  # should evict 'b', not 'a'
    assert c.get("a") == 1
    assert c.get("b") is None


def test_disabled_flag_makes_cache_a_noop(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PLANT_GENOMICS_MCP_CACHE_DISABLED", "1")
    c = cache.TTLCache()
    c.set("k", "v")
    assert c.get("k") is None
    # Nothing was stored because set() short-circuited under disabled.
    assert c.stats()["size"] == 0


def test_clear_resets_store_and_counters() -> None:
    c = cache.TTLCache()
    c.set("k", "v")
    c.get("k")
    c.clear()
    assert c.stats() == {"hits": 0, "misses": 0, "size": 0}


def test_make_key_is_order_invariant_for_params() -> None:
    k1 = cache.make_key("GET", "https://x", "/p", params={"a": 1, "b": 2})
    k2 = cache.make_key("GET", "https://x", "/p", params={"b": 2, "a": 1})
    assert k1 == k2


def test_make_key_distinguishes_method_and_body() -> None:
    k_get = cache.make_key("GET", "https://x", "/p")
    k_post = cache.make_key("POST", "https://x", "/p")
    k_body = cache.make_key("POST", "https://x", "/p", body={"q": 1})
    assert k_get != k_post != k_body
    # JSON-stable body serialization → dict order doesn't matter.
    k_b1 = cache.make_key("POST", "https://x", "/p", body={"a": 1, "b": 2})
    k_b2 = cache.make_key("POST", "https://x", "/p", body={"b": 2, "a": 1})
    assert k_b1 == k_b2


def test_make_key_keys_on_every_param_name_and_body_value() -> None:
    """Two calls that differ only in a param NAME, or only in a body VALUE,
    are different requests and must not share an entry (#96: mutants that
    dropped the names or the body survived, since the test above only
    compares a body against no body). Positive control: the same call twice
    is one key."""
    key = cache.make_key
    assert key("GET", "https://x", "/p", params={"a": 1}) != key(
        "GET", "https://x", "/p", params={"b": 1}
    )
    assert key("POST", "https://x", "/p", body={"q": 1}) != key(
        "POST", "https://x", "/p", body={"q": 2}
    )
    assert key("POST", "https://x", "/p", body={"q": 1}) == key(
        "POST", "https://x", "/p", body={"q": 1}
    )
    assert key("GET", "https://x", "/p") == "GET|https://x|/p"


def test_make_key_shares_an_entry_only_between_requests_httpx_sends_alike() -> None:
    """``str(v)`` keyed ``True`` and ``"True"`` alike, but httpx sends ``true``
    for one and ``True`` for the other, so one call could be answered from the
    other's entry. Two param values share a key exactly when httpx puts the
    same query string on the wire."""
    values: list[Any] = [True, "True", "true", False, "False", None, "", "None", 5, "5", 1.5]
    for a in values:
        for b in values:
            wire_a = httpx.Request("GET", "https://x/p", params={"q": a}).url
            wire_b = httpx.Request("GET", "https://x/p", params={"q": b}).url
            key_a = cache.make_key("GET", "https://x", "/p", {"q": a})
            key_b = cache.make_key("GET", "https://x", "/p", {"q": b})
            assert (key_a == key_b) == (wire_a == wire_b), (a, b)
    # Positive control: the str and int params every caller passes keep the
    # keys they had, so no entry's spelling changed.
    assert (
        cache.make_key("GET", "https://x", "/p", {"b": "x", "a": 1})
        == 'GET|https://x|/p|[["a", "1"], ["b", "x"]]'
    )


@pytest.mark.parametrize(
    ("raw", "expected"), [(None, 7), ("", 7), ("42", 42), ("-3", -3), ("ten", 7)]
)
def test_env_int_reads_an_integer_and_falls_back_on_anything_else(
    monkeypatch: pytest.MonkeyPatch, raw: str | None, expected: int
) -> None:
    """The TTL and size knobs are read once at import, so only a direct call
    runs `_env_int` under a mutant (#96: 7 survivors). The parametrization
    carries its own positive control: "42" must be read, not defaulted."""
    if raw is None:
        monkeypatch.delenv("PGMCP_TEST_KNOB", raising=False)
    else:
        monkeypatch.setenv("PGMCP_TEST_KNOB", raw)
    assert cache._env_int("PGMCP_TEST_KNOB", 7) == expected


def test_make_key_param_value_with_separators_no_collision() -> None:
    """audit P6: a param value containing the old hand-join separators must not
    alias a different param set. ``{"x": "1&y=2"}`` and ``{"x": "1", "y": "2"}``
    both serialized to ``x=1&y=2`` under the previous '&'/'=' join."""
    k_one = cache.make_key("GET", "https://x", "/p", params={"x": "1&y=2"})
    k_two = cache.make_key("GET", "https://x", "/p", params={"x": "1", "y": "2"})
    assert k_one != k_two


def test_make_key_sorts_by_name_only_and_keeps_repeated_values_in_order() -> None:
    """httpx sends ``a=2&a=1`` and ``a=1&a=2`` as different requests, so they
    need different keys; a sort over the whole (name, value) pair gave them
    one. A sort by value made two names with one value order-dependent (#96)."""
    key = cache.make_key
    assert key("GET", "https://x", "/p", {"a": ["2", "1"]}) == (
        'GET|https://x|/p|[["a", "2"], ["a", "1"]]'
    )
    assert key("GET", "https://x", "/p", {"a": ["1", "2"]}) == (
        'GET|https://x|/p|[["a", "1"], ["a", "2"]]'
    )
    expected = 'GET|https://x|/p|[["a", "1"], ["b", "1"]]'
    assert key("GET", "https://x", "/p", {"b": "1", "a": "1"}) == expected
    assert key("GET", "https://x", "/p", {"a": "1", "b": "1"}) == expected


def test_get_returns_isolated_copy_not_shared_reference() -> None:
    """audit P5: mutating a value returned by get (or the value passed to set)
    must not corrupt the cached entry for the next reader."""
    c = cache.TTLCache()
    original: dict[str, Any] = {"nested": {"k": "v"}, "items": [1, 2]}
    c.set("key", original)

    # Mutating the object we handed to set must not reach into the cache.
    original["nested"]["k"] = "MUTATED"
    original["items"].append(99)
    assert c.get("key") == {"nested": {"k": "v"}, "items": [1, 2]}

    # Mutating a returned value must not affect a subsequent get.
    first = c.get("key")
    first["nested"]["k"] = "ALSO_MUTATED"
    first["items"].append(7)
    assert c.get("key") == {"nested": {"k": "v"}, "items": [1, 2]}


# ---------- backend integration: cache actually short-circuits HTTP ----------


@pytest.mark.asyncio
async def test_ensembl_get_caches_second_call(httpx_mock: HTTPXMock) -> None:
    """Two identical calls; only ONE mock registered. If the second call
    bypasses the cache it would fail (no mock) — and if the cache were
    never consulted the single mock would be consumed once and the
    second call would fail. So a passing test is real mechanism-level
    evidence.
    """
    httpx_mock.add_response(
        url="https://rest.ensembl.org/lookup/id/AT1G01010?species=arabidopsis_thaliana&expand=0",
        json={"id": "AT1G01010", "display_name": "NAC001", "species": "arabidopsis_thaliana"},
    )
    async with httpx.AsyncClient() as client:
        a = await ensembl_plants.lookup_locus(client, "AT1G01010")
        b = await ensembl_plants.lookup_locus(client, "AT1G01010")
    assert a == b
    assert ensembl_plants._CACHE.stats()["hits"] >= 1


@pytest.mark.asyncio
async def test_europe_pmc_get_caches_second_call(httpx_mock: HTTPXMock) -> None:
    httpx_mock.add_response(
        url="https://www.ebi.ac.uk/europepmc/webservices/rest/search?query=AT1G01010&format=json&resultType=core&pageSize=10",
        json={"hitCount": 1, "resultList": {"result": [{"id": "PMC1", "pmcid": "PMC1"}]}},
    )
    async with httpx.AsyncClient() as client:
        a = await europe_pmc.lookup_locus(client, "AT1G01010")
        b = await europe_pmc.lookup_locus(client, "AT1G01010")
    assert a == b
    assert europe_pmc._CACHE.stats()["hits"] >= 1


@pytest.mark.asyncio
async def test_quickgo_get_caches_second_call(httpx_mock: HTTPXMock) -> None:
    httpx_mock.add_response(
        url="https://www.ebi.ac.uk/QuickGO/services/annotation/search?geneProductId=Q0WV96&limit=50&includeFields=goName%2CtaxonName",
        json={"numberOfHits": 0, "results": []},
    )
    async with httpx.AsyncClient() as client:
        a = await quickgo.lookup_by_uniprot(client, "Q0WV96")
        b = await quickgo.lookup_by_uniprot(client, "Q0WV96")
    assert a == b
    assert quickgo._CACHE.stats()["hits"] >= 1


@pytest.mark.asyncio
async def test_disabled_cache_forces_second_http_call(
    httpx_mock: HTTPXMock, monkeypatch: pytest.MonkeyPatch
) -> None:
    """With the disabled flag set, two identical calls must consume two
    separate mocks. Register exactly two responses.
    """
    monkeypatch.setenv("PLANT_GENOMICS_MCP_CACHE_DISABLED", "1")
    url = "https://rest.ensembl.org/lookup/id/AT1G01010?species=arabidopsis_thaliana&expand=0"
    payload = {"id": "AT1G01010", "display_name": "NAC001", "species": "arabidopsis_thaliana"}
    httpx_mock.add_response(url=url, json=payload)
    httpx_mock.add_response(url=url, json=payload)
    async with httpx.AsyncClient() as client:
        await ensembl_plants.lookup_locus(client, "AT1G01010")
        await ensembl_plants.lookup_locus(client, "AT1G01010")
    # Both mocks consumed → pytest-httpx teardown would otherwise fail.


# ---------- NEGATIVE sentinel (audit 2026-07-22, M2) ----------


def test_negative_sentinel_survives_the_cache_round_trip() -> None:
    """Identity must hold through ``set``/``get``, which deep-copy their values.

    Backends distinguish a cached 404 from a cache miss with ``is NEGATIVE``.
    A stateful object would be deep-copied into a *different* instance on read,
    silently turning every cached negative back into a miss — the exact failure
    the sentinel's ``__deepcopy__`` exists to prevent.
    """
    c = cache.TTLCache()
    c.set("k", cache.NEGATIVE)
    assert c.get("k") is cache.NEGATIVE


def test_negative_sentinel_is_distinguishable_from_a_miss() -> None:
    c = cache.TTLCache()
    assert c.get("absent") is None
    c.set("present", cache.NEGATIVE)
    assert c.get("present") is cache.NEGATIVE


def test_negative_sentinel_expires_like_any_other_entry() -> None:
    """A cached 404 must not outlive its TTL — upstream data does get added."""
    c = cache.TTLCache(default_ttl=0.01)
    c.set("k", cache.NEGATIVE)
    time.sleep(0.02)
    assert c.get("k") is None


def test_counters_count_every_hit_and_every_miss() -> None:
    """Two misses are 2, not 1 (#96: ``+= 1`` -> ``= 1`` survived on both
    miss paths and on hits, since every test stopped at one of each)."""
    c = cache.TTLCache(default_ttl=600)
    c.get("absent")
    c.get("absent")
    c.set("gone", 1, ttl=-1)
    c.get("gone")
    c.set("k", 1)
    c.get("k")
    c.get("k")
    assert c.stats() == {"hits": 2, "misses": 3, "size": 1}


def test_an_entry_is_expired_at_its_expiry_instant(monkeypatch: pytest.MonkeyPatch) -> None:
    """``expires_at <= now`` is a miss; a hair before is a hit (survivor:
    ``<`` served an entry at the instant its TTL ran out)."""
    now = [100.0]
    monkeypatch.setattr(cache.time, "monotonic", lambda: now[0])
    c = cache.TTLCache()
    c.set("k", "v", ttl=10)
    now[0] = 109.5
    assert c.get("k") == "v"
    now[0] = 110.0
    assert c.get("k") is None
