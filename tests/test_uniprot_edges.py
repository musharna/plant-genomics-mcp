"""UniProt edge cases that surviving mutants showed no test observed (#96).

Each test names the mutants it kills; the run that showed them survive is
nightly-guardrails 47072808539 (mutmut 3.8.1), re-run locally 2026-12-04.
"""

from __future__ import annotations

import re

import httpx
import pytest
from pytest_httpx import HTTPXMock

from plant_genomics_mcp import _http, uniprot
from plant_genomics_mcp.errors import InvalidArguments, NotFoundError, PlantGenomicsError

SEARCH = re.compile(r"^https://rest\.uniprot\.org/uniprotkb/search.*")
INTERPRO = "https://www.ebi.ac.uk/interpro/api/entry/pfam/{}/"


@pytest.fixture(autouse=True)
def _clear_cache() -> None:
    uniprot._CACHE.clear()


def _search_body(accession: str = "Q0WV96") -> dict:
    return {
        "results": [
            {
                "primaryAccession": accession,
                "uniProtkbId": "NAC1_ARATH",
                "entryType": "UniProtKB reviewed (Swiss-Prot)",
                "genes": [{"geneName": {"value": "NAC001"}}],
                "organism": {"scientificName": "Arabidopsis thaliana", "taxonId": 3702},
            }
        ]
    }


# ---------- _normalize ----------


def test_a_gene_without_a_name_does_not_hide_the_next_gene() -> None:
    """``continue`` -> ``break`` and a ``geneName`` default of None survived:
    no record had a nameless gene before a named one."""
    hit = {"primaryAccession": "Q1", "genes": [{}, {"geneName": {"value": "ARF5"}}]}
    assert uniprot._normalize(hit, "AT1G19850")["geneNames"] == ["ARF5"]


def test_a_record_without_an_accession_has_no_web_url() -> None:
    out = uniprot._normalize({"uniProtkbId": "X_ARATH"}, "q")
    assert (out["primaryAccession"], out["web_url"]) == ("", None)
    # Positive control: with an accession the link is built.
    assert uniprot._normalize({"primaryAccession": "Q1"}, "q")["web_url"] == (
        "https://www.uniprot.org/uniprotkb/Q1"
    )


@pytest.mark.asyncio
async def test_a_search_answer_carries_uniprots_release_and_is_cached(
    httpx_mock: HTTPXMock,
) -> None:
    """The release header never reached the result, and nothing read the
    search cache (a cache that was never read or never written both passed)."""
    httpx_mock.add_response(
        url=SEARCH, json=_search_body(), headers={"x-uniprot-release": "2026_04"}
    )
    async with httpx.AsyncClient() as client:
        first = await uniprot.lookup_locus(client, "AT1G01010")
        second = await uniprot.lookup_locus(client, "AT1G01010")
    assert first["upstream_version"] == second["upstream_version"] == "2026_04"
    assert first["primaryAccession"] == second["primaryAccession"] == "Q0WV96"
    (req,) = httpx_mock.get_requests()
    assert req.headers["Accept"] == "application/json"
    assert req.extensions["timeout"]["read"] == 30.0


@pytest.mark.asyncio
async def test_an_entry_answer_carries_uniprots_release(httpx_mock: HTTPXMock) -> None:
    httpx_mock.add_response(
        url="https://rest.uniprot.org/uniprotkb/Q9FLJ2.json",
        json={"primaryAccession": "Q9FLJ2", "entryType": "UniProtKB reviewed (Swiss-Prot)"},
        headers={"x-uniprot-release": "2026_04"},
    )
    async with httpx.AsyncClient() as client:
        out = await uniprot.lookup_locus(client, "Q9FLJ2")
    assert out["upstream_version"] == "2026_04"
    (req,) = httpx_mock.get_requests()
    assert req.headers["Accept"] == "application/json"
    assert req.extensions["timeout"]["read"] == 30.0


# ---------- _inactive_reason ----------


