"""Issue #124: from an InterPro / Pfam / PANTHER entry to its members' loci.

No tool took a family or entry accession as input, so the ARF dossier had to
enumerate its family through 742 locus-level calls. ``entry_members`` asks
UniProt for the reviewed proteins cross-referenced to the entry in one
organism and reads each member's locus from the cross-reference the server's
own locus tools accept.

Mocked rows reproduce the live shapes (2026-09-22): Arabidopsis carries its
AGI as an Araport xref (Q84WU6 -> AT1G77850), rice and wheat as the GeneId
property of an EnsemblPlants xref (Q8S983 -> Os04g0664400,
A0A3B5XY33 -> TraesCS1A02G156600), the total arrives in ``x-total-results``
and the next page as a cursor in the ``Link`` header.
"""

from __future__ import annotations

import os
import re
from typing import Any

import httpx
import pytest
from pytest_httpx import HTTPXMock

from plant_genomics_mcp import _http, uniprot
from plant_genomics_mcp.errors import (
    InvalidArguments,
    NotFoundError,
    PlantGenomicsError,
    UpstreamUnavailableError,
)

LIVE = os.environ.get("PLANT_GENOMICS_MCP_LIVE") == "1"
live_only = pytest.mark.skipif(not LIVE, reason="set PLANT_GENOMICS_MCP_LIVE=1 to run")

SEARCH = re.compile(r"^https://rest\.uniprot\.org/uniprotkb/search\?.*")
NEXT = (
    '<https://rest.uniprot.org/uniprotkb/search?query=x&cursor=82giuzutyxte42km&size=2>; rel="next"'
)


def _hit(accession: str, symbol: str, xrefs: list[dict[str, Any]], oln: list[str] | None = None):
    return {
        "primaryAccession": accession,
        "entryType": "UniProtKB reviewed (Swiss-Prot)",
        "proteinDescription": {"recommendedName": {"fullName": {"value": "Auxin response factor"}}},
        "genes": [
            {
                "geneName": {"value": symbol},
                "orderedLocusNames": [{"value": v} for v in (oln or [])],
            }
        ],
        "uniProtKBCrossReferences": xrefs,
    }


ATH = _hit(
    "Q84WU6",
    "ARF17",
    [
        {"database": "Araport", "id": "AT1G77850", "properties": []},
        {"database": "TAIR", "id": "AT1G77850", "properties": []},
    ],
    ["At1g77850"],
)
RICE = _hit(
    "Q8S983",
    "ARF11",
    [
        {
            "database": "EnsemblPlants",
            "id": "Os04t0664400-02",
            "properties": [
                {"key": "ProteinId", "value": "Os04t0664400-02"},
                {"key": "GeneId", "value": "Os04g0664400"},
            ],
        }
    ],
    ["Os04g0664400", "LOC_Os04g56850"],
)
OLN_ONLY = _hit("P00001", "X1", [], ["At5g00001"])


# Pages with a row that is not an object (#96). The reader skipped such rows
# after the store, so a page of them answered ``returned: 0`` of UniProt's own
# total with ``truncated: false``, a complete answer, for the whole TTL.
_BAD_MEMBER_PAGES = {
    "only such a row": ([1], "row 0 is int"),
    "beside a real row": ([OLN_ONLY, "junk"], "row 1 is str"),
}


