"""Ensembl variation edges the mutation run (#96) found unread.

Refusals are pinned whole: the text is the caller's only diagnostic.
"""

from __future__ import annotations

import httpx
import pytest
from pytest_httpx import HTTPXMock

from plant_genomics_mcp import ensembl_variation
from plant_genomics_mcp.errors import NotFoundError, PlantGenomicsError
from tests.test_ensembl_variation import _CHR1, _CHR1_URL, _VEP, _VEP_URL

_BASE = f"{ensembl_variation.BASE_URL}/vep/arabidopsis_thaliana/region"
_INFO = f"{ensembl_variation.BASE_URL}/info/assembly/arabidopsis_thaliana"

# VEP's answers to input it cannot read, verbatim (live, 2026-12-08), and the
# older "not found" phrase of the same REST service.
_REFUSED_400S = [
    ("9:300-300:1", "C", '{"error":"region 9 not found"}'),
    ("1:100-100:1", "QQ", '{"error":"Allele must be A,T,G,C or SO term [got: QQ]"}'),
    ("1:300-200:1", "C", '{"error":"End coord + 1 is less than start coord"}'),
    ("chr1:100-100:1", "C", '{"error":"request for consequence of [C] matches reference [C]"}'),
]
_NO_SLICE = b'{"error":"No slice found for location ZZ9"}'


@pytest.mark.asyncio
async def test_a_region_or_allele_vep_refuses_is_not_found_and_another_400_is_not(
    httpx_mock: HTTPXMock,
) -> None:
    """A bad allele, an end before the start and an allele that is the
    reference were plain HTTP 400 errors; they are the caller's input, refused
    as the metacharacter checks refuse it. An unknown chromosome is refused by
    the length lookup, with the same live body. A 400 saying anything else
    stays plain (its body here is made up: no such answer has been seen)."""
    httpx_mock.add_response(url=_CHR1_URL, json=_CHR1)
    httpx_mock.add_response(url=f"{_INFO}/chr1", json=_CHR1)  # a synonym, answered live
    httpx_mock.add_response(url=f"{_INFO}/9", json={"length": 1000})  # made up, as its 400
    httpx_mock.add_response(url=f"{_INFO}/ZZ9", status_code=400, content=_NO_SLICE)
    for region, allele, body in _REFUSED_400S:
        httpx_mock.add_response(
            url=f"{_BASE}/{region}/{allele}", status_code=400, content=body.encode()
        )
    httpx_mock.add_response(
        url=f"{_BASE}/1:5-5:1/C", status_code=400, content=b'{"error":"something else"}'
    )
    httpx_mock.add_response(url=_VEP_URL, json=_VEP)
    refused = []
    async with httpx.AsyncClient() as client:
        for region, allele, _ in _REFUSED_400S:
            with pytest.raises(NotFoundError) as caught:
                await ensembl_variation.vep_annotate(client, region, allele, "arabidopsis")
            refused.append(str(caught.value))
        with pytest.raises(NotFoundError) as unknown:
            await ensembl_variation.vep_annotate(client, "ZZ9:100-100:1", "C", "arabidopsis")
        with pytest.raises(PlantGenomicsError) as plain:
            await ensembl_variation.vep_annotate(client, "1:5-5:1", "C", "arabidopsis")
        good = await ensembl_variation.vep_annotate(client, "1:300-300:1", "C", "arabidopsis")
    assert good["found"] is True
    assert refused == [
        f"[NotFoundError] Ensembl variation /vep/arabidopsis_thaliana/region/{region}/{allele} "
        f"→ HTTP 400 (not found): {body}"
        for region, allele, body in _REFUSED_400S
    ]
    assert str(unknown.value) == (
        "[NotFoundError] Ensembl variation /info/assembly/arabidopsis_thaliana/ZZ9 "
        f"→ HTTP 400 (not found): {_NO_SLICE.decode()}"
    )
    assert type(plain.value) is PlantGenomicsError
    assert str(plain.value) == (
        "Ensembl variation /vep/arabidopsis_thaliana/region/1:5-5:1/C → HTTP 400: "
        '{"error":"something else"}'
    )


