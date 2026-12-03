"""#96: one cache contract, asserted for every backend's cached ``_get``.

The nightly mutation run's largest survivor class sits in 14 near-copies of
the same function: build a cache key, return a hit, else fetch through
``_http.request_with_retry``, parse, store. No test observed the key or the
store, so dropping ``params`` from the key, caching an error, or skipping the
store all survived. This file states the contract once and runs it through
every copy:

1. the same request twice reaches upstream once and returns the same value;
2. a request differing only in params, or only in path (or URL), is a
   different key and reaches upstream again;
3. a failed request is not cached: the next identical call goes upstream;
4. what ``_get`` hands the retry helper lands: upstream is asked for JSON
   with a finite timeout, and an outage names the backend.

For 1-3 upstream is ``_http.request_with_retry`` replaced by a recorder; every
backend calls it through the ``_http`` module, so this is the one seam all 14
share. The recorder takes the rest of the arguments as ``**kw`` and drops
them, so 4 runs the real helper over a mock transport instead. Real HTTP for
each backend is covered by its own live tests.
"""

from __future__ import annotations

import importlib
import inspect
import json
from typing import Any

import httpx
import pytest

from plant_genomics_mcp import _http
from plant_genomics_mcp.errors import PlantGenomicsError, UpstreamUnavailableError

BACKENDS_PATH_PARAMS = [
    "atted",
    "bar",
    "ensembl_plants",
    "ensembl_variation",
    "europe_pmc",
    "gramene",
    "orthodb",
    "planteome",
    "quickgo",
    "string_db",
]
BACKENDS_URL = ["aragwas", "interpro", "onekg"]
BACKENDS_PATH = ["kegg"]
ALL = BACKENDS_PATH_PARAMS + BACKENDS_URL + BACKENDS_PATH


def _body(name: str, n: int) -> dict[str, Any]:
    """A JSON body the backend's ``_get`` reads as an answer, distinct per ``n``.

    Europe PMC's, InterPro's and AraGWAS's ``_get`` hold the #141 shape
    themselves: an answer states its count and a list of object rows.
    """
    if name == "europe_pmc":
        return {"n": n, "hitCount": n, "resultList": {"result": [{"n": n}]}}
    if name in ("interpro", "aragwas"):
        return {"n": n, "count": n, "results": []}
    return {"n": n, "data": [n]}


async def _get(mod: Any, c: httpx.AsyncClient, *args: Any) -> Any:
    """``mod._get(c, *args)``, stating the object shape where ``_get`` asks for one.

    KEGG's ``_get`` reads text and defaults its own shape; an object shape
    there would refuse every body.
    """
    shape = inspect.signature(mod._get).parameters.get("shape")
    if shape is not None and shape.default is inspect.Parameter.empty:
        return await mod._get(c, *args, shape=_http.expect_object)
    return await mod._get(c, *args)


class Upstream:
    """Stands in for ``_http.request_with_retry``; counts what reaches it."""

    def __init__(self, text: bool, name: str) -> None:
        self.calls: list[tuple[str, dict[str, Any] | None]] = []
        self.fail_next = False
        self.text = text
        self.name = name

    async def __call__(
        self, client: Any, method: str, url: str, *, params: Any = None, **kw: Any
    ) -> httpx.Response:
        self.calls.append((url, dict(params) if params else None))
        if self.fail_next:
            self.fail_next = False
            raise UpstreamUnavailableError(f"fake outage for {url}")
        n = len(self.calls)
        request = httpx.Request(method, url, params=params)
        if self.text:
            return httpx.Response(200, text=f"body {n}", request=request)
        return httpx.Response(200, json=_body(self.name, n), request=request)


def _requests(name: str) -> tuple[tuple[Any, ...], tuple[Any, ...], tuple[Any, ...]]:
    """(base request, params-only change, path-only change) as ``_get`` args."""
    if name in BACKENDS_URL:
        mod = importlib.import_module(f"plant_genomics_mcp.{name}")
        base = str(getattr(mod, "BASE_URL", "https://example.org")).rstrip("/")
        return (f"{base}/x/?q=1",), (f"{base}/x/?q=2",), (f"{base}/y/?q=1",)
    if name in BACKENDS_PATH:
        return ("/x/1",), ("/x/2",), ("/y/1",)
    return ("/x", {"q": "1"}), ("/x", {"q": "2"}), ("/y", {"q": "1"})


@pytest.fixture(params=ALL)
def backend(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch) -> Any:
    mod = importlib.import_module(f"plant_genomics_mcp.{request.param}")
    mod._CACHE.clear()
    upstream = Upstream(text=request.param in BACKENDS_PATH, name=request.param)
    monkeypatch.setattr(_http, "request_with_retry", upstream)
    yield mod, upstream, _requests(request.param)
    mod._CACHE.clear()


@pytest.mark.asyncio
async def test_a_repeat_is_served_from_cache_and_any_change_is_not(backend: Any) -> None:
    mod, upstream, (base, other_params, other_path) = backend
    async with httpx.AsyncClient() as c:
        first = await _get(mod, c, *base)
        again = await _get(mod, c, *base)
        assert len(upstream.calls) == 1, upstream.calls
        assert again == first
        for changed in (other_params, other_path):
            before = len(upstream.calls)
            fresh = await _get(mod, c, *changed)
            assert len(upstream.calls) == before + 1, (changed, upstream.calls)
            assert fresh != first, changed
        # The first answer is still the one cached for the first request.
        assert await _get(mod, c, *base) == first
    assert len(upstream.calls) == 3


