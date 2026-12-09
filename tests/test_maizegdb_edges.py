"""Edges of the MaizeGDB translation that surviving mutants showed no test read (#96).

URLs, headers and messages are literals: a test that rebuilds them from the
module's own constants cannot fail when those change.
"""

from __future__ import annotations

import httpx
import pytest
from pytest_httpx import HTTPXMock

from plant_genomics_mcp import _http, maizegdb
from plant_genomics_mcp.errors import InvalidArguments, UpstreamUnavailableError

_V4 = "https://download.maizegdb.org/Pan-genes/B73_gene_xref/B73v4_to_B73v5.tsv"
_V5 = "https://download.maizegdb.org/Pan-genes/B73_gene_xref/B73v5_to_B73v4.tsv"
_TABLE = (
    b"Zm00001d022051\tZm00001eb326750\n"
    b"Zm00001d050612\tZm00001eb181120,Zm00001eb181130\n"
    b"Zm00001d035507\t\n"
)
_UNREADABLE = (
    "[UpstreamUnavailableError] MaizeGDB gene-model translation answered 200 twice without a "
    "readable result ({}); this is not a count of zero"
)


@pytest.fixture(autouse=True)
def _no_retry_wait(monkeypatch: pytest.MonkeyPatch) -> None:
    async def _instant(_s: float) -> None:
        return None

    monkeypatch.setattr(_http.asyncio, "sleep", _instant)


async def _one(client: httpx.AsyncClient) -> dict:
    return await maizegdb.translate_gene_models(client, ["Zm00001d022051"])


async def test_the_table_is_asked_for_as_tsv_with_a_60_second_timeout(
    httpx_mock: HTTPXMock,
) -> None:
    httpx_mock.add_response(url=_V4, content=_TABLE)
    async with httpx.AsyncClient() as client:
        r = await maizegdb.translate_gene_models(
            client, ["Zm00001d022051", "Zm00001d035507", "Zm00001d999999"]
        )
    (req,) = httpx_mock.get_requests()
    assert req.headers["Accept"] == "text/tab-separated-values, text/plain, */*"
    assert req.extensions["timeout"]["read"] == 60.0
    # One of each status: a count read from the wrong status cannot match.
    assert (r["count"], r["mapped"], r["no_counterpart"], r["not_in_table"]) == (3, 1, 1, 1)


async def test_an_outage_is_named_for_the_translation_service(httpx_mock: HTTPXMock) -> None:
    for _ in range(3):
        httpx_mock.add_response(url=_V4, status_code=503)
    httpx_mock.add_response(url=_V4, content=_TABLE)
    async with httpx.AsyncClient() as client:
        with pytest.raises(UpstreamUnavailableError) as err:
            await _one(client)
        assert (await _one(client))["mapped"] == 1
    assert str(err.value) == (
        "[UpstreamUnavailableError] MaizeGDB gene-model translation exhausted 3 retries "
        "(last HTTP 503)"
    )


@pytest.mark.parametrize(
    ("body", "problem"),
    [
        pytest.param(
            b"Zm00001d022051\tZm00001eb326750\n" + b"y" * 100 + b"\n",
            "line 2 is not '<id>\\t<id>,<id>...': '" + "y" * 80 + "'",
            id="long-bad-line-quoted-to-80",
        ),
        pytest.param(
            b"\xff\n",
            "line 1 is not '<id>\\t<id>,<id>...': '�'",
            id="undecodable-bytes-replaced",
        ),
        pytest.param(
            b"Zm00001d022051\tZm00001eb326750\nZm00001d022051\t\n",
            "line 2 repeats source Zm00001d022051",
            id="repeated-source",
        ),
        pytest.param(b"", "the table has no rows", id="empty"),
    ],
)
async def test_an_unreadable_table_is_named_with_its_line(
    httpx_mock: HTTPXMock, body: bytes, problem: str
) -> None:
    httpx_mock.add_response(url=_V4, content=body)
    httpx_mock.add_response(url=_V4, content=body)
    httpx_mock.add_response(url=_V4, content=_TABLE)
    async with httpx.AsyncClient() as client:
        with pytest.raises(UpstreamUnavailableError) as err:
            await _one(client)
        assert (await _one(client))["mapped"] == 1
    assert str(err.value) == _UNREADABLE.format(problem)


@pytest.mark.parametrize(
    ("ids", "direction", "message"),
    [
        ([], "v4_to_v5", "ids must be a non-empty list of maize gene IDs"),
        (
            [5, "bad"],
            "v4_to_v5",
            "v4_to_v5 takes gene-model IDs (Zm00001d + 6 digits, no transcript suffix); "
            "not one: 5, 'bad'",
        ),
        (
            ["Zm00001d022051"],
            "v5_to_v4",
            "v5_to_v4 takes gene-model IDs (Zm00001eb + 6 digits, no transcript suffix); "
            "not one: 'Zm00001d022051'",
        ),
        (
            ["a", "b", "c", "d", "e"],
            "v4_to_v5",
            "v4_to_v5 takes gene-model IDs (Zm00001d + 6 digits, no transcript suffix); "
            "not one: 'a', 'b', 'c', 'd', 'e'",
        ),
        (
            ["a", "b", "c", "d", "e", "f"],
            "v4_to_v5",
            "v4_to_v5 takes gene-model IDs (Zm00001d + 6 digits, no transcript suffix); "
            "not one: 'a', 'b', 'c', 'd', 'e' and 1 more",
        ),
    ],
)
async def test_bad_ids_are_refused_with_the_whole_reason(
    httpx_mock: HTTPXMock, ids: list, direction: str, message: str
) -> None:
    async with httpx.AsyncClient() as client:
        with pytest.raises(InvalidArguments) as err:
            await maizegdb.translate_gene_models(client, ids, direction=direction)
        assert httpx_mock.get_requests() == []
        httpx_mock.add_response(url=_V4, content=_TABLE)
        good = await maizegdb.translate_gene_models(client, ["Zm00001d022051"])
        assert good["mapped"] == 1
    assert str(err.value) == f"[InvalidArguments] {message}"


async def test_exactly_the_id_cap_is_accepted(httpx_mock: HTTPXMock) -> None:
    httpx_mock.add_response(url=_V5, content=b"Zm00001eb326750\tZm00001d022051\n")
    async with httpx.AsyncClient() as client:
        r = await maizegdb.translate_gene_models(
            client, ["Zm00001eb326750"] * 1000, direction="v5_to_v4"
        )
        with pytest.raises(InvalidArguments, match="at most 1000 ids per call, got 1001"):
            await maizegdb.translate_gene_models(
                client, ["Zm00001eb326750"] * 1001, direction="v5_to_v4"
            )
    assert r["results"] == [
        {"query": "Zm00001eb326750", "status": "mapped", "targets": ["Zm00001d022051"]}
    ]
