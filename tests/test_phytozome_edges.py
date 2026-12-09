"""Edges of the Phytozome BioMart client that surviving mutants showed no test read (#96).

URLs and messages are literals: a test that rebuilds them from the module's
own constants cannot fail when those change.
"""

from __future__ import annotations

from urllib.parse import parse_qs

import httpx
import pytest
from pytest_httpx import HTTPXMock

from plant_genomics_mcp import _http, phytozome, progress
from plant_genomics_mcp.errors import NotFoundError, PlantGenomicsError, UpstreamUnavailableError

_URL = "https://phytozome-next.jgi.doe.gov/biomart/martservice"
_HEAD = "Organism Name\tGene Name\tChromosome Name\tGene Start (bp)\tGene End (bp)\tStrand\tDescription\n"
_ROW = "Athaliana_TAIR10\tAT1G01010\tChr1\t3631\t5899\t1\tNAC001\n"
_ANSWER = {
    "organism_name": "Athaliana_TAIR10",
    "gene_name": "AT1G01010",
    "chromosome": "Chr1",
    "gene_start": "3631",
    "gene_end": "5899",
    "strand": "1",
    "description": "NAC001",
}


@pytest.fixture(autouse=True)
def _no_retry_wait(monkeypatch: pytest.MonkeyPatch) -> None:
    async def _instant(_s: float) -> None:
        return None

    monkeypatch.setattr(_http.asyncio, "sleep", _instant)


def _other(gene: str) -> str:
    return f"Athaliana_TAIR10\t{gene}\tChr1\t1\t2\t1\tx\n"


async def test_the_query_is_one_form_field_posted_with_progress_before_and_after(
    httpx_mock: HTTPXMock,
) -> None:
    httpx_mock.add_response(url=_URL, method="POST", text=_HEAD + _ROW)
    sent: list[str] = []

    async def _send(_p: float, _t: float | None, message: str | None) -> None:
        sent.append(str(message))

    token = progress.set_reporter(progress.Reporter(_send))
    try:
        async with httpx.AsyncClient() as client:
            assert await phytozome.lookup_locus(client, "AT1G01010") == _ANSWER
            # The second call is served from the cache: no request, no progress.
            assert await phytozome.lookup_locus(client, "AT1G01010") == _ANSWER
    finally:
        progress.reset_reporter(token)
    assert sent == ["Phytozome BioMart: submitting query", "Phytozome BioMart: query complete"]
    (req,) = httpx_mock.get_requests()
    assert req.method == "POST"
    form = parse_qs(req.content.decode())
    assert list(form) == ["query"]
    assert '<Filter name="gene_name_filter" value="AT1G01010"/>' in form["query"][0]
    assert req.extensions["timeout"]["read"] == 30.0


async def test_an_outage_and_a_missing_endpoint_are_named_in_full(httpx_mock: HTTPXMock) -> None:
    for status in (503, 503, 503, 404, 404, 404):
        httpx_mock.add_response(url=_URL, method="POST", status_code=status, text="gone")
    httpx_mock.add_response(url=_URL, method="POST", text=_HEAD + _ROW)
    async with httpx.AsyncClient() as client:
        with pytest.raises(UpstreamUnavailableError) as busy:
            await phytozome.lookup_locus(client, "AT1G01010")
        with pytest.raises(UpstreamUnavailableError) as missing:
            await phytozome.lookup_locus(client, "AT1G01010")
        assert await phytozome.lookup_locus(client, "AT1G01010") == _ANSWER
    assert str(busy.value).startswith(
        "[UpstreamUnavailableError] Phytozome BioMart exhausted 3 retries"
    ), str(busy.value)
    assert str(missing.value).startswith(
        "[UpstreamUnavailableError] Phytozome BioMart's own URL "
        "https://phytozome-next.jgi.doe.gov/biomart/martservice answered HTTP 404 (the last of "
        "3 tries): the endpoint is missing (moved, retired, or down for maintenance; see "
        "https://phytozome-next.jgi.doe.gov/), not a timeout or a server error, and not the "
        "locus. Last answer: "
    ), str(missing.value)


async def test_a_query_error_is_relayed_to_300_characters(httpx_mock: HTTPXMock) -> None:
    body = "Query ERROR: " + "e" * 400
    httpx_mock.add_response(url=_URL, method="POST", text=body)
    httpx_mock.add_response(url=_URL, method="POST", text=_HEAD + _ROW)
    async with httpx.AsyncClient() as client:
        with pytest.raises(PlantGenomicsError) as err:
            await phytozome.lookup_locus(client, "AT1G01010")
        assert await phytozome.lookup_locus(client, "AT1G01010") == _ANSWER
    assert type(err.value) is PlantGenomicsError
    assert str(err.value) == "Phytozome: " + body[:300]