@pytest.mark.parametrize(
    ("reason", "expected"),
    [
        # A reason that is not an object, or names no kind, says so.
        ("DELETED", "the entry is inactive (no reason given)"),
        ({"inactiveReasonType": 5}, "the entry is inactive (no reason given)"),
        # A merge target that is not a list is not spelled out letter by letter.
        (
            {"inactiveReasonType": "MERGED", "mergeDemergeTo": "Q1"},
            "the entry is inactive (MERGED)",
        ),
        # No detail: no ": None".
        ({"inactiveReasonType": "DELETED"}, "the entry is inactive (DELETED)"),
        # Positive controls: the shapes UniProt sends.
        (
            {"inactiveReasonType": "MERGED", "mergeDemergeTo": ["Q1", "Q2"]},
            "the entry is inactive (MERGED into Q1, Q2)",
        ),
        (
            {"inactiveReasonType": "DELETED", "deletedReason": "Proteome exclusion"},
            "the entry is inactive (DELETED: Proteome exclusion)",
        ),
    ],
)
def test_the_inactive_reason_reads_only_the_shapes_uniprot_sends(
    reason: object, expected: str
) -> None:
    assert uniprot._inactive_reason({"inactiveReason": reason}) == expected


# ---------- _fasta_residues ----------


def test_residues_without_a_fasta_header_are_unreadable() -> None:
    """``or`` -> ``and`` survived: a body with lines but no ``>`` header
    returned its second line as the sequence."""
    with pytest.raises(_http.UnreadableBody, match="no FASTA header"):
        uniprot._fasta_residues("MKVLAA\nGGHHTT\n")
    assert uniprot._fasta_residues(">sp|Q1|X\nMKVLAA\nGGHHTT\n") == "MKVLAAGGHHTT"


# ---------- _member_loci ----------


def test_an_ordered_locus_name_keeps_its_case_unless_it_is_an_agi() -> None:
    """Recasing every ordered-locus name survived: rice RAP ids are mixed case
    and ATTED-II, Gramene and the locus tools spell them that way."""
    rice = {"genes": [{"orderedLocusNames": [{"value": "Os06g0110000"}]}]}
    assert uniprot._member_loci(rice) == (["Os06g0110000"], "ordered_locus_name")
    agi = {"genes": [{"orderedLocusNames": [{"value": "At2g02990"}]}]}
    assert uniprot._member_loci(agi) == (["AT2G02990"], "ordered_locus_name")


def test_ids_that_are_not_strings_are_skipped() -> None:
    hit = {
        "uniProtKBCrossReferences": [
            {
                "database": "EnsemblPlants",
                "id": "T1",
                "properties": [{"key": "GeneId", "value": 5}],
            },
            {
                "database": "EnsemblPlants",
                "id": "T2",
                "properties": [{"key": "GeneId", "value": "G2"}],
            },
            {
                "database": "EnsemblPlants",
                "id": "T3",
                "properties": [{"key": "GeneId", "value": "G2"}],
            },
        ],
    }
    assert uniprot._member_loci(hit) == (["G2"], "EnsemblPlants")
    ordered = {"genes": [{"orderedLocusNames": [{"value": 7}, {"value": "At1g01010"}]}]}
    assert uniprot._member_loci(ordered) == (["AT1G01010"], "ordered_locus_name")


def test_a_member_with_no_locus_names_no_source() -> None:
    assert uniprot._member_loci({"genes": [{"geneName": {"value": "X"}}]}) == ([], None)


# ---------- _next_cursor ----------


def test_a_next_link_without_a_cursor_ends_the_paging() -> None:
    link = '<https://rest.uniprot.org/uniprotkb/search?query=x&size=25>; rel="next"'
    assert uniprot._next_cursor(link) is None
    assert uniprot._next_cursor(link.replace("size=25", "cursor=abc&size=25")) == "abc"


# ---------- _assert_entry_exists ----------