@pytest.mark.asyncio
async def test_a_region_past_its_chromosome_end_is_refused_before_vep(
    httpx_mock: HTTPXMock,
) -> None:
    """VEP answered 1:30427672 (one past TAIR10 chromosome 1) with reference N
    and a made-up consequence (live, 2026-12-08). Every region form VEP reads
    is checked; the last base and an insertion after it are inside, and a
    region this does not parse is sent as given."""
    httpx_mock.add_response(url=_CHR1_URL, json=_CHR1)
    for region in ("1:30427671-30427671:1", "1:30427672-30427671:1"):
        httpx_mock.add_response(url=f"{_BASE}/{region}/C", json=_VEP)
    httpx_mock.add_response(url=f"{_BASE}/1/C", json=[])
    # Two numbers are start and end, as VEP reads them: this is end 1, not a
    # position on strand 1, and VEP's own refusal reaches the caller (live).
    end_first = b'{"error":"End coord + 1 is less than start coord"}'
    httpx_mock.add_response(url=f"{_BASE}/1:30427672:1/C", status_code=400, content=end_first)
    past = [
        "1:30427672-30427672:1",
        "1:30427672",
        "1:30427660..30427680:1",
        "1:30427660:30427680",
        "1:30427672-30427672:-1",
    ]
    refused = []
    async with httpx.AsyncClient() as client:
        for region in past:
            with pytest.raises(NotFoundError) as caught:
                await ensembl_variation.vep_annotate(client, region, "C")
            refused.append(str(caught.value))
        last = await ensembl_variation.vep_annotate(client, "1:30427671-30427671:1", "C")
        after = await ensembl_variation.vep_annotate(client, "1:30427672-30427671:1", "C")
        unparsed = await ensembl_variation.vep_annotate(client, "1", "C")
        with pytest.raises(NotFoundError) as two_numbers:
            await ensembl_variation.vep_annotate(client, "1:30427672:1", "C")
    ends = [30427672, 30427672, 30427680, 30427680, 30427672]
    assert refused == [
        f"[NotFoundError] Ensembl VEP: region {region!r} ends at {end}, "
        "past the end of '1' (30427671 bp)"
        for region, end in zip(past, ends, strict=True)
    ]
    assert (last["found"], after["found"], unparsed["found"]) == (True, True, False)
    assert str(two_numbers.value) == (
        "[NotFoundError] Ensembl variation /vep/arabidopsis_thaliana/region/1:30427672:1/C "
        f"→ HTTP 400 (not found): {end_first.decode()}"
    )
    assert not [r for r in httpx_mock.get_requests() if "30427680" in str(r.url)]


@pytest.mark.asyncio
async def test_vep_refusals_name_the_field_and_the_backend(httpx_mock: HTTPXMock) -> None:
    httpx_mock.add_response(url=_CHR1_URL, json=_CHR1)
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


@pytest.mark.asyncio
async def test_a_consequence_carrying_polyphen_fields_surfaces_them(httpx_mock: HTTPXMock) -> None:
    """Plant VEP rows carry no PolyPhen fields (#351), but the projection reads
    them by name when present."""
    with_polyphen = {
        "variant_allele": "C",
        "biotype": "protein_coding",
        "impact": "MODERATE",
        "gene_id": "AT1G01010",
        "strand": 1,
        "transcript_id": "AT1G01010.1",
        "consequence_terms": ["missense_variant"],
        "sift_prediction": "tolerated",
        "sift_score": 0.2,
        "polyphen_prediction": "probably_damaging",
        "polyphen_score": 0.987,
        "distance": 12,
    }
    body = [{**_VEP[0], "transcript_consequences": [with_polyphen]}]
    httpx_mock.add_response(url=_CHR1_URL, json=_CHR1)
    httpx_mock.add_response(url=_VEP_URL, json=body)
    async with httpx.AsyncClient() as client:
        result = await ensembl_variation.vep_annotate(client, "1:300-300:1", "C", "arabidopsis")
    assert result["transcript_consequences"] == [
        {
            "gene_id": "AT1G01010",
            "transcript_id": "AT1G01010.1",
            "biotype": "protein_coding",
            "impact": "MODERATE",
            "consequence_terms": ["missense_variant"],
            "variant_allele": "C",
            "sift_prediction": "tolerated",
            "sift_score": 0.2,
            "polyphen_prediction": "probably_damaging",
            "polyphen_score": 0.987,
            "distance": 12,
        }
    ]
