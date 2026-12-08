"""1001 Genomes edges the mutation run (#96) found unread.

Refusals are pinned whole: the text is the caller's only diagnostic.
"""

from __future__ import annotations

import httpx
import pytest
from pytest_httpx import HTTPXMock

from plant_genomics_mcp import onekg
from plant_genomics_mcp.errors import NotFoundError, OrganismNotSupported
from tests.test_onekg import _COORDS, _COORDS_URL, _EFF_URL, _ROW


@pytest.mark.asyncio
async def test_refusals_name_the_backend_the_organism_and_the_locus(
    httpx_mock: HTTPXMock,
) -> None:
    httpx_mock.add_response(url=_COORDS_URL, json=_COORDS)
    httpx_mock.add_response(url=_EFF_URL, json={"data": [_ROW]})
    async with httpx.AsyncClient() as client:
        with pytest.raises(OrganismNotSupported) as rice:
            await onekg.lookup_locus(client, "Os01g0100100", "rice")
        with pytest.raises(NotFoundError) as short:
            await onekg.lookup_locus(client, "AT1G0106", "arabidopsis")
        good = await onekg.lookup_locus(client, "AT1G01060", "arabidopsis")
    assert str(rice.value) == (
        "[OrganismNotSupported] backend '1001genomes' has no ID for 'oryza_sativa'; "
        "supported by '1001genomes': ['arabidopsis_thaliana']"
    )
    assert (rice.value.backend, rice.value.organism, rice.value.supported) == (
        "1001genomes",
        "oryza_sativa",
        ["arabidopsis_thaliana"],
    )
    assert str(short.value) == (
        "[NotFoundError] 1001genomes: 'AT1G0106' is not a valid Arabidopsis AGI locus "
        "(e.g. AT1G01060)"
    )
    assert (good["found"], good["variant_count"]) == (True, 1)
