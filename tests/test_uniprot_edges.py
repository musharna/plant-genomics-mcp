"""UniProt edge cases that surviving mutants showed no test observed (#96).

Each test names the mutants it kills; the run that showed them survive is
nightly-guardrails 47072808539 (mutmut 3.8.1), re-run locally 2026-12-04.
"""

from __future__ import annotations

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
    hit = {"primaryAccession": "Q00001", "genes": [{}, {"geneName": {"value": "ARF5"}}]}
    assert uniprot._normalize(hit, "AT1G19850")["geneNames"] == ["ARF5"]


@pytest.mark.parametrize(
    ("hit", "shown"),
    [
        ({"uniProtkbId": "X_ARATH"}, "None"),
        ({"primaryAccession": "Q9M7Q5/../x"}, "'Q9M7Q5/../x'"),
        ({"primaryAccession": "Q9M7Q5\n"}, "'Q9M7Q5\\n'"),
    ],
)
def test_a_record_whose_accession_is_not_an_accession_is_refused(
    hit: dict[str, Any], shown: str
) -> None:
    # Every reader splices the accession into a path (InterPro, AlphaFold, PDBe,
    # the FASTA fetch) or a query: one that is not an accession named another
    # endpoint there, and a record without one was served with no link (#96).
    with pytest.raises(_http.UnreadableBody) as e:
        uniprot._normalize(hit, "q")
    assert str(e.value) == f"[UnreadableBody] primaryAccession is {shown}, not an accession"
    # Positive control: with an accession the link is built.
    assert uniprot._normalize({"primaryAccession": "Q9M7Q5"}, "q")["web_url"] == (
        "https://www.uniprot.org/uniprotkb/Q9M7Q5"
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


# ---------- survivors of 2026-12-10 (#96): requests and error text ----------

ENTRY_JSON = "https://rest.uniprot.org/uniprotkb/{}.json"
FASTA = "https://rest.uniprot.org/uniprotkb/{}.fasta"


@pytest.mark.asyncio
async def test_a_search_and_an_entry_fetch_are_get_requests(httpx_mock: HTTPXMock) -> None:
    """The method string ``"GET"`` -> ``"XXGETXX"`` survived in _search and
    _entry_record: the mocks matched any method."""
    httpx_mock.add_response(url=SEARCH, json=_search_body())
    httpx_mock.add_response(url=ENTRY_JSON.format("Q9FLJ2"), json={"primaryAccession": "Q9FLJ2"})
    async with httpx.AsyncClient() as client:
        assert (await uniprot.lookup_locus(client, "AT1G01010"))["primaryAccession"] == "Q0WV96"
        assert (await uniprot.lookup_locus(client, "Q9FLJ2"))["primaryAccession"] == "Q9FLJ2"
    assert [(r.method, r.url.path) for r in httpx_mock.get_requests()] == [
        ("GET", "/uniprotkb/search"),
        ("GET", "/uniprotkb/Q9FLJ2.json"),
    ]


@pytest.mark.asyncio
async def test_a_record_without_type_or_id_answers_them_empty(httpx_mock: HTTPXMock) -> None:
    """The ``entryType`` and ``uniProtkbId`` defaults reach the caller; a
    default of ``"XXXX"`` for either survived."""
    httpx_mock.add_response(url=ENTRY_JSON.format("Q9FLJ2"), json={"primaryAccession": "Q9FLJ2"})
    httpx_mock.add_response(
        url=ENTRY_JSON.format("Q0WV96"),
        json={
            "primaryAccession": "Q0WV96",
            "uniProtkbId": "NAC1_ARATH",
            "entryType": "UniProtKB reviewed (Swiss-Prot)",
        },
    )
    async with httpx.AsyncClient() as client:
        bare = await uniprot.lookup_locus(client, "Q9FLJ2")
        full = await uniprot.lookup_locus(client, "Q0WV96")
    assert (bare["entryType"], bare["uniProtkbId"], bare["reviewed"]) == ("", "", False)
    # Positive control: stated values are carried as UniProt sent them.
    assert (full["entryType"], full["uniProtkbId"], full["reviewed"]) == (
        "UniProtKB reviewed (Swiss-Prot)",
        "NAC1_ARATH",
        True,
    )


@pytest.mark.asyncio
async def test_an_entry_it_cannot_read_names_the_accession_fetch(httpx_mock: HTTPXMock) -> None:
    """The service named by _entry_record's ``reading`` (None, or recased)
    survived: no test read an entry whose nested fields were the wrong type."""
    url = ENTRY_JSON.format("Q9FLJ2")
    httpx_mock.add_response(url=url, json={"primaryAccession": "Q9FLJ2", "proteinDescription": []})
    httpx_mock.add_response(url=url, json={"primaryAccession": "Q9FLJ2"})
    async with httpx.AsyncClient() as client:
        with pytest.raises(UpstreamUnavailableError) as err:
            await uniprot.lookup_locus(client, "Q9FLJ2")
        assert str(err.value) == (
            "[UpstreamUnavailableError] UniProt accession fetch returned unexpected payload: "
            "AttributeError: 'list' object has no attribute 'get'"
        )
        # Positive control: not stored, so a readable entry is then answered.
        assert (await uniprot.lookup_locus(client, "Q9FLJ2"))["primaryAccession"] == "Q9FLJ2"


@pytest.mark.asyncio
async def test_a_versioned_inactive_accession_is_named_bare(httpx_mock: HTTPXMock) -> None:
    """``split(".", 1)`` -> ``split(None, 1)`` / ``split("XX.XX", 1)`` in
    _fetch_by_accession survived: the refusal would name 'Q9FLJ2.1'."""
    httpx_mock.add_response(
        url=ENTRY_JSON.format("Q9FLJ2"),
        json={
            "primaryAccession": "Q9FLJ2",
            "entryType": "Inactive",
            "inactiveReason": {"inactiveReasonType": "DELETED"},
        },
    )
    httpx_mock.add_response(url=ENTRY_JSON.format("Q0WV96"), json={"primaryAccession": "Q0WV96"})
    async with httpx.AsyncClient() as client:
        with pytest.raises(NotFoundError) as err:
            await uniprot.lookup_locus(client, "Q9FLJ2.1")
        assert str(err.value) == (
            "[NotFoundError] UniProt has no entry for accession='Q9FLJ2': "
            "the entry is inactive (DELETED)"
        )
        # Positive control: an active versioned accession answers.
        out = await uniprot.lookup_locus(client, "Q0WV96.1")
    assert (out["primaryAccession"], out["locus_query"]) == ("Q0WV96", "Q0WV96.1")


@pytest.mark.asyncio
async def test_a_search_without_a_results_list_says_so_in_full(httpx_mock: HTTPXMock) -> None:
    """The message (None, ``str(None)``, a 121-character excerpt, recased
    tail) survived: no test pinned the text, nor sent a body over 120 chars."""
    httpx_mock.add_response(url=SEARCH, json={"messages": ["x" * 200]})
    httpx_mock.add_response(url=SEARCH, json=_search_body())
    async with httpx.AsyncClient() as client:
        with pytest.raises(UpstreamUnavailableError) as err:
            await uniprot.lookup_locus(client, "AT1G01010")
        assert str(err.value) == (
            "[UpstreamUnavailableError] UniProt search answered without a results list "
            "({'messages': ['" + "x" * 105 + "); this is not zero hits"
        )
        # Positive control: not stored, so a page with its results answers.
        assert (await uniprot.lookup_locus(client, "AT1G01010"))["primaryAccession"] == "Q0WV96"


def _locus_hit(accession: str, locus: str) -> dict:
    hit = {
        "primaryAccession": accession,
        "entryType": "UniProtKB reviewed (Swiss-Prot)",
        "genes": [{"geneName": {"value": "ARF1"}}],
        "uniProtKBCrossReferences": [{"database": "Araport", "id": locus}],
    }
    # As _search stores each row: with its reading (#96).
    return {**hit, "_normalized": uniprot._normalize(hit, "")}


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("n_hits", "more"), [(2, ""), (24, ""), (25, " (first page of hits only)")]
)
async def test_a_shared_symbol_names_the_organism_and_a_full_first_page(
    monkeypatch: pytest.MonkeyPatch, n_hits: int, more: str
) -> None:
    """The ``(first page of hits only)`` suffix (dropped, always on, ``>``
    for ``>=``, recased, "XXXX" otherwise) and the taxid passed as None
    survived: no test pinned the refusal's text or held a full page."""
    assert uniprot.SYMBOL_PROBE_SIZE == 25
    page = [_locus_hit(f"Q{i:05d}", "AT1G59750") for i in range(n_hits - 1)]
    page.append(_locus_hit("P36397", "AT2G47170"))

    async def fake(client: object, q: str, *, size: int = 1) -> list[dict]:
        return page

    monkeypatch.setattr(uniprot, "_search", fake)
    async with httpx.AsyncClient() as client:
        with pytest.raises(InvalidArguments) as err:
            await uniprot.lookup_locus(client, "ARF1", organism=39947)
        assert str(err.value) == (
            "[InvalidArguments] 'ARF1' is not a locus id and UniProt matches it to 2 loci in "
            f"organism_id=39947{more}: AT1G59750, AT2G47170. Pass one of them as `locus`."
        )
        # Positive control: one of the loci answers from the same page.
        out = await uniprot.lookup_locus(client, "AT2G47170", organism=39947)
    assert out["primaryAccession"] == "P36397"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("body", "problem"),
    [
        # Header line cut at 80 characters, quoted.
        ("M" * 100, "no FASTA header in '" + "M" * 80 + "'"),
        # The header is quoted, not the residue line, also cut at 80.
        (">" + "h" * 99 + "\n123\n", "no residues after '>" + "h" * 79 + "'"),
    ],
)
async def test_an_unreadable_fasta_names_what_it_read(
    httpx_mock: HTTPXMock, body: str, problem: str
) -> None:
    """_fasta_residues' text (None, ``lines[1]``, 81 characters) survived:
    it is the ``(problem)`` in the error fetch_sequence raises."""
    for _ in range(2):  # cached_get asks once more before giving up
        httpx_mock.add_response(url=FASTA.format("Q0WV96"), text=body)
    # The entry is asked whether it is inactive; it is not.
    httpx_mock.add_response(url=ENTRY_JSON.format("Q0WV96"), json={"primaryAccession": "Q0WV96"})
    httpx_mock.add_response(url=FASTA.format("Q0WV96"), text=">sp|Q0WV96|X\nMEDQ\n")
    async with httpx.AsyncClient() as client:
        with pytest.raises(UpstreamUnavailableError) as err:
            await uniprot.fetch_sequence(client, "Q0WV96")
        assert str(err.value) == (
            "[UpstreamUnavailableError] UniProt FASTA answered 200 twice without a readable "
            f"result ({problem}); this is not a count of zero"
        )
        # Positive control: not stored, so a readable record is then answered.
        assert await uniprot.fetch_sequence(client, "Q0WV96") == "MEDQ"


