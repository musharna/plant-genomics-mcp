"""Edges of ``upstream_release`` that surviving mutants showed no test read (#96).

Each fetcher names its endpoint in an outage, a non-JSON body and an unusable
value, and states what its release is; none of those strings was pinned.
Messages are literals: a test that rebuilds them from the module's own
constants cannot fail when those change.
"""

from __future__ import annotations

import pytest
from pytest_httpx import HTTPXMock

from plant_genomics_mcp import _http
from plant_genomics_mcp.errors import PlantGenomicsError, UpstreamUnavailableError
from tests.test_upstream_release import (
    ENSEMBL,
    GOOD,
    JASPAR,
    KEGG,
    QUICKGO_ANN,
    QUICKGO_GO,
    STRING,
    _jaspar,
    _jaspar_row,
    _mock,
    _read,
)


@pytest.fixture(autouse=True)
def _no_retry_wait(monkeypatch: pytest.MonkeyPatch) -> None:
    async def _instant(_s: float) -> None:
        return None

    monkeypatch.setattr(_http.asyncio, "sleep", _instant)


REASONS = {
    "ensembl_plants": (
        "The Ensembl Genomes release rest.ensembl.org serves (Ensembl Plants and "
        "Compara plants), current at query time."
    ),
    "string": "The STRING release string-db.org serves, current at query time.",
    "quickgo": (
        "QuickGO's two dates at query time: 'annotation' is the GO annotation (GOA) "
        "load locus_go_annotations reads, 'go' the GO ontology release."
    ),
    "jaspar": (
        "The newest ACTIVE JASPAR release at query time. Several releases are "
        "active at once and a matrix answer names none, so this is the newest one "
        "on offer, not proof of the one that answered."
    ),
    "kegg": (
        "KEGG publishes no release number, only each database's last-update date at "
        "query time: 'pathway' and 'genes' are the two kegg_pathways reads."
    ),
}


@pytest.mark.parametrize("backend", list(REASONS))
async def test_each_release_says_what_it_is_and_is_read_with_a_get(
    httpx_mock: HTTPXMock, backend: str
) -> None:
    _mock(httpx_mock, GOOD[backend][0])
    r = await _read(backend)
    assert r["reason"] == REASONS[backend]
    assert {req.method for req in httpx_mock.get_requests()} == {"GET"}


# backend → (the URL that fails first, the name its errors carry)
_FIRST = {
    "ensembl_plants": (ENSEMBL, "Ensembl /info/eg_version"),
    "string": (STRING, "STRING /api/json/version"),
    "quickgo": (QUICKGO_ANN, "QuickGO /annotation/about"),
    "jaspar": (JASPAR, "JASPAR /releases"),
    "kegg": (KEGG, "KEGG /info/kegg"),
}


@pytest.mark.parametrize("backend", list(_FIRST))
async def test_an_outage_is_named_for_the_endpoint_that_failed(
    httpx_mock: HTTPXMock, backend: str
) -> None:
    url, name = _FIRST[backend]
    for _ in range(3):
        httpx_mock.add_response(url=url, status_code=503)
    _mock(httpx_mock, GOOD[backend][0])
    with pytest.raises(UpstreamUnavailableError) as err:
        await _read(backend)
    # Positive control: the next read is the release.
    assert (await _read(backend))["release"] == GOOD[backend][1]
    assert str(err.value) == (
        f"[UpstreamUnavailableError] {name} exhausted 3 retries (last HTTP 503)"
    )


@pytest.mark.parametrize(
    ("backend", "name"),
    [
        ("ensembl_plants", "Ensembl /info/eg_version"),
        ("string", "STRING version"),
        ("quickgo", "QuickGO /annotation/about"),
        ("jaspar", "JASPAR /releases"),
    ],
)
async def test_a_non_json_answer_is_named_for_its_endpoint(
    httpx_mock: HTTPXMock, backend: str, name: str
) -> None:
    httpx_mock.add_response(
        url=_FIRST[backend][0], text="busy", headers={"content-type": "application/json"}
    )
    _mock(httpx_mock, GOOD[backend][0])
    with pytest.raises(UpstreamUnavailableError) as err:
        await _read(backend)
    assert (await _read(backend))["release"] == GOOD[backend][1]
    assert str(err.value) == f"[UpstreamUnavailableError] {name} returned non-JSON: busy"


@pytest.mark.parametrize(
    ("backend", "responses", "message"),
    [
        ("ensembl_plants", [(ENSEMBL, {"version": ""})], "Ensembl eg_version is unusable: ''"),
        (
            "string",
            [(STRING, [{"string_version": " "}])],
            "STRING string_version is unusable: ' '",
        ),
        (
            "quickgo",
            # Refused before /ontology/go/about is asked.
            [(QUICKGO_ANN, {"annotation": {"timestamp": ""}})],
            "QuickGO /annotation/about annotation.timestamp is unusable: ''",
        ),
        (
            "quickgo",
            [
                (QUICKGO_ANN, {"annotation": {"timestamp": "2026-07-28"}}),
                (QUICKGO_GO, {"go": {"timestamp": None}}),
            ],
            "QuickGO /ontology/go/about go.timestamp is unusable: None",
        ),
        (
            "jaspar",
            [
                (
                    JASPAR,
                    _jaspar([_jaspar_row(11, "Yes"), {"release_number": None, "active": "Yes"}]),
                )
            ],
            "JASPAR release_number is unusable: None",
        ),
        (
            "jaspar",
            [(JASPAR, _jaspar([{"release_number": 11, "active": "Yes", "year": None}]))],
            "JASPAR year is unusable: None",
        ),
        (
            "jaspar",
            [(JASPAR, _jaspar([_jaspar_row(11, "No")]))],
            "JASPAR /releases lists no active release",
        ),
        (
            "kegg",
            [(KEGG, "x" * 300)],
            f"KEGG /info/kegg lists no date for ['pathway', 'genes']: {'x' * 200!r}",
        ),
    ],
    ids=[
        "ensembl-blank",
        "string-blank",
        "quickgo-annotation",
        "quickgo-go",
        "jaspar-number",
        "jaspar-year",
        "jaspar-none-active",
        "kegg-quoted-to-200",
    ],
)
async def test_an_unusable_value_is_named(
    httpx_mock: HTTPXMock,
    backend: str,
    responses: list[tuple[str, object]],
    message: str,
) -> None:
    _mock(httpx_mock, responses)
    _mock(httpx_mock, GOOD[backend][0])
    with pytest.raises(PlantGenomicsError) as err:
        await _read(backend)
    assert (await _read(backend))["release"] == GOOD[backend][1]
    assert type(err.value) is PlantGenomicsError
    assert str(err.value) == message
