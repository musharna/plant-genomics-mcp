"""Edge cases of the Ensembl Plants client that its surviving mutants found (#96).

Each test pins what a caller sees: the request URL, the error message, a
boundary of an argument or of a body the shape accepts. URLs and messages are
literals, never the module's own constants.
"""

from __future__ import annotations

import re
from collections.abc import Awaitable, Callable
from typing import Any

import httpx
import pytest
from pytest_httpx import HTTPXMock

from plant_genomics_mcp import _http, ensembl_plants
from plant_genomics_mcp.errors import (
    InvalidArguments,
    NotFoundError,
    UpstreamUnavailableError,
)
from tests.test_ensembl_assembly import RICE, RICE_KARYOTYPE
from tests.test_ensembl_assembly import _answer as _assembly_answer
from tests.test_ensembl_paralogs import _answer as _homology_answer
from tests.test_ensembl_paralogs import _paralog
from tests.test_ensembl_plants import _REAL, _protein
from tests.test_gene_tree_members import TREE_ID, _leaf, _tree

_LOOKUP = "https://rest.ensembl.org/lookup/id/{}?species=arabidopsis_thaliana&expand=0"
_PROTEIN = (
    "https://rest.ensembl.org/sequence/id/AT1G01010.1?species=arabidopsis_thaliana&type=protein"
)
_TREE_BY_ID = (
    "https://rest.ensembl.org/genetree/id/EPlGT00940000167082"
    "?compara=plants&aligned=0&sequence=none"
)
_TREE_BY_LOCUS = (
    "https://rest.ensembl.org/genetree/member/id/arabidopsis_thaliana/AT1G19850"
    "?compara=plants&aligned=0&sequence=none"
)
_HOMOLOGY = (
    "https://rest.ensembl.org/homology/id/arabidopsis_thaliana/AT2G28350"
    "?compara=plants&type=paralogues&sequence=none"
)
_ASSEMBLY = "https://rest.ensembl.org/info/assembly/arabidopsis_thaliana"
# A body field long enough that the 120-character excerpt in a message is cut.
_FILLER = "x" * 200


@pytest.fixture(autouse=True)
def _no_sleep(monkeypatch: pytest.MonkeyPatch) -> None:
    """A request no mock matches is retried on backoff; never sleep for real."""

    async def _skip(_seconds: float) -> None:
        return None

    monkeypatch.setattr(_http.asyncio, "sleep", _skip)


def _problem(exc: BaseException) -> str:
    """The shape's own words inside cached_get's 'no readable result' error."""
    m = re.search(r"without a readable result \((.*)\); this is not a count of zero\Z", str(exc))
    assert m, str(exc)
    return m.group(1)


def _serve_twice(httpx_mock: HTTPXMock, url: str, body: object) -> None:
    """A shape refusal is asked once more before it is an error."""
    for _ in range(2):
        httpx_mock.add_response(url=url, json=body)


def _lookup_record(gene: str, **extra: object) -> dict[str, object]:
    return {"id": gene, "species": "arabidopsis_thaliana", **extra}


# ---------- locus and region validation names the backend ----------

_Call = Callable[[httpx.AsyncClient, str], Awaitable[dict[str, Any]]]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "call",
    [
        pytest.param(lambda c, x: ensembl_plants.lookup_locus(c, x), id="lookup_locus"),
        pytest.param(lambda c, x: ensembl_plants.lookup_xrefs(c, x), id="lookup_xrefs"),
        pytest.param(lambda c, x: ensembl_plants.get_sequence(c, x), id="get_sequence"),
        pytest.param(lambda c, x: ensembl_plants.paralogs(c, x), id="paralogs"),
        pytest.param(lambda c, x: ensembl_plants.gene_tree_members(c, locus=x), id="gene_tree"),
    ],
)
async def test_a_malformed_locus_is_refused_in_ensembl_plants_name(
    httpx_mock: HTTPXMock, call: _Call
) -> None:
    httpx_mock.add_response(url=_LOOKUP.format("AT1G01010"), json=_lookup_record("AT1G01010"))
    async with httpx.AsyncClient() as client:
        with pytest.raises(NotFoundError) as caught:
            await call(client, "AT1G/01010")
        # Positive control: a well-formed locus passes the same validator.
        record = await ensembl_plants.lookup_locus(client, "AT1G01010")
    assert str(caught.value).startswith(
        "[NotFoundError] Ensembl Plants: invalid locus 'AT1G/01010' "
    )
    assert record["id"] == "AT1G01010"