@pytest.mark.asyncio
async def test_an_accession_without_a_fasta_is_not_found_by_its_bare_name(
    httpx_mock: HTTPXMock,
) -> None:
    """``NotFoundError(None)`` on the 404 path survived, and so did ``rsplit``
    for ``split``: an accession with two dots fetched 'Q0WV96.1.fasta'."""
    httpx_mock.add_response(
        url=FASTA.format("P0XXX0"), status_code=404, text="Error: Resource not found"
    )
    httpx_mock.add_response(url=FASTA.format("Q0WV96"), text=">sp|Q0WV96|X\nMEDQ\n")
    async with httpx.AsyncClient() as client:
        with pytest.raises(NotFoundError) as err:
            await uniprot.fetch_sequence(client, "P0XXX0.2")
        assert str(err.value) == "[NotFoundError] UniProt has no FASTA for accession='P0XXX0'"
        # Positive control: everything after the first dot is dropped.
        assert await uniprot.fetch_sequence(client, "Q0WV96.1.2") == "MEDQ"
    assert [r.url.path for r in httpx_mock.get_requests()] == [
        "/uniprotkb/P0XXX0.fasta",
        "/uniprotkb/Q0WV96.fasta",
    ]


@pytest.mark.asyncio
async def test_a_search_row_whose_accession_is_not_an_accession_is_an_outage_and_not_stored(
    httpx_mock: HTTPXMock,
) -> None:
    # Spliced by InterPro, AlphaFold and PDBe into their paths, ``Q0WV96/../x``
    # named another endpoint; stored, it did so for the whole TTL (#96).
    httpx_mock.add_response(url=SEARCH, json=_search_body("Q0WV96/../x"))
    async with httpx.AsyncClient() as client:
        with pytest.raises(UpstreamUnavailableError) as e:
            await uniprot.lookup_locus(client, "AT1G01010")
    assert str(e.value) == (
        "[UpstreamUnavailableError] UniProt search returned unexpected payload:"
        " primaryAccession is 'Q0WV96/../x', not an accession"
    )
    # Positive control: nothing was stored, so the next call asks again and reads it.
    httpx_mock.add_response(url=SEARCH, json=_search_body())
    async with httpx.AsyncClient() as client:
        assert (await uniprot.lookup_locus(client, "AT1G01010"))["primaryAccession"] == "Q0WV96"
    assert len(httpx_mock.get_requests()) == 2


def test_an_accession_with_a_trailing_newline_is_not_an_accession() -> None:
    # ``$`` matches before a final newline; the pattern is anchored with ``\Z``.
    assert not uniprot._looks_like_uniprot_accession("Q9M7Q5\n")
    assert not uniprot._looks_like_uniprot_accession("Q9M7Q5.1\n")
    # Positive control: the bare and versioned accessions still are.
    assert uniprot._looks_like_uniprot_accession("Q9M7Q5")
    assert uniprot._looks_like_uniprot_accession("Q9M7Q5.1")