@pytest.mark.asyncio
@pytest.mark.parametrize("case", sorted(_BAD_MEMBER_PAGES))
async def test_a_member_row_that_is_not_an_object_is_refused_and_not_stored(
    httpx_mock: HTTPXMock, case: str
) -> None:
    """Checked before the store. Positive control, same cache: a readable
    page is then asked for and every member it states is answered."""
    rows, problem = _BAD_MEMBER_PAGES[case]
    total = {"x-total-results": str(len(rows))}
    httpx_mock.add_response(url=SEARCH, json={"results": rows}, headers=total)
    httpx_mock.add_response(
        url=SEARCH, json={"results": [OLN_ONLY]}, headers={"x-total-results": "1"}
    )
    async with httpx.AsyncClient() as client:
        with pytest.raises(PlantGenomicsError) as err:
            await uniprot.entry_members(client, "IPR010525", "arabidopsis_thaliana")
        assert str(err.value) == (
            f"UniProt search (entry members) returned unexpected payload: {problem}, not an object"
        )
        r = await uniprot.entry_members(client, "IPR010525", "arabidopsis_thaliana")
    assert (r["total"], r["returned"], r["truncated"]) == (1, 1, False)
    assert r["members"][0]["accession"] == "P00001"
    assert len(httpx_mock.get_requests()) == 2


_ENTRY_API = "https://www.ebi.ac.uk/interpro/api/entry/{}/{}/"
# InterPro's answer for a Pfam entry that exists (live 2026-09-30, trimmed).
_PF00069 = {
    "metadata": {
        "accession": "PF00069",
        "source_database": "pfam",
        "name": {"name": "Protein kinase domain", "short": "Pkinase"},
    }
}


@pytest.mark.asyncio
async def test_an_entry_that_does_not_exist_is_not_found_not_zero_members(
    httpx_mock: HTTPXMock,
) -> None:
    """UniProt's xref search answers a never-issued entry with no hits, the
    same page as a real family with no members in the organism; InterPro's
    entry API tells them apart (live 2026-09-30: PF99999 204, PF00069 200)."""
    httpx_mock.add_response(url=SEARCH, json={"results": []}, headers={"x-total-results": "0"})
    httpx_mock.add_response(url=_ENTRY_API.format("pfam", "PF99999"), status_code=204)
    async with httpx.AsyncClient() as client:
        with pytest.raises(NotFoundError) as err:
            await uniprot.entry_members(client, "PF99999", "arabidopsis_thaliana")
    assert str(err.value) == "[NotFoundError] InterPro has no pfam entry 'PF99999'"
    assert len(httpx_mock.get_requests()) == 2


@pytest.mark.asyncio
async def test_a_real_entry_with_no_members_in_the_organism_answers_zero(
    httpx_mock: HTTPXMock,
) -> None:
    """Positive control of the test above, and the consult is stored: a
    repeat asks nothing."""
    httpx_mock.add_response(url=SEARCH, json={"results": []}, headers={"x-total-results": "0"})
    httpx_mock.add_response(url=_ENTRY_API.format("pfam", "PF00069"), json=_PF00069)
    async with httpx.AsyncClient() as client:
        for _ in range(2):
            r = await uniprot.entry_members(client, "PF00069", "arabidopsis_thaliana")
            assert (r["total"], r["returned"], r["members"]) == (0, 0, [])
    assert len(httpx_mock.get_requests()) == 2


@pytest.mark.asyncio
async def test_an_entry_answer_naming_another_accession_is_refused(
    httpx_mock: HTTPXMock,
) -> None:
    """An answer that does not name the entry asked about says nothing about it."""
    httpx_mock.add_response(url=SEARCH, json={"results": []}, headers={"x-total-results": "0"})
    httpx_mock.add_response(
        url=_ENTRY_API.format("pfam", "PF00069"), json={"metadata": {"accession": "PF00070"}}
    )
    async with httpx.AsyncClient() as client:
        with pytest.raises(PlantGenomicsError) as err:
            await uniprot.entry_members(client, "PF00069", "arabidopsis_thaliana")
    assert not isinstance(err.value, NotFoundError)
    assert str(err.value) == (
        "InterPro entry answer does not name 'PF00069': {'metadata': {'accession': 'PF00070'}}"
    )


