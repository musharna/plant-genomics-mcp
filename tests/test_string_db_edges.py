"""Edges of the STRING partner lookup that surviving mutants showed no test read (#96).

URLs and messages are literals: a test that rebuilds them from the module's
own constants cannot fail when those change.
"""

from __future__ import annotations

import re

import httpx
import pytest
from pytest_httpx import HTTPXMock

from plant_genomics_mcp import string_db
from plant_genomics_mcp.errors import NotFoundError, PlantGenomicsError

_PARTNERS = "https://string-db.org/api/json/interaction_partners"
_ROW = {
    "stringId_A": "3702.AT1G01010.1",
    "stringId_B": "3702.AT3G15500.1",
    "preferredName_B": "NAC3",
    "score": 0.812,
    "escore": 0.1,
    "dscore": 0.4,
    "tscore": 0.7,
    "pscore": 0.2,
}


def _url(identifier: str, species: int = 3702, limit: int = 20) -> str:
    return (
        f"{_PARTNERS}?identifiers={identifier}&species={species}&limit={limit}"
        "&caller_identity=plant-genomics-mcp"
    )


async def test_every_evidence_score_of_a_partner_is_relayed(httpx_mock: HTTPXMock) -> None:
    httpx_mock.add_response(url=_url("Q0WV96"), json=[_ROW])
    async with httpx.AsyncClient() as client:
        result = await string_db.lookup_partners(client, "Q0WV96")
    assert result["partners"] == [
        {
            "string_id": "3702.AT3G15500.1",
            "preferred_name": "NAC3",
            "score": 0.812,
            "escore": 0.1,
            "dscore": 0.4,
            "tscore": 0.7,
            "pscore": 0.2,
        }
    ]


@pytest.mark.parametrize(("asked", "sent"), [(0, 1), (1, 1), (501, 500)])
async def test_the_limit_is_clamped_to_one_through_500(
    httpx_mock: HTTPXMock, asked: int, sent: int
) -> None:
    httpx_mock.add_response(url=_url("Q0WV96", limit=sent), json=[_ROW])
    async with httpx.AsyncClient() as client:
        result = await string_db.lookup_partners(client, "Q0WV96", limit=asked)
    assert result["accession"] == "AT1G01010.1"


async def test_a_non_string_partner_id_is_named_with_its_type_and_the_query(
    httpx_mock: HTTPXMock,
) -> None:
    httpx_mock.add_response(url=_url("Q0WV96"), json=[{**_ROW, "stringId_B": 5}])
    httpx_mock.add_response(url=_url("Q0WV97"), json=[{**_ROW, "stringId_A": "3702.Q0WV97"}])
    async with httpx.AsyncClient() as client:
        with pytest.raises(PlantGenomicsError) as err:
            await string_db.lookup_partners(client, "Q0WV96")
        good = await string_db.lookup_partners(client, "Q0WV97")
    assert good["accession"] == "Q0WV97"
    assert str(err.value) == (
        "STRING interaction row for 'AT1G01010.1': stringId_B must be a string, got int 5"
    )


async def test_no_partners_names_the_query_and_what_was_sent(httpx_mock: HTTPXMock) -> None:
    httpx_mock.add_response(url=_url("AT1G01010"), json=[])
    httpx_mock.add_response(url=_url("Q0WV96"), json=[_ROW])
    async with httpx.AsyncClient() as client:
        with pytest.raises(NotFoundError) as err:
            await string_db.lookup_partners(client, "AT1G01010.1")
        assert (await string_db.lookup_partners(client, "Q0WV96"))["partners"]
    assert str(err.value) == (
        "[NotFoundError] STRING: no interaction partners for AT1G01010.1 (queried as AT1G01010)"
    )


async def test_a_wheat_locus_is_resolved_in_wheat_and_an_accession_is_not_resolved(
    httpx_mock: HTTPXMock,
) -> None:
    httpx_mock.add_response(
        url=re.compile(r"^https://rest\.uniprot\.org/uniprotkb/search\?.*"),
        json={
            "results": [
                {
                    "primaryAccession": "A0A3B6EQF8",
                    "uniProtkbId": "A0A3B6EQF8_WHEAT",
                    "entryType": "UniProtKB unreviewed (TrEMBL)",
                    "organism": {"scientificName": "Triticum aestivum", "taxonId": 4565},
                }
            ]
        },
    )
    row = {**_ROW, "stringId_A": "4565.A0A3B6EQF8", "stringId_B": "4565.A0A3B6PMC1"}
    httpx_mock.add_response(url=_url("A0A3B6EQF8", species=4565), json=[row], is_reusable=True)
    async with httpx.AsyncClient() as client:
        by_locus = await string_db.lookup_partners(
            client, "TraesCS3A02G449300", organism="triticum_aestivum"
        )
        uniprot_calls = [q for q in httpx_mock.get_requests() if q.url.host == "rest.uniprot.org"]
        by_accession = await string_db.lookup_partners(
            client, "A0A3B6EQF8", organism="triticum_aestivum"
        )
    assert [q.url.params["query"] for q in uniprot_calls] == [
        "(gene:TraesCS3A02G449300 OR xref:ensemblplants-TraesCS3A02G449300) "
        "AND organism_id:4565 AND reviewed:true"
    ]
    # The accession went straight to STRING: no further UniProt request.
    assert [q.url.host for q in httpx_mock.get_requests()].count("rest.uniprot.org") == 1
    assert by_locus["accession"] == by_accession["accession"] == "A0A3B6EQF8"


async def test_an_invalid_identifier_is_refused_in_strings_name(httpx_mock: HTTPXMock) -> None:
    async with httpx.AsyncClient() as client:
        with pytest.raises(NotFoundError) as err:
            await string_db.lookup_partners(client, "Q0WV96&x=1")
        assert httpx_mock.get_requests() == []
        httpx_mock.add_response(url=_url("Q0WV96"), json=[_ROW])
        assert (await string_db.lookup_partners(client, "Q0WV96"))["partners"]
    assert str(err.value) == (
        "[NotFoundError] STRING: invalid locus 'Q0WV96&x=1' (must match ^[A-Za-z0-9._-]+\\Z)"
    )