async def test_a_body_without_the_header_line_is_an_outage_quoted_to_120(
    httpx_mock: HTTPXMock,
) -> None:
    body = "x" * 200
    httpx_mock.add_response(url=_URL, method="POST", text=body)
    httpx_mock.add_response(url=_URL, method="POST", text=_HEAD + _ROW)
    async with httpx.AsyncClient() as client:
        with pytest.raises(UpstreamUnavailableError) as err:
            await phytozome.lookup_locus(client, "AT1G01010")
        assert await phytozome.lookup_locus(client, "AT1G01010") == _ANSWER
    assert str(err.value) == (
        "[UpstreamUnavailableError] Phytozome BioMart answered without its header line ("
        f"'{'x' * 120}'); this is not a missing locus"
    )


async def test_a_crlf_answer_is_read_like_an_lf_one(httpx_mock: HTTPXMock) -> None:
    """``splitlines`` drops the ``\\r`` of a CRLF line; the header check leans on
    that, not on a strip of its own (which was dead, #330's equivalent mutants)."""
    crlf = (_HEAD + _ROW).replace("\n", "\r\n")
    httpx_mock.add_response(url=_URL, method="POST", text=crlf)
    async with httpx.AsyncClient() as client:
        assert await phytozome.lookup_locus(client, "AT1G01010") == _ANSWER
        # The negative beside it: a CRLF body without the header is still refused.
        httpx_mock.add_response(url=_URL, method="POST", text="x\r\n" + _ROW)
        with pytest.raises(UpstreamUnavailableError, match="without its header line"):
            await phytozome.lookup_locus(client, "AT1G01020")


@pytest.mark.parametrize(
    "body",
    [_HEAD + "a\tb\n", _HEAD + _ROW + "a\tb\n"],
    ids=["only-row", "after-the-matching-row"],
)
async def test_a_row_with_the_wrong_column_count_is_named_and_not_stored(
    httpx_mock: HTTPXMock, body: str
) -> None:
    """Checked before the body is stored: it was cached first, so the same
    failure was served for the whole TTL without asking BioMart again (#330)."""
    httpx_mock.add_response(url=_URL, method="POST", text=body)
    httpx_mock.add_response(url=_URL, method="POST", text=_HEAD + _ROW)
    async with httpx.AsyncClient() as client:
        with pytest.raises(PlantGenomicsError) as err:
            await phytozome.lookup_locus(client, "AT1G01010")
        assert await phytozome.lookup_locus(client, "AT1G01010") == _ANSWER
    assert str(err.value) == "Phytozome: unexpected column count 2 (expected 7): 'a\\tb'"
    assert len(httpx_mock.get_requests()) == 2


@pytest.mark.parametrize(
    ("n_others", "tail"),
    [
        (5, "['AT1G00001', 'AT1G00002', 'AT1G00003', 'AT1G00004', 'AT1G00005']"),
        (6, "['AT1G00001', 'AT1G00002', 'AT1G00003', 'AT1G00004', 'AT1G00005'] and 1 more"),
    ],
)
async def test_other_genes_are_listed_five_then_counted(
    httpx_mock: HTTPXMock, n_others: int, tail: str
) -> None:
    rows = "".join(_other(f"AT1G0000{i}") for i in range(1, n_others + 1))
    httpx_mock.add_response(url=_URL, method="POST", text=_HEAD + rows)
    httpx_mock.add_response(url=_URL, method="POST", text=_HEAD + rows + _ROW)
    async with httpx.AsyncClient() as client:
        with pytest.raises(NotFoundError) as err:
            await phytozome.lookup_locus(client, "AT1G01010")
        phytozome._CACHE.clear()
        assert await phytozome.lookup_locus(client, "AT1G01010") == _ANSWER
    assert str(err.value) == (
        "[NotFoundError] Phytozome: locus AT1G01010 not found for organism_id 167; the rows "
        f"that came back name other genes: {tail}"
    )


async def test_an_invalid_locus_is_refused_in_phytozomes_name(httpx_mock: HTTPXMock) -> None:
    async with httpx.AsyncClient() as client:
        with pytest.raises(NotFoundError) as err:
            await phytozome.lookup_locus(client, "AT1G01010; DROP")
        assert httpx_mock.get_requests() == []
        httpx_mock.add_response(url=_URL, method="POST", text=_HEAD + _ROW)
        assert await phytozome.lookup_locus(client, "AT1G01010") == _ANSWER
    assert str(err.value) == (
        "[NotFoundError] Phytozome: invalid locus 'AT1G01010; DROP' (must match ^[A-Za-z0-9._-]+\\Z)"
    )