@pytest.mark.asyncio
async def test_the_entry_check_is_a_get_announced_as_interpro_and_quotes_120_characters(
    httpx_mock: HTTPXMock, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Its retry notice names InterPro, it asks with GET, and a refusal quotes
    the first 120 characters of the answer."""
    notices: list[str] = []

    async def _notify(text: str) -> None:
        notices.append(text)

    async def _sleep(_s: float) -> None:
        return None

    monkeypatch.setattr(_http.progress, "notify", _notify)
    monkeypatch.setattr(_http.asyncio, "sleep", _sleep)
    other = {"metadata": {"accession": "PF00070", "name": {"name": "x" * 200}}}
    httpx_mock.add_response(url=SEARCH, json={"results": []}, headers={"x-total-results": "0"})
    entry = _ENTRY_API.format("pfam", "PF00069")
    httpx_mock.add_response(url=entry, status_code=503)
    httpx_mock.add_response(url=entry, json=other)
    async with httpx.AsyncClient() as client:
        with pytest.raises(PlantGenomicsError) as err:
            await uniprot.entry_members(client, "PF00069", "arabidopsis_thaliana")
    assert str(err.value) == f"InterPro entry answer does not name 'PF00069': {str(other)[:120]}"
    assert notices == ["InterPro entry: HTTP 503, retrying in 1.0s (attempt 2/3)"]
    assert [r.method for r in httpx_mock.get_requests(url=entry)] == ["GET", "GET"]
    # Positive control: an answer naming the entry reads as zero members.
    httpx_mock.add_response(url=entry, json=_PF00069)
    async with httpx.AsyncClient() as client:
        r = await uniprot.entry_members(client, "PF00069", "arabidopsis_thaliana")
    assert (r["total"], r["members"]) == (0, [])


@pytest.mark.asyncio
async def test_an_entry_answer_that_is_not_json_names_interpro(httpx_mock: HTTPXMock) -> None:
    """The retry layer passes a 200 that is not HTML, so a plain-text answer
    reaches the JSON read, and its error names the service that sent it."""
    httpx_mock.add_response(url=SEARCH, json={"results": []}, headers={"x-total-results": "0"})
    httpx_mock.add_response(url=_ENTRY_API.format("pfam", "PF00069"), text="Service busy")
    async with httpx.AsyncClient() as client:
        with pytest.raises(UpstreamUnavailableError) as err:
            await uniprot.entry_members(client, "PF00069", "arabidopsis_thaliana")
    assert (
        str(err.value)
        == "[UpstreamUnavailableError] InterPro entry returned non-JSON: Service busy"
    )
    # Positive control: the same exchange with a JSON answer naming it reads.
    httpx_mock.add_response(url=_ENTRY_API.format("pfam", "PF00069"), json=_PF00069)
    async with httpx.AsyncClient() as client:
        r = await uniprot.entry_members(client, "PF00069", "arabidopsis_thaliana")
    assert (r["total"], r["members"]) == (0, [])


@live_only
@pytest.mark.asyncio
async def test_live_a_never_issued_entry_is_not_found_and_a_memberless_one_is_zero() -> None:
    """PF99999 was never issued; IPR000001 (Kringle) exists with no
    Arabidopsis member. Positive control: the protein kinase domain has many."""
    async with httpx.AsyncClient() as client:
        with pytest.raises(NotFoundError, match="InterPro has no pfam entry 'PF99999'"):
            await uniprot.entry_members(client, "PF99999", "arabidopsis_thaliana")
        empty = await uniprot.entry_members(client, "IPR000001", "arabidopsis_thaliana")
        kinases = await uniprot.entry_members(
            client, "PF00069", "arabidopsis_thaliana", page_size=1
        )
    assert (empty["total"], empty["returned"]) == (0, 0)
    assert kinases["total"] > 100, kinases["total"]


@pytest.mark.asyncio
async def test_members_carry_the_locus_the_other_tools_accept(httpx_mock: HTTPXMock) -> None:
    httpx_mock.add_response(
        url=SEARCH,
        json={"results": [ATH, RICE, OLN_ONLY]},
        headers={"x-total-results": "3"},
    )
    async with httpx.AsyncClient() as client:
        r = await uniprot.entry_members(client, "IPR010525", "arabidopsis_thaliana")

    rows = {m["accession"]: m for m in r["members"]}
    assert (rows["Q84WU6"]["locus"], rows["Q84WU6"]["locus_source"]) == ("AT1G77850", "Araport")
    assert (rows["Q8S983"]["locus"], rows["Q8S983"]["locus_source"]) == (
        "Os04g0664400",
        "EnsemblPlants",
    )
    # Last resort, and it says so: UniProt's ordered-locus name, recased as an AGI.
    assert (rows["P00001"]["locus"], rows["P00001"]["locus_source"]) == (
        "AT5G00001",
        "ordered_locus_name",
    )
    assert rows["Q84WU6"]["symbol"] == "ARF17" and rows["Q84WU6"]["reviewed"] is True
    assert (r["total"], r["returned"], r["next_cursor"], r["truncated"]) == (3, 3, None, False)

    query = httpx_mock.get_requests()[0].url.params["query"]
    assert query == "xref:interpro-IPR010525 AND organism_id:3702 AND reviewed:true"


@pytest.mark.asyncio
async def test_ensembl_gene_id_outranks_araport_when_they_disagree(httpx_mock: HTTPXMock) -> None:
    """The locus must be the id ensembl_plants_lookup_locus takes, which is by
    construction the EnsemblPlants GeneId; Araport is the fallback when UniProt
    carries no Ensembl xref (as for Q84WU6 above)."""
    both = _hit(
        "P00002",
        "X2",
        [
            {"database": "Araport", "id": "AT1G00010", "properties": []},
            {
                "database": "EnsemblPlants",
                "id": "AT1G00020.1",
                "properties": [{"key": "GeneId", "value": "AT1G00020"}],
            },
        ],
    )
    httpx_mock.add_response(
        url=SEARCH, json={"results": [both, ATH]}, headers={"x-total-results": "2"}
    )
    async with httpx.AsyncClient() as client:
        r = await uniprot.entry_members(client, "IPR010525", "arabidopsis_thaliana")

    rows = {m["accession"]: (m["locus"], m["locus_source"]) for m in r["members"]}
    assert rows == {"P00002": ("AT1G00020", "EnsemblPlants"), "Q84WU6": ("AT1G77850", "Araport")}


@pytest.mark.asyncio
async def test_a_page_that_cannot_hold_the_set_hands_back_a_cursor(httpx_mock: HTTPXMock) -> None:
    httpx_mock.add_response(
        url=SEARCH, json={"results": [ATH, RICE]}, headers={"x-total-results": "3", "link": NEXT}
    )
    httpx_mock.add_response(
        url=SEARCH, json={"results": [OLN_ONLY]}, headers={"x-total-results": "3"}
    )
    async with httpx.AsyncClient() as client:
        first = await uniprot.entry_members(
            client, "PTHR31384", "arabidopsis_thaliana", reviewed_only=False, page_size=2
        )
        second = await uniprot.entry_members(
            client,
            "PTHR31384",
            "arabidopsis_thaliana",
            reviewed_only=False,
            page_size=2,
            cursor=first["next_cursor"],
        )
    assert (first["returned"], first["truncated"]) == (2, True)
    assert first["next_cursor"] is not None
    assert (second["returned"], second["truncated"], second["next_cursor"]) == (1, False, None)
    first_req, second_req = httpx_mock.get_requests()
    assert first_req.url.params["query"] == "xref:panther-PTHR31384 AND organism_id:3702"
    assert "cursor" not in first_req.url.params
    # UniProt's own cursor is what goes back on the wire, inside ours.
    assert second_req.url.params["cursor"] == "82giuzutyxte42km"
    assert second_req.url.host == "rest.uniprot.org"  # the cursor is a parameter, never a URL


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "other",
    [
        {"entry": "IPR010525"},  # another family
        {"organism": "oryza_sativa"},  # another organism
        {"reviewed_only": True},  # another filter
        {"page_size": 3},  # another page size
    ],
    ids=["entry", "organism", "reviewed_only", "page_size"],
)
async def test_a_cursor_continues_only_the_query_it_came_from(
    httpx_mock: HTTPXMock, other: dict[str, Any]
) -> None:
    """Audit 2026-09-22 M5: entry_members handed back UniProt's raw cursor, and
    UniProt's cursor does not carry the query, so passing it with another
    entry or organism silently paged a DIFFERENT list from an offset into it.
    The six other cursor tools (#123) bind the cursor to tool + query; this
    one now does too."""
    httpx_mock.add_response(
        url=SEARCH, json={"results": [ATH, RICE]}, headers={"x-total-results": "3", "link": NEXT}
    )
    httpx_mock.add_response(
        url=SEARCH, json={"results": [OLN_ONLY]}, headers={"x-total-results": "3"}
    )
    base: dict[str, Any] = {
        "entry": "PTHR31384",
        "organism": "arabidopsis_thaliana",
        "reviewed_only": False,
        "page_size": 2,
    }
    async with httpx.AsyncClient() as client:
        first = await uniprot.entry_members(client, **base)
        with pytest.raises(InvalidArguments, match="entry_members: cursor continues"):
            await uniprot.entry_members(client, **{**base, **other}, cursor=first["next_cursor"])
        # Positive control: the query it came from continues.
        second = await uniprot.entry_members(client, **base, cursor=first["next_cursor"])
    assert second["returned"] == 1
    assert len(httpx_mock.get_requests()) == 2  # the refused call never reached UniProt


@pytest.mark.asyncio
async def test_an_entry_with_no_members_here_is_an_answer_of_zero(httpx_mock: HTTPXMock) -> None:
    """The null arm: no members in this organism is a finding, not an error,
    once InterPro confirms the entry exists (else it is not found)."""
    httpx_mock.add_response(url=SEARCH, json={"results": []}, headers={"x-total-results": "0"})
    httpx_mock.add_response(url=_ENTRY_API.format("pfam", "PF00069"), json=_PF00069)
    async with httpx.AsyncClient() as client:
        r = await uniprot.entry_members(client, "PF00069", "triticum_aestivum")
    assert (r["total"], r["returned"], r["members"], r["next_cursor"]) == (0, 0, [], None)


@pytest.mark.asyncio
async def test_an_answer_without_its_total_is_an_upstream_fault(httpx_mock: HTTPXMock) -> None:
    """The full text: the service it names (None, or recased) survived (#96)."""
    httpx_mock.add_response(url=SEARCH, json={"results": [ATH]})
    httpx_mock.add_response(url=SEARCH, json={"results": [ATH]}, headers={"x-total-results": "1"})
    async with httpx.AsyncClient() as client:
        with pytest.raises(UpstreamUnavailableError) as err:
            await uniprot.entry_members(client, "IPR010525", "arabidopsis_thaliana")
        assert str(err.value) == (
            "[UpstreamUnavailableError] UniProt search answered without an integer "
            "'x-total-results' (got None); this is not a count of zero"
        )
        # Positive control: not stored, so the page with its total answers.
        r = await uniprot.entry_members(client, "IPR010525", "arabidopsis_thaliana")
    assert (r["total"], r["returned"]) == (1, 1)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("body", "problem"),
    [
        ([ATH], "UniProt search (entry members) returned unexpected payload: list"),
        ({"results": {"0": ATH}}, "UniProt search results is not a list: dict"),
    ],
)
async def test_a_page_of_the_wrong_shape_names_the_type_it_got(
    httpx_mock: HTTPXMock, body: object, problem: str
) -> None:
    """The full text: a message of None, or ``type(None)`` named instead of
    the body's or the results' type, survived (#96)."""
    total = {"x-total-results": "1"}
    httpx_mock.add_response(url=SEARCH, json=body, headers=total)
    httpx_mock.add_response(url=SEARCH, json={"results": [ATH]}, headers=total)
    async with httpx.AsyncClient() as client:
        with pytest.raises(PlantGenomicsError) as err:
            await uniprot.entry_members(client, "IPR010525", "arabidopsis_thaliana")
        assert type(err.value) is PlantGenomicsError
        assert str(err.value) == problem
        # Positive control: not stored, so a page of the right shape answers.
        r = await uniprot.entry_members(client, "IPR010525", "arabidopsis_thaliana")
    assert r["members"][0]["accession"] == "Q84WU6"


@pytest.mark.asyncio
async def test_only_entry_accessions_it_can_query_are_accepted(httpx_mock: HTTPXMock) -> None:
    httpx_mock.add_response(
        url=SEARCH, json={"results": [OLN_ONLY]}, headers={"x-total-results": "1"}
    )
    async with httpx.AsyncClient() as client:
        # Positive control: a well-formed accession reaches UniProt.
        await uniprot.entry_members(client, "IPR010525", "arabidopsis_thaliana")
        for bad in ("ipr010525", "IPR01052", "PTHR31384:SF10", "IPR010525 OR x", "GO:0005634"):
            with pytest.raises(InvalidArguments) as err:
                await uniprot.entry_members(client, bad, "arabidopsis_thaliana")
            # The full text: its tail (None, or recased) survived (#96).
            assert str(err.value) == (
                f"[InvalidArguments] entry_members: {bad!r} is not an InterPro (IPR000000), "
                "Pfam (PF00000) or PANTHER family (PTHR00000) accession"
            )
    assert len(httpx_mock.get_requests()) == 1


# ---------- live: the premise the tool was built on ----------


@live_only
@pytest.mark.asyncio
async def test_live_the_arf_domain_returns_the_dossiers_family() -> None:
    """IPR010525 in Arabidopsis is the dossier's 23 members, each locus one
    ensembl_plants_lookup_locus accepts (checked 2026-09-22: sets equal)."""
    from pathlib import Path

    from plant_genomics_mcp import ensembl_plants

    genes = Path(__file__).resolve().parents[1] / "examples" / "arf_family" / "genes.tsv"
    dossier = {
        line.split("\t")[0]
        for line in genes.read_text().splitlines()[1:]
        if line.split("\t")[2] == "arabidopsis_thaliana"
    }
    async with httpx.AsyncClient() as client:
        ath = await uniprot.entry_members(client, "IPR010525", "arabidopsis_thaliana")
        rice = await uniprot.entry_members(client, "IPR010525", "oryza_sativa")
        wheat_rows: list[dict[str, Any]] = []
        cursor = None
        for _ in range(10):
            page = await uniprot.entry_members(
                client,
                "IPR010525",
                "triticum_aestivum",
                reviewed_only=False,
                page_size=50,
                cursor=cursor,
            )
            wheat_rows += page["members"]
            cursor = page["next_cursor"]
            if cursor is None:
                break
        # Rice (live 2026-09-22): 18 of 24 carry an EnsemblPlants GeneId, 6 only an
        # ordered-locus name. Both routes must yield the RAP id Ensembl accepts.
        by_source = {m["locus_source"]: m["locus"] for m in rice["members"]}
        checked = {
            src: (await ensembl_plants.lookup_locus(client, locus, organism="oryza_sativa"))["id"]
            for src, locus in by_source.items()
        }

    assert ath["total"] == len(ath["members"]) == 23 and ath["next_cursor"] is None
    assert {m["locus"] for m in ath["members"]} == dossier
    assert rice["total"] >= 20
    assert set(by_source) == {"EnsemblPlants", "ordered_locus_name"}
    assert all(re.fullmatch(r"Os\d{2}g\d{7}", str(m["locus"])) for m in rice["members"])
    assert checked == by_source
    # Paged to the end, every wheat member arrives exactly once, with its IWGSC locus.
    assert len(wheat_rows) == page["total"] == len({m["accession"] for m in wheat_rows}) > 50
    # 127 of 132 map to an IWGSC gene; 5 are cDNA submissions (e.g. Q6U8C6) with no
    # genome cross-reference and say so with a null locus (live 2026-09-22).
    mapped = [m for m in wheat_rows if m["locus"] is not None]
    assert all(str(m["locus"]).startswith("TraesCS") for m in mapped) and len(mapped) > 100
    assert all(m["locus_source"] is None for m in wheat_rows if m["locus"] is None)


# ---------- the whole answer, from verbatim live hits (#96 mutation triage) ----
# The rows above are all hand-made reviewed hits named by recommendedName, and
# the request's own parameters were never read back: 16 mutants in how a
# member is named or judged reviewed, and 8 renaming a request parameter,
# survived. Both hits below are UniProt's own (live 2026-09-27, the fields
# entry_members asks for): C0LGF4 is reviewed and named by recommendedName;
# Q9ZVD4 is unreviewed and named only by two submissionNames, the first of
# which is its name (44 of 500 unreviewed Arabidopsis entries sampled are
# named this way).

C0LGF4: dict[str, Any] = {
    "entryType": "UniProtKB reviewed (Swiss-Prot)",
    "primaryAccession": "C0LGF4",
    "proteinDescription": {
        "recommendedName": {
            "fullName": {"value": "LRR receptor-like serine/threonine-protein kinase FEI 1"},
            "ecNumbers": [{"value": "2.7.11.1"}],
        },
        "flag": "Precursor",
    },
    "genes": [{"geneName": {"value": "FEI1"}, "orderedLocusNames": [{"value": "At1g31420"}]}],
    "uniProtKBCrossReferences": [
        {
            "database": "Araport",
            "id": "AT1G31420",
            "properties": [{"key": "Description", "value": "-"}],
        },
        {
            "database": "TAIR",
            "id": "AT1G31420",
            "properties": [{"key": "GeneName", "value": "FEI1"}],
        },
    ],
    "extraAttributes": {"uniParcId": "UPI0000196F6B"},
}
Q9ZVD4: dict[str, Any] = {
    "entryType": "UniProtKB unreviewed (TrEMBL)",
    "primaryAccession": "Q9ZVD4",
    "proteinDescription": {
        "submissionNames": [
            {
                "fullName": {
                    "evidences": [
                        {"evidenceCode": "ECO:0000313", "source": "EMBL", "id": "ACN59298.1"}
                    ],
                    "value": "Leucine-rich repeat receptor-like protein kinase",
                }
            },
            {
                "fullName": {
                    "evidences": [
                        {"evidenceCode": "ECO:0000313", "source": "EMBL", "id": "BAE98772.1"}
                    ],
                    "value": "Putative receptor-like protein kinase",
                }
            },
        ]
    },
    "genes": [
        {
            "geneName": {
                "evidences": [
                    {"evidenceCode": "ECO:0000313", "source": "EMBL", "id": "ACN59298.1"}
                ],
                "value": "LRR-RLK",
            },
            "orderedLocusNames": [
                {
                    "evidences": [
                        {"evidenceCode": "ECO:0000313", "source": "EMBL", "id": "BAE98772.1"}
                    ],
                    "value": "At2g27060",
                }
            ],
        }
    ],
    "uniProtKBCrossReferences": [
        {"database": "TAIR", "id": "AT2G27060", "properties": [{"key": "GeneName", "value": "-"}]}
    ],
    "extraAttributes": {"uniParcId": "UPI0000048595"},
}

# Written out by hand from the hits above, not produced by the code under test.
_WHOLE = {
    "entry": "PF00069",
    "entry_database": "pfam",
    "organism": "arabidopsis_thaliana",
    "taxid": 3702,
    "reviewed_only": False,
    "query": "xref:pfam-PF00069 AND organism_id:3702",
    "total": 2,
    "returned": 2,
    "truncated": False,
    "next_cursor": None,
    "members": [
        {
            "accession": "C0LGF4",
            "reviewed": True,
            "symbol": "FEI1",
            "protein_name": "LRR receptor-like serine/threonine-protein kinase FEI 1",
            "locus": "AT1G31420",
            "loci": ["AT1G31420"],
            "locus_source": "Araport",
        },
        {
            "accession": "Q9ZVD4",
            "reviewed": False,
            "symbol": "LRR-RLK",
            "protein_name": "Leucine-rich repeat receptor-like protein kinase",
            "locus": "AT2G27060",
            "loci": ["AT2G27060"],
            "locus_source": "TAIR",
        },
    ],
    "upstream_version": "2026_03",
}


@pytest.mark.asyncio
async def test_live_hits_are_answered_whole_and_the_request_is_read_back(
    httpx_mock: HTTPXMock,
) -> None:
    # match_headers: a request without the JSON Accept header gets no response.
    httpx_mock.add_response(
        url=SEARCH,
        method="GET",
        match_headers={"Accept": "application/json"},
        json={"results": [C0LGF4, Q9ZVD4]},
        headers={"x-total-results": "2", "x-uniprot-release": "2026_03"},
    )
    async with httpx.AsyncClient() as client:
        r = await uniprot.entry_members(client, "PF00069", reviewed_only=False)
        again = await uniprot.entry_members(client, "PF00069", reviewed_only=False)
    assert r == _WHOLE
    # One response only: the second answer came from the cache, whole.
    assert again == _WHOLE and len(httpx_mock.get_requests()) == 1
    (request,) = httpx_mock.get_requests()
    assert dict(request.url.params) == {
        "query": "xref:pfam-PF00069 AND organism_id:3702",
        "format": "json",
        "fields": (
            "accession,reviewed,gene_primary,gene_oln,protein_name,"
            "xref_ensemblplants,xref_araport,xref_tair"
        ),
        "size": "100",
    }
    assert request.extensions["timeout"]["read"] == uniprot.DEFAULT_TIMEOUT


@pytest.mark.asyncio
async def test_the_page_size_is_clamped_to_uniprots_range(httpx_mock: HTTPXMock) -> None:
    httpx_mock.add_response(
        url=SEARCH,
        json={"results": [OLN_ONLY]},
        headers={"x-total-results": "1"},
        is_reusable=True,
    )
    async with httpx.AsyncClient() as client:
        for asked in (0, 1, 7, 500, 501):
            uniprot._CACHE.clear()  # equal clamped sizes would otherwise share a page
            await uniprot.entry_members(client, "PF00069", page_size=asked)
    sizes = [req.url.params["size"] for req in httpx_mock.get_requests()]
    assert sizes == ["1", "1", "7", "500", "500"]


@live_only
@pytest.mark.asyncio
async def test_live_a_submission_named_trembl_hit_is_named_and_unreviewed() -> None:
    """Q9ZVD4's shape is UniProt's on one day; this notices a change in how an
    unreviewed, submission-named entry arrives (name null, reviewed wrong)."""
    async with httpx.AsyncClient() as client:
        r = await uniprot.entry_members(client, "PF00069", reviewed_only=False, page_size=500)
        pages = [r]
        while pages[-1]["next_cursor"] is not None and len(pages) < 10:
            pages.append(
                await uniprot.entry_members(
                    client,
                    "PF00069",
                    reviewed_only=False,
                    page_size=500,
                    cursor=pages[-1]["next_cursor"],
                )
            )
    members = [m for p in pages for m in p["members"]]
    assert {m["reviewed"] for m in members} == {True, False}  # both kinds present
    assert all(m["protein_name"] for m in members), [
        m["accession"] for m in members if not m["protein_name"]
    ]