@pytest.mark.asyncio
async def test_each_interpro_entry_is_checked_once_and_on_its_own(httpx_mock: HTTPXMock) -> None:
    """A cache key that ignored the entry survived: the first entry found would
    have vouched for every other one."""
    httpx_mock.add_response(
        url=INTERPRO.format("PF00069"), json={"metadata": {"accession": "PF00069"}}
    )
    httpx_mock.add_response(url=INTERPRO.format("PF99999"), status_code=204)
    async with httpx.AsyncClient() as client:
        await uniprot._assert_entry_exists(client, "pfam", "PF00069")
        await uniprot._assert_entry_exists(client, "pfam", "PF00069")  # stored
        with pytest.raises(NotFoundError, match="PF99999"):
            await uniprot._assert_entry_exists(client, "pfam", "PF99999")
    reqs = httpx_mock.get_requests()
    assert [r.url.path for r in reqs] == [
        "/interpro/api/entry/pfam/PF00069/",
        "/interpro/api/entry/pfam/PF99999/",
    ]
    assert reqs[0].headers["Accept"] == "application/json"
    assert reqs[0].extensions["timeout"]["read"] == 30.0


@pytest.mark.asyncio
@pytest.mark.parametrize("body", [[{"metadata": {}}], {"metadata": ["PF00069"]}])
async def test_an_interpro_answer_of_the_wrong_shape_is_refused(
    httpx_mock: HTTPXMock, body: object
) -> None:
    httpx_mock.add_response(url=INTERPRO.format("PF00069"), json=body)
    async with httpx.AsyncClient() as client:
        with pytest.raises(PlantGenomicsError, match="does not name 'PF00069'"):
            await uniprot._assert_entry_exists(client, "pfam", "PF00069")
    # Positive control: an answer naming the entry is accepted.
    uniprot._CACHE.clear()
    httpx_mock.add_response(
        url=INTERPRO.format("PF00069"), json={"metadata": {"accession": "PF00069"}}
    )
    async with httpx.AsyncClient() as client:
        assert await uniprot._assert_entry_exists(client, "pfam", "PF00069") is None


# ---------- fetch_sequence / entry_members ----------


@pytest.mark.asyncio
async def test_a_versioned_accession_fetches_the_bare_fasta_with_a_timeout(
    httpx_mock: HTTPXMock,
) -> None:
    """``split(None, 1)`` and ``timeout=None`` survived in fetch_sequence."""
    httpx_mock.add_response(
        url="https://rest.uniprot.org/uniprotkb/Q0WV96.fasta", text=">sp|Q0WV96|X\nMEDQ\n"
    )
    async with httpx.AsyncClient() as client:
        assert await uniprot.fetch_sequence(client, "Q0WV96.2") == "MEDQ"
    (req,) = httpx_mock.get_requests()
    assert req.extensions["timeout"]["read"] == 30.0


@pytest.mark.asyncio
async def test_a_cursor_whose_upstream_position_is_not_text_is_refused_unsent(
    httpx_mock: HTTPXMock,
) -> None:
    """Dropping ``fields={"cursor": str}`` survived: a forged cursor holding
    a number would have been sent to UniProt as its paging token."""
    bound = {"entry": "PF00069", "taxid": 3702, "reviewed_only": True, "page_size": 25}
    forged = _http.encode_cursor("entry_members", bound, {"cursor": 5})
    async with httpx.AsyncClient() as client:
        with pytest.raises(InvalidArguments, match="not one this server issued"):
            await uniprot.entry_members(client, "PF00069", page_size=25, cursor=forged)
    assert httpx_mock.get_requests() == []
    # Positive control: the same cursor with a text position is sent as given.
    httpx_mock.add_response(url=SEARCH, json={"results": []}, headers={"x-total-results": "30"})
    good = _http.encode_cursor("entry_members", bound, {"cursor": "abc"})
    async with httpx.AsyncClient() as client:
        await uniprot.entry_members(client, "PF00069", page_size=25, cursor=good)
    (req,) = httpx_mock.get_requests()
    assert req.url.params["cursor"] == "abc"
