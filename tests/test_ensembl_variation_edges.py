"""Ensembl variation edges the mutation run (#96) found unread.

Refusals are pinned whole: the text is the caller's only diagnostic.
"""

from __future__ import annotations

import httpx
import pytest
from pytest_httpx import HTTPXMock

from plant_genomics_mcp import ensembl_variation
from plant_genomics_mcp.errors import NotFoundError, PlantGenomicsError
from tests.test_ensembl_variation import _VEP, _VEP_URL


@pytest.mark.asyncio
async def test_a_400_saying_not_found_is_not_found_and_another_400_is_not(
    httpx_mock: HTTPXMock,
) -> None:
    """Ensembl's REST 400 dialect: a body saying "not found" is a miss. Live
    (2026-12-08) an unknown chromosome answers ``No slice found for location
    ZZ9``, which is not that phrase and stays a plain HTTP 400."""
    missing = f"{ensembl_variation.BASE_URL}/vep/arabidopsis_thaliana/region/9:300-300:1/C"
    httpx_mock.add_response(url=missing, status_code=400, json={"error": "region 9 not found"})
    httpx_mock.add_response(url=_VEP_URL, json=_VEP)
    other = f"{ensembl_variation.BASE_URL}/vep/arabidopsis_thaliana/region/ZZ9:100-100:1/C"
    httpx_mock.add_response(
        url=other, status_code=400, json={"error": "No slice found for location ZZ9"}
    )
    async with httpx.AsyncClient() as client:
        with pytest.raises(NotFoundError) as missed:
            await ensembl_variation.vep_annotate(client, "9:300-300:1", "C", "arabidopsis")
        with pytest.raises(PlantGenomicsError) as plain:
            await ensembl_variation.vep_annotate(client, "ZZ9:100-100:1", "C", "arabidopsis")
        good = await ensembl_variation.vep_annotate(client, "1:300-300:1", "C", "arabidopsis")
    assert good["found"] is True
    assert str(missed.value) == (
        "[NotFoundError] Ensembl variation /vep/arabidopsis_thaliana/region/9:300-300:1/C → "
        'HTTP 400 (not found): {"error":"region 9 not found"}'
    )
    assert type(plain.value) is PlantGenomicsError
    assert str(plain.value) == (
        "Ensembl variation /vep/arabidopsis_thaliana/region/ZZ9:100-100:1/C → HTTP 400: "
        '{"error":"No slice found for location ZZ9"}'
    )


@pytest.mark.asyncio
async def test_vep_refusals_name_the_field_and_the_backend(httpx_mock: HTTPXMock) -> None:
    httpx_mock.add_response(url=_VEP_URL, json=_VEP)
    async with httpx.AsyncClient() as client:
        with pytest.raises(ValueError) as empty:
            await ensembl_variation.vep_annotate(client, "", "C", "arabidopsis")
        with pytest.raises(NotFoundError) as region:
            await ensembl_variation.vep_annotate(client, "1/2:100-100:1", "C", "arabidopsis")
        with pytest.raises(NotFoundError) as allele:
            await ensembl_variation.vep_annotate(client, "1:100-100:1", "A/C", "arabidopsis")
        good = await ensembl_variation.vep_annotate(client, "1:300-300:1", "C", "arabidopsis")
    assert str(empty.value) == "vep_annotate requires non-empty region and allele"
    assert str(region.value) == (
        "[NotFoundError] Ensembl VEP: invalid region '1/2:100-100:1' "
        "(contains a path/query metacharacter)"
    )
    assert str(allele.value) == (
        "[NotFoundError] Ensembl VEP: invalid allele 'A/C' (contains a path/query metacharacter)"
    )
    assert good["found"] is True