@pytest.mark.asyncio
async def test_region_query_names_the_region_field_and_takes_a_one_base_interval(
    httpx_mock: HTTPXMock,
) -> None:
    httpx_mock.add_response(
        url="https://rest.ensembl.org/overlap/region/arabidopsis_thaliana/1:3631-3631?feature=gene",
        json=[],
    )
    async with httpx.AsyncClient() as client:
        with pytest.raises(NotFoundError) as caught:
            await ensembl_plants.region_query(client, "1?feature=exon", 1, 10)
        one_base = await ensembl_plants.region_query(client, "1", 3631, 3631)
    assert str(caught.value) == (
        "[NotFoundError] Ensembl Plants: invalid region '1?feature=exon' "
        "(contains a path/query metacharacter)"
    )
    assert (one_base["region"], one_base["count"]) == ("1:3631-3631", 0)


# ---------- lookup and xrefs ----------


@pytest.mark.asyncio
async def test_a_lookup_record_without_an_id_is_quoted_to_120_characters(
    httpx_mock: HTTPXMock,
) -> None:
    bad = {"species": "arabidopsis_thaliana", "description": _FILLER}
    _serve_twice(httpx_mock, _LOOKUP.format("AT1G01010"), bad)
    httpx_mock.add_response(url=_LOOKUP.format("AT1G01010"), json=_lookup_record("AT1G01010"))
    async with httpx.AsyncClient() as client:
        with pytest.raises(UpstreamUnavailableError) as caught:
            await ensembl_plants.lookup_locus(client, "AT1G01010")
        record = await ensembl_plants.lookup_locus(client, "AT1G01010")
    assert _problem(caught.value) == f"no string 'id' in {str(bad)[:120]}"
    assert record["organism"] == "arabidopsis_thaliana"


@pytest.mark.asyncio
async def test_xrefs_roll_up_only_rows_with_both_a_db_and_an_id(httpx_mock: HTTPXMock) -> None:
    httpx_mock.add_response(
        url="https://rest.ensembl.org/xrefs/id/AT1G01010?species=arabidopsis_thaliana",
        json=[
            {"dbname": "Uniprot/SWISSPROT", "primary_id": "Q0WV96"},
            {"dbname": "GO", "primary_id": ""},
            {"dbname": "", "primary_id": "NAC001"},
        ],
    )
    async with httpx.AsyncClient() as client:
        result = await ensembl_plants.lookup_xrefs(client, "AT1G01010")
    assert result["count"] == 3
    assert result["by_db"] == {"Uniprot/SWISSPROT": ["Q0WV96"]}


# ---------- get_sequence ----------


@pytest.mark.asyncio
async def test_genomic_sequence_relays_its_description_and_version(httpx_mock: HTTPXMock) -> None:
    httpx_mock.add_response(
        url="https://rest.ensembl.org/sequence/id/AT1G01010?species=arabidopsis_thaliana&type=genomic",
        json={
            "id": "AT1G01010",
            "molecule": "dna",
            "seq": "ACGTACGT",
            "desc": "chromosome:TAIR10:1:3631:5899:1",
            "version": 1,
        },
    )
    async with httpx.AsyncClient() as client:
        result = await ensembl_plants.get_sequence(client, "AT1G01010", seq_type="genomic")
    assert result["description"] == "chromosome:TAIR10:1:3631:5899:1"
    assert result["version"] == 1
    assert (result["sequence"], result["length"]) == ("ACGTACGT", 8)


