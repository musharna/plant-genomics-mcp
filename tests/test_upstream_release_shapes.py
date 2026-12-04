"""Answers of the wrong JSON type, refused in the backend's name (#96).

Surviving mutants (mutmut 3.8.1, re-run locally 2026-12-04) showed every
broken-shape fixture was an object with a key missing: a list where an object
belongs, a one-row STRING list that is not an object, or JASPAR ``results``
that is not a list could each reach ``.get`` or ``[0]`` and leak a raw
``AttributeError`` / ``IndexError`` with the suite green.
"""

from __future__ import annotations

import pytest
from pytest_httpx import HTTPXMock

from plant_genomics_mcp.errors import PlantGenomicsError
from tests.test_upstream_release import (
    ENSEMBL,
    GOOD,
    JASPAR,
    QUICKGO_ANN,
    STRING,
    _mock,
    _read,
)


@pytest.mark.parametrize(
    ("url", "body", "backend"),
    [
        (ENSEMBL, [{"version": 63}], "ensembl_plants"),
        (STRING, ["12.0"], "string"),
        (STRING, [], "string"),
        (QUICKGO_ANN, [{"annotation": {"timestamp": "2026-07-28"}}], "quickgo"),
        (QUICKGO_ANN, {"annotation": "2026-07-28"}, "quickgo"),
        (JASPAR, [{"results": []}], "jaspar"),
        (JASPAR, {"next": None, "results": None}, "jaspar"),
    ],
    ids=[
        "ensembl-list",
        "string-row-not-object",
        "string-empty",
        "quickgo-list",
        "quickgo-block-not-object",
        "jaspar-list",
        "jaspar-results-not-list",
    ],
)
@pytest.mark.asyncio
async def test_an_answer_of_the_wrong_type_is_refused_as_a_changed_shape(
    httpx_mock: HTTPXMock, url: str, body: object, backend: str
) -> None:
    httpx_mock.add_response(url=url, json=body)
    with pytest.raises(PlantGenomicsError, match=r"unusable|unexpected shape"):
        await _read(backend)
    # Positive control: the well-formed answer is read by the same fetcher.
    _mock(httpx_mock, GOOD[backend][0])
    assert (await _read(backend))["release"] == GOOD[backend][1]


@pytest.mark.parametrize("backend", ["ensembl_plants", "quickgo"])
@pytest.mark.asyncio
async def test_a_json_release_endpoint_is_asked_for_json(
    httpx_mock: HTTPXMock, backend: str
) -> None:
    _mock(httpx_mock, GOOD[backend][0])
    assert (await _read(backend))["release"] == GOOD[backend][1]
    requests = httpx_mock.get_requests()
    assert requests
    assert all(r.headers["Accept"] == "application/json" for r in requests)
