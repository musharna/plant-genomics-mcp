"""InterPro edges the mutation run (#96) found unread.

Each refusal is pinned whole, next to the readable page the same client is
then answered: the text is the caller's only account of what InterPro sent.
"""

from __future__ import annotations

from typing import Any

import httpx
import pytest
from pytest_httpx import HTTPXMock

from plant_genomics_mcp import interpro
from plant_genomics_mcp.errors import UpstreamUnavailableError
from tests.test_interpro import _URL, _row


def _page(*rows: dict[str, Any], nxt: str | None = None) -> dict[str, Any]:
    return {"count": len(rows), "next": nxt, "previous": None, "results": list(rows)}


_GOOD = _page(_row("PF01633", "Choline kinase", "pfam", "domain", "IPR002575", 40, 300))


def _unreadable(problem: str) -> str:
    return (
        "[UpstreamUnavailableError] InterPro entry/protein answered 200 twice without a "
        f"readable result ({problem}); this is not a count of zero"
    )


async def _refused_then_good(httpx_mock: HTTPXMock, **bad: Any) -> tuple[str, dict[str, Any]]:
    httpx_mock.add_response(url=_URL, **bad)
    httpx_mock.add_response(url=_URL, **bad)
    httpx_mock.add_response(url=_URL, json=_GOOD)
    async with httpx.AsyncClient() as client:
        with pytest.raises(UpstreamUnavailableError) as err:
            await interpro.lookup_by_uniprot(client, "Q9SZ92")
        good = await interpro.lookup_by_uniprot(client, "Q9SZ92")
    assert [d["accession"] for d in good["domains"]] == ["PF01633"]
    return str(err.value), good


@pytest.mark.asyncio
async def test_a_next_link_off_the_api_is_refused_quoting_80_characters(
    httpx_mock: HTTPXMock,
) -> None:
    off = "https://evil.example/" + "a" * 100
    text, _ = await _refused_then_good(httpx_mock, json=_page(*_GOOD["results"], nxt=off))
    assert text == _unreadable(
        f"next link {off[:80]!r} is not on https://www.ebi.ac.uk/interpro/api/"
    )


@pytest.mark.asyncio
async def test_an_entry_type_that_is_not_a_string_is_refused(httpx_mock: HTTPXMock) -> None:
    bad = _row("PF1", "n", "pfam", "domain", None, 1, 2)
    bad["metadata"]["type"] = 5
    text, _ = await _refused_then_good(httpx_mock, json=_page(bad))
    assert text == _unreadable("metadata.type 5 is not a string")


@pytest.mark.asyncio
async def test_a_body_that_is_not_json_names_interpro(httpx_mock: HTTPXMock) -> None:
    httpx_mock.add_response(url=_URL, content=b"oops", headers={"content-type": "application/json"})
    httpx_mock.add_response(url=_URL, json=_GOOD)
    async with httpx.AsyncClient() as client:
        with pytest.raises(UpstreamUnavailableError) as err:
            await interpro.lookup_by_uniprot(client, "Q9SZ92")
        good = await interpro.lookup_by_uniprot(client, "Q9SZ92")
    assert (
        str(err.value)
        == "[UpstreamUnavailableError] InterPro entry/protein returned non-JSON: oops"
    )
    assert good["domain_count"] == 1


@pytest.mark.asyncio
async def test_a_fragment_missing_an_end_is_not_a_location(httpx_mock: HTTPXMock) -> None:
    row = _row("PF01633", "Choline kinase", "pfam", "domain", "IPR002575", 40, 300)
    row["proteins"][0]["entry_protein_locations"][0]["fragments"] += [
        {"start": 5},
        {"end": 9},
    ]
    httpx_mock.add_response(url=_URL, json=_page(row))
    async with httpx.AsyncClient() as client:
        out = await interpro.lookup_by_uniprot(client, "Q9SZ92")
    assert out["domains"][0]["locations"] == [{"start": 40, "end": 300}]


@pytest.mark.asyncio
async def test_go_terms_are_passed_through(httpx_mock: HTTPXMock) -> None:
    row = _row("PF01633", "Choline kinase", "pfam", "domain", "IPR002575", 40, 300)
    terms = [{"identifier": "GO:0004103", "name": "choline kinase activity"}]
    row["metadata"]["go_terms"] = terms
    httpx_mock.add_response(url=_URL, json=_page(row))
    async with httpx.AsyncClient() as client:
        out = await interpro.lookup_by_uniprot(client, "Q9SZ92")
    assert out["domains"][0]["go_terms"] == terms


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "off",
    ["https://www.ebi.ac.uk/interpro/api/../../x", "https://www.ebi.ac.uk/interpro/api/\x00x"],
)
async def test_a_next_link_that_climbs_off_the_api_is_refused(
    httpx_mock: HTTPXMock, off: str
) -> None:
    # The raw prefix check passed both: httpx collapses ``..``, so the first was
    # asked for at https://www.ebi.ac.uk/x, and refuses to parse the second (#96).
    text, _ = await _refused_then_good(httpx_mock, json=_page(*_GOOD["results"], nxt=off))
    assert text == _unreadable(f"next link {off!r} is not on https://www.ebi.ac.uk/interpro/api/")