@pytest.mark.asyncio
async def test_a_sequence_without_seq_or_with_stops_is_named_in_the_error(
    httpx_mock: HTTPXMock,
) -> None:
    httpx_mock.add_response(
        url=_LOOKUP.format("AT1G01010"),
        json=_lookup_record(
            "AT1G01010", object_type="Gene", version=None, canonical_transcript="AT1G01010.1."
        ),
    )
    no_seq = {"id": "AT1G01010.1", "molecule": "protein", "desc": _FILLER}
    _serve_twice(httpx_mock, _PROTEIN, no_seq)
    # Two stops: the message names the first.
    _serve_twice(httpx_mock, _PROTEIN, _protein("MA*K*"))
    httpx_mock.add_response(url=_PROTEIN, json=_protein(_REAL))
    async with httpx.AsyncClient() as client:
        with pytest.raises(UpstreamUnavailableError) as missing:
            await ensembl_plants.get_sequence(client, "AT1G01010")
        with pytest.raises(UpstreamUnavailableError) as stops:
            await ensembl_plants.get_sequence(client, "AT1G01010")
        result = await ensembl_plants.get_sequence(client, "AT1G01010")
    assert _problem(missing.value) == f"no seq in {str(no_seq)[:120]}"
    assert _problem(stops.value) == (
        "protein 'AT1G01010.1' has a stop symbol at residue 3 of 5; "
        "no Ensembl Plants protein holds one"
    )
    assert result["sequence"] == _REAL


# ---------- gene_tree_members ----------


@pytest.mark.asyncio
async def test_gene_tree_query_and_organism_by_id_and_by_locus(httpx_mock: HTTPXMock) -> None:
    tree = _tree()
    bare = _leaf("AT1G19860", "unused", 3702, "Arabidopsis thaliana strain Columbia")
    del bare["sequence"]
    tree["tree"]["children"].append(bare)
    httpx_mock.add_response(url=_TREE_BY_ID, json=tree)
    httpx_mock.add_response(url=_TREE_BY_LOCUS, json=_tree())
    async with httpx.AsyncClient() as client:
        by_id = await ensembl_plants.gene_tree_members(client, TREE_ID)
        by_locus = await ensembl_plants.gene_tree_members(client, locus="AT1G19850")
    proteins = {m["locus"]: m["protein_id"] for m in by_id["members"]}
    assert proteins["AT1G19860"] is None
    assert proteins["AT1G19850"] == "AT1G19850.1"
    assert (by_id["locus"], by_id["organism"]) == (None, None)
    assert (by_locus["locus"], by_locus["organism"]) == ("AT1G19850", "arabidopsis_thaliana")


@pytest.mark.asyncio
async def test_gene_tree_needs_exactly_one_of_id_or_locus(httpx_mock: HTTPXMock) -> None:
    httpx_mock.add_response(url=_TREE_BY_ID, json=_tree())
    async with httpx.AsyncClient() as client:
        with pytest.raises(InvalidArguments) as both:
            await ensembl_plants.gene_tree_members(client, TREE_ID, locus="AT1G19850")
        result = await ensembl_plants.gene_tree_members(client, TREE_ID)
    assert str(both.value) == (
        "[InvalidArguments] gene_tree_members: pass exactly one of gene_tree_id or locus"
    )
    assert result["total"] == 5


@pytest.mark.asyncio
async def test_gene_tree_limit_bounds_and_truncation(httpx_mock: HTTPXMock) -> None:
    httpx_mock.add_response(url=_TREE_BY_ID, json=_tree(), is_reusable=True)
    async with httpx.AsyncClient() as client:
        for bad in (0, 1001):
            with pytest.raises(ValueError) as caught:
                await ensembl_plants.gene_tree_members(client, TREE_ID, limit=bad)
            assert str(caught.value) == f"limit must be in 1..1000, got {bad}"
        one = await ensembl_plants.gene_tree_members(client, TREE_ID, limit=1)
        exact = await ensembl_plants.gene_tree_members(client, TREE_ID, limit=5)
        most = await ensembl_plants.gene_tree_members(client, TREE_ID, limit=1000)
    assert (one["returned"], one["truncated"]) == (1, True)
    assert (exact["total"], exact["returned"], exact["truncated"]) == (5, 5, False)
    assert (most["returned"], most["truncated"]) == (5, False)


@pytest.mark.asyncio
async def test_a_malformed_gene_tree_is_named_in_the_error(httpx_mock: HTTPXMock) -> None:
    node_not_object = {"id": TREE_ID, "tree": {"children": [5]}}
    children_not_list = {"id": TREE_ID, "tree": {"children": "AB"}}
    no_tree = {"id": TREE_ID, "type": "gene tree", "note": _FILLER}
    for bad in (node_not_object, children_not_list, no_tree):
        _serve_twice(httpx_mock, _TREE_BY_ID, bad)
    httpx_mock.add_response(url=_TREE_BY_ID, json=_tree())
    problems = []
    async with httpx.AsyncClient() as client:
        for _ in range(3):
            with pytest.raises(UpstreamUnavailableError) as caught:
                await ensembl_plants.gene_tree_members(client, TREE_ID)
            problems.append(_problem(caught.value))
        result = await ensembl_plants.gene_tree_members(client, TREE_ID)
    assert problems == [
        "tree node is int, not an object",
        "children is str, not a list",
        f"no tree object in {str(no_tree)[:120]}",
    ]
    assert result["total"] == 5


