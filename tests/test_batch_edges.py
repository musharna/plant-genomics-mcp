"""Edges of the batch tools that surviving mutants showed no test read (#96)."""

from __future__ import annotations

import json

import httpx
import pytest
from pytest_httpx import HTTPXMock

from plant_genomics_mcp import batch
from plant_genomics_mcp.errors import PlantGenomicsError

_LOOKUP = "https://rest.ensembl.org/lookup/id"
_REFUSED = (
    "[NotFoundError] Ensembl Plants: invalid locus 'bad;locus' (must match ^[A-Za-z0-9._-]+\\Z)"
)
_RECORD = {"id": "AT1G01010", "display_name": "NAC001", "species": "arabidopsis_thaliana"}


def test_the_concurrency_setting_is_eight_by_default_and_at_least_one() -> None:
    assert batch._concurrency_from_env(None) == 8
    assert batch._concurrency_from_env("") == 8
    assert batch._concurrency_from_env("many") == 8
    assert batch._concurrency_from_env("1") == 1
    assert batch._concurrency_from_env("2") == 2
    with pytest.raises(ValueError) as err:
        batch._concurrency_from_env("0")
    assert str(err.value) == "PLANT_GENOMICS_MCP_BATCH_CONCURRENCY must be >= 1, got '0'"


async def test_an_empty_batch_is_refused_in_so_many_words(httpx_mock: HTTPXMock) -> None:
    httpx_mock.add_response(url=_LOOKUP, method="POST", json={"AT1G01010": _RECORD})
    async with httpx.AsyncClient() as client:
        with pytest.raises(ValueError) as err:
            await batch.batch_ensembl_plants_lookup_locus(client, [])
        good = await batch.batch_ensembl_plants_lookup_locus(client, ["AT1G01010"])
    assert str(err.value) == "loci must be a non-empty list"
    assert list(good["results"]) == ["AT1G01010"]


async def test_a_batch_of_only_refused_loci_answers_without_a_request(
    httpx_mock: HTTPXMock,
) -> None:
    async with httpx.AsyncClient() as client:
        result = await batch.batch_ensembl_plants_lookup_locus(client, ["bad;locus"])
        assert httpx_mock.get_requests() == []
        httpx_mock.add_response(url=_LOOKUP, method="POST", json={"AT1G01010": _RECORD})
        mixed = await batch.batch_ensembl_plants_lookup_locus(client, ["bad;locus", "AT1G01010"])
    assert result == {
        "tool": "ensembl_plants_lookup_locus",
        "count": 1,
        "results": {},
        "errors": {"bad;locus": _REFUSED},
    }
    # A refused locus listed first does not stop the ones after it.
    assert mixed["count"] == 2
    assert list(mixed["results"]) == ["AT1G01010"]
    assert mixed["errors"] == {"bad;locus": _REFUSED}


async def test_a_non_object_answer_names_its_type(httpx_mock: HTTPXMock) -> None:
    httpx_mock.add_response(url=_LOOKUP, method="POST", json=["AT1G01010"])
    httpx_mock.add_response(url=_LOOKUP, method="POST", json={"AT1G01010": _RECORD})
    async with httpx.AsyncClient() as client:
        with pytest.raises(PlantGenomicsError) as err:
            await batch.batch_ensembl_plants_lookup_locus(client, ["AT1G01010"])
        good = await batch.batch_ensembl_plants_lookup_locus(client, ["AT1G01010"])
    assert str(err.value) == "Ensembl Plants /lookup/id (batch) returned non-dict payload: list"
    assert list(good["results"]) == ["AT1G01010"]


async def test_the_batch_lookup_posts_its_ids_as_json(httpx_mock: HTTPXMock) -> None:
    """The one POST: a JSON body (httpx's json= sets its content-type) asking
    for JSON back."""
    second = {**_RECORD, "id": "AT1G01020", "display_name": "ARV1"}
    httpx_mock.add_response(
        url=_LOOKUP, method="POST", json={"AT1G01010": _RECORD, "AT1G01020": second}
    )
    async with httpx.AsyncClient() as client:
        result = await batch.batch_ensembl_plants_lookup_locus(client, ["AT1G01010", "AT1G01020"])
    [sent] = httpx_mock.get_requests()
    assert sent.method == "POST"
    assert str(sent.url) == _LOOKUP
    assert sent.headers["content-type"] == "application/json"
    assert sent.headers["accept"] == "application/json"
    assert json.loads(sent.content) == {
        "ids": ["AT1G01010", "AT1G01020"],
        "species": "arabidopsis_thaliana",
        "expand": 0,
    }
    assert list(result["results"]) == ["AT1G01010", "AT1G01020"]