@pytest.mark.asyncio
async def test_a_failure_is_not_cached(backend: Any) -> None:
    mod, upstream, (base, _, _) = backend
    upstream.fail_next = True
    async with httpx.AsyncClient() as c:
        with pytest.raises(UpstreamUnavailableError, match="fake outage"):
            await _get(mod, c, *base)
        # Positive control, same request: it goes upstream again and answers.
        answer = await _get(mod, c, *base)
        assert await _get(mod, c, *base) == answer
    assert len(upstream.calls) == 2


@pytest.mark.parametrize("name", BACKENDS_PATH_PARAMS + BACKENDS_URL)
@pytest.mark.asyncio
async def test_a_body_that_is_not_json_is_a_typed_error_and_not_cached(
    name: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Six copies (Ensembl Plants and variation, Gramene, OrthoDB, QuickGO,
    InterPro) called ``resp.json()`` bare and leaked ``JSONDecodeError``."""
    mod = importlib.import_module(f"plant_genomics_mcp.{name}")
    mod._CACHE.clear()
    good = _body(name, 1)
    bodies = [b"<not json>", json.dumps(good).encode()]

    async def upstream(client: Any, method: str, url: str, **kw: Any) -> httpx.Response:
        return httpx.Response(200, content=bodies.pop(0), request=httpx.Request(method, url))

    monkeypatch.setattr(_http, "request_with_retry", upstream)
    base = _requests(name)[0]
    async with httpx.AsyncClient() as c:
        with pytest.raises(PlantGenomicsError, match="returned non-JSON") as err:
            await _get(mod, c, *base)
        assert not isinstance(err.value, ValueError)
        # Positive control: the next answer is JSON, fetched fresh, and served.
        answer = await _get(mod, c, *base)
        answer.pop("_upstream_version", None)  # InterPro stamps its release
        # Europe PMC's _get stores and returns the page as its shape reads it.
        assert answer == (mod._search_shape(good) if name == "europe_pmc" else good)
    assert bodies == []
    mod._CACHE.clear()


# How each backend's outage message begins: the name a reader of the error
# recognises, not the path or URL that follows it.
LABELS = {
    "atted": "ATTED-II",
    "bar": "BAR",
    "ensembl_plants": "Ensembl Plants",
    "ensembl_variation": "Ensembl variation",
    "europe_pmc": "Europe PMC",
    "gramene": "Gramene",
    "orthodb": "OrthoDB",
    "planteome": "Planteome",
    "quickgo": "QuickGO",
    "string_db": "STRING",
    "aragwas": "AraGWAS",
    "interpro": "InterPro",
    "onekg": "1001 Genomes",
    "kegg": "KEGG",
}


def _args(name: str, leaf: str) -> tuple[Any, ...]:
    """``_get`` args for a request whose path is ``leaf``."""
    if name in BACKENDS_URL:
        mod = importlib.import_module(f"plant_genomics_mcp.{name}")
        return (f"{str(mod.BASE_URL).rstrip('/')}/{leaf}/?q=1",)
    if name in BACKENDS_PATH:
        return (f"/{leaf}/1",)
    return (f"/{leaf}", {"q": "1"})


async def _no_sleep(_seconds: float) -> None:
    return None


@pytest.mark.parametrize("name", ALL)
@pytest.mark.asyncio
async def test_upstream_is_asked_for_json_with_a_timeout_and_an_outage_names_the_backend(
    name: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Nulling the Accept header, the timeout or the service name in a
    backend's ``_get`` each survived the nightly mutation run (#96,
    2026-10-12): the recorder above never looked at them."""
    assert set(LABELS) == set(ALL)
    mod = importlib.import_module(f"plant_genomics_mcp.{name}")
    mod._CACHE.clear()
    monkeypatch.setattr(_http.asyncio, "sleep", _no_sleep)
    seen: list[httpx.Request] = []

    def upstream(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if "/down" in request.url.path:
            return httpx.Response(503, text="down")
        if name in BACKENDS_PATH:
            return httpx.Response(200, text="body 1")
        return httpx.Response(200, json=_body(name, 1))

    async with httpx.AsyncClient(transport=httpx.MockTransport(upstream)) as c:
        # Positive control: the same wiring answers when upstream does.
        assert await _get(mod, c, *_args(name, "ok"))
        with pytest.raises(UpstreamUnavailableError) as err:
            await _get(mod, c, *_args(name, "down"))
    asked = seen[0]
    # KEGG's flat-file API answers text; every other backend parses JSON.
    if name not in BACKENDS_PATH:
        assert asked.headers["accept"] == "application/json"
    # httpx reads timeout=None as no limit: a stalled upstream would hold the
    # tool call open for as long as the connection stays up.
    assert asked.extensions["timeout"] == httpx.Timeout(mod.DEFAULT_TIMEOUT).as_dict()
    assert err.value.args[0].startswith(f"{LABELS[name]} "), err.value.args[0]
    assert len(seen) == 1 + mod.MAX_RETRIES
    mod._CACHE.clear()