# ---------- paralogs ----------


@pytest.mark.asyncio
async def test_a_malformed_homology_answer_is_named_in_the_error(httpx_mock: HTTPXMock) -> None:
    no_data = {"error": _FILLER}
    homologies_not_list = {"data": [{"id": "AT2G28350", "homologies": None}]}
    row_not_object = _homology_answer("AT2G28350", [5])  # type: ignore[list-item]
    no_target_id = {"type": "other_paralog", "target": {"species": "arabidopsis_thaliana"}}
    id_not_text = {"type": "other_paralog", "target": {"id": 5, "species": "arabidopsis_thaliana"}}
    type_not_text = {
        "type": 5,
        "target": {"id": "AT1G01010", "species": "arabidopsis_thaliana"},
    }
    bodies: list[object] = [
        no_data,
        homologies_not_list,
        row_not_object,
        _homology_answer("AT2G28350", [no_target_id]),
        _homology_answer("AT2G28350", [id_not_text]),
        _homology_answer("AT2G28350", [type_not_text]),
    ]
    for bad in bodies:
        _serve_twice(httpx_mock, _HOMOLOGY, bad)
    good = _paralog("AT3G61830", "within_species_paralog", "Brassicaceae", 40.0)
    httpx_mock.add_response(url=_HOMOLOGY, json=_homology_answer("AT2G28350", [good]))
    problems = []
    async with httpx.AsyncClient() as client:
        for _ in bodies:
            with pytest.raises(UpstreamUnavailableError) as caught:
                await ensembl_plants.paralogs(client, "AT2G28350")
            problems.append(_problem(caught.value))
        result = await ensembl_plants.paralogs(client, "AT2G28350")
    assert problems == [
        f"no data list in {str(no_data)[:120]}",
        "no homologies list in {'id': 'AT2G28350', 'homologies': None}",
        "row is int, not an object",
        f"row without target id, species or type (KeyError('id')): {no_target_id!r:.200}",
        f"row target id or type is not a string: {id_not_text!r:.200}",
        f"row target id or type is not a string: {type_not_text!r:.200}",
    ]
    assert [p["locus"] for p in result["paralogs"]] == ["AT3G61830"]


@pytest.mark.asyncio
async def test_a_paralogue_without_identity_sorts_after_one_with_any(
    httpx_mock: HTTPXMock,
) -> None:
    unknown = _paralog("AT1G00001", "other_paralog", "Brassicaceae", 0.0)
    unknown["target"]["perc_id"] = None
    faint = _paralog("AT1G00002", "other_paralog", "Brassicaceae", 0.5)
    httpx_mock.add_response(url=_HOMOLOGY, json=_homology_answer("AT2G28350", [unknown, faint]))
    async with httpx.AsyncClient() as client:
        result = await ensembl_plants.paralogs(client, "AT2G28350")
    assert [p["locus"] for p in result["paralogs"]] == ["AT1G00002", "AT1G00001"]


@pytest.mark.asyncio
async def test_an_empty_homology_answer_is_checked_in_the_callers_organism(
    httpx_mock: HTTPXMock,
) -> None:
    httpx_mock.add_response(
        url=(
            "https://rest.ensembl.org/homology/id/oryza_sativa/Os01g0100100"
            "?compara=plants&type=paralogues&sequence=none"
        ),
        json={"data": []},
    )
    httpx_mock.add_response(
        url="https://rest.ensembl.org/lookup/id/Os01g0100100?species=oryza_sativa&expand=0",
        json={"id": "Os01g0100100", "species": "oryza_sativa"},
    )
    async with httpx.AsyncClient() as client:
        result = await ensembl_plants.paralogs(client, "Os01g0100100", organism="rice")
    assert (result["organism"], result["found"], result["total"]) == ("oryza_sativa", False, 0)


@pytest.mark.asyncio
async def test_paralogs_limit_bounds_and_truncation(httpx_mock: HTTPXMock) -> None:
    rows = [
        _paralog("AT3G61830", "within_species_paralog", "Brassicaceae", 40.0),
        _paralog("AT1G19220", "other_paralog", "Brassicaceae", 30.0),
    ]
    httpx_mock.add_response(
        url=_HOMOLOGY, json=_homology_answer("AT2G28350", rows), is_reusable=True
    )
    async with httpx.AsyncClient() as client:
        for bad in (0, 1001):
            with pytest.raises(ValueError) as caught:
                await ensembl_plants.paralogs(client, "AT2G28350", limit=bad)
            assert str(caught.value) == f"limit must be in 1..1000, got {bad}"
        one = await ensembl_plants.paralogs(client, "AT2G28350", limit=1)
        exact = await ensembl_plants.paralogs(client, "AT2G28350", limit=2)
        most = await ensembl_plants.paralogs(client, "AT2G28350", limit=1000)
    assert (one["returned"], one["truncated"]) == (1, True)
    assert (exact["total"], exact["returned"], exact["truncated"]) == (2, 2, False)
    assert (most["returned"], most["truncated"]) == (2, False)


# ---------- assembly ----------


@pytest.mark.asyncio
async def test_assembly_limit_bounds_and_truncation(httpx_mock: HTTPXMock) -> None:
    httpx_mock.add_response(
        url=_ASSEMBLY, json=_assembly_answer(RICE, RICE_KARYOTYPE), is_reusable=True
    )
    async with httpx.AsyncClient() as client:
        for bad in (0, 2001):
            with pytest.raises(ValueError) as caught:
                await ensembl_plants.assembly(client, limit=bad)
            assert str(caught.value) == f"limit must be in 1..2000, got {bad}"
        one = await ensembl_plants.assembly(client, limit=1)
        exact = await ensembl_plants.assembly(client, limit=7)
        most = await ensembl_plants.assembly(client, limit=2000)
    assert (one["returned"], one["truncated"]) == (1, True)
    assert (exact["total"], exact["returned"], exact["truncated"]) == (7, 7, False)
    assert (most["returned"], most["truncated"]) == (7, False)


@pytest.mark.asyncio
async def test_assembly_without_karyotype_and_equal_lengths_sort_by_name(
    httpx_mock: HTTPXMock,
) -> None:
    body = _assembly_answer(
        [
            ("scaffold_B", 500, "scaffold"),
            ("1", 1000, "chromosome"),
            ("scaffold_A", 500, "scaffold"),
            ("scaffold_1bp", 1, "scaffold"),
        ],
        [],
    )
    del body["karyotype"]
    httpx_mock.add_response(url=_ASSEMBLY, json=body)
    async with httpx.AsyncClient() as client:
        result = await ensembl_plants.assembly(client)
    assert result["karyotype"] == []
    assert [r["name"] for r in result["regions"]] == [
        "1",
        "scaffold_A",
        "scaffold_B",
        "scaffold_1bp",
    ]
    assert not any(r["in_karyotype"] for r in result["regions"])
    assert result["regions"][-1]["length"] == 1


@pytest.mark.asyncio
async def test_a_malformed_assembly_is_named_in_the_error(httpx_mock: HTTPXMock) -> None:
    no_regions = _assembly_answer([], [])
    missing_regions = {"assembly_name": "TAIR10", "note": _FILLER}
    karyotype_not_names = _assembly_answer([("1", 1000, "chromosome")], [1])  # type: ignore[list-item]
    repeated = _assembly_answer(
        [("1", 1000, "chromosome"), ("1", 900, "chromosome"), ("2", 800, "chromosome")], []
    )
    name_not_text = {"top_level_region": [{"name": 5, "length": 10}]}
    bodies: list[object] = [
        no_regions,
        missing_regions,
        karyotype_not_names,
        repeated,
        name_not_text,
    ]
    for bad in bodies:
        _serve_twice(httpx_mock, _ASSEMBLY, bad)
    httpx_mock.add_response(
        url=_ASSEMBLY, json=_assembly_answer([("1", 1000, "chromosome")], ["1"])
    )
    problems = []
    async with httpx.AsyncClient() as client:
        for _ in bodies:
            with pytest.raises(UpstreamUnavailableError) as caught:
                await ensembl_plants.assembly(client)
            problems.append(_problem(caught.value))
        result = await ensembl_plants.assembly(client)
    assert problems == [
        f"no top-level regions in {str(no_regions)[:120]}",
        f"no top-level regions in {str(missing_regions)[:120]}",
        "karyotype is not a list of names: [1]",
        "repeated region names ['1']",
        "region with unusable name or length: {'name': 5, 'length': 10}",
    ]
    assert [r["name"] for r in result["regions"]] == ["1"]


# ---------- an unusable canonical transcript is an unreadable answer (#328) ----------

_PROTEIN_AT1G01020 = (
    "https://rest.ensembl.org/sequence/id/AT1G01020.1?species=arabidopsis_thaliana&type=protein"
)


def _transcript_record(transcript: object) -> dict[str, object]:
    return _lookup_record(
        "AT1G01020", object_type="Gene", version=None, canonical_transcript=transcript
    )


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("transcript", "problem"),
    [
        (7, "canonical_transcript is 7, not an id"),
        ("AT1G01020.1/x.", "canonical_transcript is 'AT1G01020.1/x.', not an id"),
        # Characters LOCUS_RE allows, but no identifier character: the splice
        # point refuses them (#336 review). ".." is "." once the version dot goes.
        ("..", "canonical_transcript is '..', not an id"),
        (".", "canonical_transcript is '.', not an id"),
    ],
    ids=["not-text", "not-an-id", "dots", "one-dot"],
)
async def test_an_unusable_canonical_transcript_is_an_outage_and_not_stored(
    httpx_mock: HTTPXMock, transcript: object, problem: str
) -> None:
    """It was served: ``lookup_locus`` answered outside its own output schema,
    and ``get_sequence`` reported the upstream fault as a missing gene
    (``NotFoundError: invalid locus``) or a bare ``PlantGenomicsError``."""
    for body in (_transcript_record(transcript),) * 4 + (_transcript_record("AT1G01020.1."),):
        httpx_mock.add_response(url=_LOOKUP.format("AT1G01020"), json=body)
    httpx_mock.add_response(url=_PROTEIN_AT1G01020, json=_protein(_REAL))
    expected = (
        "[UpstreamUnavailableError] Ensembl Plants /lookup/id/AT1G01020 answered 200 twice "
        f"without a readable result ({problem}); this is not a count of zero"
    )
    async with httpx.AsyncClient() as client:
        with pytest.raises(UpstreamUnavailableError) as looked_up:
            await ensembl_plants.lookup_locus(client, "AT1G01020")
        with pytest.raises(UpstreamUnavailableError) as sequenced:
            await ensembl_plants.get_sequence(client, "AT1G01020")
        # Positive control: nothing was stored, so a readable answer is read.
        result = await ensembl_plants.get_sequence(client, "AT1G01020")
    assert str(looked_up.value) == str(sequenced.value) == expected
    assert result["sequence"] == _REAL


# ---------- a stable-id prefix is stripped only when the registry names one ----------


@pytest.mark.asyncio
async def test_a_leaf_id_is_stripped_only_of_its_organisms_registry_prefix(
    httpx_mock: HTTPXMock,
) -> None:
    """Only the registry's prefix is cut (tomato ``gene-``). A listed organism
    with no prefix (Arabidopsis) and an unlisted taxid (rice Indica, 39946)
    keep the leaf's id exactly as Compara spelled it, whatever it starts with."""
    tree = _tree()
    tree["tree"]["children"] += [
        _leaf("XXXXAT1G19870", "XXXXAT1G19870.1", 3702, "Arabidopsis thaliana strain Columbia"),
        _leaf("XXXXOsI_000001", "XXXXOsI_000001.1", 39946, "Oryza sativa Indica Group"),
    ]
    httpx_mock.add_response(url=_TREE_BY_ID, json=tree)
    async with httpx.AsyncClient() as client:
        result = await ensembl_plants.gene_tree_members(client, TREE_ID)
    by_taxid = {m["taxid"]: (m["locus"], m["organism"]) for m in result["members"]}
    assert by_taxid[39946] == ("XXXXOsI_000001", None)
    loci = {m["locus"] for m in result["members"]}
    assert "XXXXAT1G19870" in loci
    # Positive control: the tomato leaf loses the registry's "gene-" prefix.
    assert by_taxid[4081] == ("Solyc04g081240.2", "solanum_lycopersicum")


# ---------- the trailing version dot is dropped only when the version is null ----------


def test_a_canonical_transcript_keeps_its_trailing_dot_when_the_gene_has_a_version() -> None:
    """Ensembl builds "<id>.<version>"; the dangling dot is only the null
    version's, so a gene that names a version keeps the id as served."""
    versioned = ensembl_plants.project_lookup(
        _lookup_record("AT1G01010", version=2, canonical_transcript="AT1G01010.1.")
    )
    unversioned = ensembl_plants.project_lookup(
        _lookup_record("AT1G01010", version=None, canonical_transcript="AT1G01010.1.")
    )
    assert versioned["canonical_transcript"] == "AT1G01010.1."
    assert unversioned["canonical_transcript"] == "AT1G01010.1"


# ---------- a record's own id is held to the locus shape ----------


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "record_id",
    # "AT1G01020.1/x" breaks LOCUS_RE; ".." passes it with no identifier
    # character, which the splice point refuses (#336 review).
    ["AT1G01020.1/x", ".."],
    ids=["not-an-id", "dots"],
)
async def test_an_unusable_record_id_is_an_outage_and_not_stored(
    httpx_mock: HTTPXMock, record_id: str
) -> None:
    """A transcript's own id is the one ``get_sequence`` asks for. A malformed
    one was stored, served by ``lookup_locus``, and reported by ``get_sequence``
    as the user's ``NotFoundError: invalid locus``: the #328 fault, for the
    id instead of the canonical transcript."""
    bad = _lookup_record(record_id, object_type="Transcript")
    for body in (bad,) * 4 + (_lookup_record("AT1G01020.1", object_type="Transcript"),):
        httpx_mock.add_response(url=_LOOKUP.format("AT1G01020.1"), json=body)
    httpx_mock.add_response(url=_PROTEIN_AT1G01020, json=_protein(_REAL))
    expected = (
        "[UpstreamUnavailableError] Ensembl Plants /lookup/id/AT1G01020.1 answered 200 twice "
        f"without a readable result (id is {record_id!r}, not an id); this is not a count of zero"
    )
    async with httpx.AsyncClient() as client:
        with pytest.raises(UpstreamUnavailableError) as looked_up:
            await ensembl_plants.lookup_locus(client, "AT1G01020.1")
        with pytest.raises(UpstreamUnavailableError) as sequenced:
            await ensembl_plants.get_sequence(client, "AT1G01020.1")
        # Positive control: nothing was stored, so a well-formed transcript
        # record is read and its id is the one the protein is fetched by.
        result = await ensembl_plants.get_sequence(client, "AT1G01020.1")
    assert str(looked_up.value) == str(sequenced.value) == expected
    assert result["sequence"] == _REAL


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("extra", "problem"),
    [
        ({"seq_region_name": "1/../x"}, "seq_region_name is '1/../x', not a region name"),
        ({"seq_region_name": ".."}, "seq_region_name is '..', not a region name"),
        ({"start": "1"}, "start is '1', not a coordinate"),
        ({"end": True}, "end is True, not a coordinate"),
    ],
)
async def test_a_region_or_coordinate_that_cannot_form_a_region_path_is_an_outage_and_not_stored(
    httpx_mock: HTTPXMock, extra: dict[str, object], problem: str
) -> None:
    """``locus_variants`` splices the region and coordinates into
    ``/overlap/region/<slug>/<region>:<start>-<end>``: a region with ``/`` or
    ``..`` named another endpoint (#96)."""
    real = {"seq_region_name": "1", "start": 3631, "end": 5899}
    bad = _lookup_record("AT1G01010", **{**real, **extra})
    for body in (bad, bad, _lookup_record("AT1G01010", **real)):
        httpx_mock.add_response(url=_LOOKUP.format("AT1G01010"), json=body)
    async with httpx.AsyncClient() as client:
        with pytest.raises(UpstreamUnavailableError) as e:
            await ensembl_plants.lookup_locus(client, "AT1G01010")
        # Positive control: nothing was stored, so a well-formed record is read.
        good = await ensembl_plants.lookup_locus(client, "AT1G01010")
    assert str(e.value) == (
        "[UpstreamUnavailableError] Ensembl Plants /lookup/id/AT1G01010 answered 200 twice "
        f"without a readable result ({problem}); this is not a count of zero"
    )
    assert (good["seq_region_name"], good["start"], good["end"]) == ("1", 3631, 5899)
