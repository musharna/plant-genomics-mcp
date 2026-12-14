"""KEGG edges the happy-path tests left unobserved (#96 mutation survivors).

Every expected value is a literal, and every message is pinned whole.
"""

from __future__ import annotations

import httpx
import pytest
from pytest_httpx import HTTPXMock

from plant_genomics_mcp import _http, kegg
from plant_genomics_mcp.errors import NotFoundError, UpstreamUnavailableError

_LINK = "https://rest.kegg.jp/link/pathway/ath:AT1G01010"
_LIST = "https://rest.kegg.jp/list/ath:AT1G01010"
_XREFS = "https://rest.ensembl.org/xrefs/id/Os01g0100100?species=oryza_sativa"


@pytest.fixture(autouse=True)
def _clear_cache():
    kegg._CACHE.clear()
    yield
    kegg._CACHE.clear()


async def _no_sleep(_seconds: float) -> None:
    """Skip real backoff delays."""


@pytest.fixture(autouse=True)
def _instant_retries(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(_http.asyncio, "sleep", _no_sleep)


def _record(pid: str, body: str) -> str:
    return f"ENTRY       {pid}                    Pathway\n{body}"


# ---------- the bridge's no-Entrez message ----------


@pytest.mark.parametrize(
    ("xrefs", "said"),
    [
        (["ArrayExpress"], "1 cross-ref"),
        (["ArrayExpress", "Uniprot/SWISSPROT"], "2 cross-refs"),
    ],
)
async def test_the_bridge_counts_cross_refs_in_the_singular_and_plural(
    httpx_mock: HTTPXMock, xrefs: list[str], said: str
) -> None:
    httpx_mock.add_response(
        url="https://rest.ensembl.org/xrefs/id/Os01g0101200?species=oryza_sativa",
        json=[{"dbname": "EntrezGene", "primary_id": "4326461", "display_id": "x"}],
    )
    httpx_mock.add_response(
        url=_XREFS,
        json=[{"dbname": db, "primary_id": "Os01g0100100", "display_id": "x"} for db in xrefs],
    )
    async with httpx.AsyncClient() as client:
        found = await kegg._resolve_locus_to_entrez_id(
            client, "Os01g0101200", organism="oryza_sativa"
        )
        with pytest.raises(NotFoundError) as missing:
            await kegg._resolve_locus_to_entrez_id(client, "Os01g0100100", organism="oryza_sativa")
    assert found == "4326461"
    assert str(missing.value) == (
        "[NotFoundError] KEGG: no Entrez Gene ID for Os01g0100100 (oryza_sativa) — "
        f"Ensembl Plants /xrefs returned {said}, none from EntrezGene"
    )


# ---------- the locus check names KEGG ----------


async def test_an_invalid_locus_is_refused_in_kegg_s_name(httpx_mock: HTTPXMock) -> None:
    httpx_mock.add_response(url=_LINK, text="ath:AT1G01010\tpath:ath00010\n")
    httpx_mock.add_response(
        url="https://rest.kegg.jp/get/path:ath00010",
        text=_record("ath00010", "NAME        Glycolysis / Gluconeogenesis\n"),
    )
    async with httpx.AsyncClient() as client:
        ok = await kegg.lookup_pathways(client, "AT1G01010", organism="arabidopsis_thaliana")
        with pytest.raises(NotFoundError) as refused:
            await kegg.lookup_pathways(client, "..", organism="arabidopsis_thaliana")
    assert [p["id"] for p in ok["pathways"]] == ["ath00010"]
    assert str(refused.value) == (
        "[NotFoundError] KEGG: invalid locus '..' (needs an alphanumeric character)"
    )


# ---------- /link/pathway bodies ----------


@pytest.mark.parametrize(
    "body",
    [
        # A blank line between pairs must not end the read.
        "ath:AT1G01010\tpath:ath00010\n\nath:AT1G01010\tpath:ath00020\n",
        # A pair for another gene is skipped, not the end of the read.
        "ath:AT9G99999\tpath:ath00030\nath:AT1G01010\tpath:ath00010\n"
        "ath:AT1G01010\tpath:ath00020\n",
    ],
    ids=["blank-line", "foreign-gene-first"],
)
async def test_every_pair_for_the_gene_is_read(httpx_mock: HTTPXMock, body: str) -> None:
    httpx_mock.add_response(url=_LINK, text=body)
    for pid, name in [("ath00010", "Glycolysis"), ("ath00020", "TCA cycle")]:
        httpx_mock.add_response(
            url=f"https://rest.kegg.jp/get/path:{pid}",
            text=_record(pid, f"NAME        {name}\nCLASS       Metabolism\n"),
        )
    # Reached only if the pairs were lost; then the id check below names the loss.
    httpx_mock.add_response(url=_LIST, text="ath:AT1G01010\tNAC001\n", is_optional=True)
    async with httpx.AsyncClient() as client:
        result = await kegg.lookup_pathways(client, "AT1G01010", organism="arabidopsis_thaliana")
    assert result["pathways"] == [
        {"id": "ath00010", "name": "Glycolysis", "pathway_class": "Metabolism"},
        {"id": "ath00020", "name": "TCA cycle", "pathway_class": "Metabolism"},
    ]
    assert result["errors"] == []


async def test_a_link_line_that_is_not_a_pair_is_an_outage_quoting_80_chars(
    httpx_mock: HTTPXMock,
) -> None:
    httpx_mock.add_response(
        url="https://rest.kegg.jp/link/pathway/ath:AT3G52930",
        text="ath:AT3G52930\tpath:ath00010\n",
    )
    httpx_mock.add_response(
        url="https://rest.kegg.jp/get/path:ath00010",
        text=_record("ath00010", "NAME        Glycolysis / Gluconeogenesis\n"),
    )
    httpx_mock.add_response(
        url=_LINK,
        text="ath:AT1G01010 path:ath00010 (KEGG wrote a space where the pair needs its tab char)\n",
        is_reusable=True,
    )
    async with httpx.AsyncClient() as client:
        ok = await kegg.lookup_pathways(client, "AT3G52930", organism="arabidopsis_thaliana")
        with pytest.raises(UpstreamUnavailableError) as bad:
            await kegg.lookup_pathways(client, "AT1G01010", organism="arabidopsis_thaliana")
    assert [p["id"] for p in ok["pathways"]] == ["ath00010"]
    assert str(bad.value) == (
        "[UpstreamUnavailableError] KEGG /link/pathway/ath:AT1G01010 answered 200 twice "
        "without a readable result (not a /link pathway line: "
        "'ath:AT1G01010 path:ath00010 (KEGG wrote a space where the pair needs its tab cha'); "
        "this is not a count of zero"
    )


# ---------- /list bodies ----------


async def test_a_list_record_after_a_blank_line_is_a_known_gene_and_other_text_is_not(
    httpx_mock: HTTPXMock,
) -> None:
    httpx_mock.add_response(url="https://rest.kegg.jp/link/pathway/ath:AT3G52930", text="\n")
    httpx_mock.add_response(
        url="https://rest.kegg.jp/list/ath:AT3G52930",
        text="\nath:AT3G52930\tFBA8; fructose-bisphosphate aldolase\n",
        is_reusable=True,
    )
    httpx_mock.add_response(url=_LINK, text="\n", is_reusable=True)
    httpx_mock.add_response(
        url=_LIST,
        text="Unknown command or database: the KEGG REST server could not read the path "
        "/list here\n",
        is_reusable=True,
    )
    async with httpx.AsyncClient() as client:
        known = await kegg.lookup_pathways(client, "AT3G52930", organism="arabidopsis_thaliana")
        with pytest.raises(UpstreamUnavailableError) as bad:
            await kegg.lookup_pathways(client, "AT1G01010", organism="arabidopsis_thaliana")
    assert known["kegg_gene_id"] == "ath:AT3G52930"
    assert known["pathways"] == [] and known["errors"] == []
    assert str(bad.value) == (
        "[UpstreamUnavailableError] KEGG /list/ath:AT1G01010 answered 200 twice "
        "without a readable result (not a /list record: "
        "'Unknown command or database: the KEGG REST server could not read the path /list '); "
        "this is not a count of zero"
    )


# ---------- /get/path records ----------


@pytest.mark.parametrize(
    ("body", "name", "pathway_class"),
    [
        # Continuation rows join the row above: NAME by a space, CLASS by "; ".
        (
            "NAME        Glycolysis /\n            Gluconeogenesis - Arabidopsis thaliana\n"
            "CLASS       Metabolism\n            Carbohydrate metabolism\n",
            "Glycolysis / Gluconeogenesis - Arabidopsis thaliana",
            "Metabolism; Carbohydrate metabolism",
        ),
        # Trailing blanks on a keyword row do not reach the joined value.
        (
            "NAME        Glycolysis /   \n            Gluconeogenesis\n"
            "CLASS       Metabolism   \n            Carbohydrate metabolism\n",
            "Glycolysis / Gluconeogenesis",
            "Metabolism; Carbohydrate metabolism",
        ),
        # A blank line does not end the record.
        (
            "\nNAME        Glycolysis / Gluconeogenesis\nCLASS       Metabolism\n",
            "Glycolysis / Gluconeogenesis",
            "Metabolism",
        ),
    ],
    ids=["continuation", "trailing-blanks", "blank-line"],
)
async def test_a_pathway_record_is_read_row_by_row(
    httpx_mock: HTTPXMock, body: str, name: str, pathway_class: str
) -> None:
    httpx_mock.add_response(url=_LINK, text="ath:AT1G01010\tpath:ath00010\n")
    httpx_mock.add_response(
        url="https://rest.kegg.jp/get/path:ath00010", text=_record("ath00010", body)
    )
    async with httpx.AsyncClient() as client:
        result = await kegg.lookup_pathways(client, "AT1G01010", organism="arabidopsis_thaliana")
    assert result["pathways"] == [{"id": "ath00010", "name": name, "pathway_class": pathway_class}]
    assert result["errors"] == []


async def test_a_pathway_that_cannot_be_fetched_is_listed_bare_with_its_error(
    httpx_mock: HTTPXMock,
) -> None:
    httpx_mock.add_response(
        url=_LINK,
        text="ath:AT1G01010\tpath:ath00010\nath:AT1G01010\tpath:ath00020\n"
        "ath:AT1G01010\tpath:ath00030\n",
    )
    httpx_mock.add_response(
        url="https://rest.kegg.jp/get/path:ath00010",
        text=_record("ath00010", "NAME        Glycolysis\nCLASS       Metabolism\n"),
    )
    # KEGG's miss: a 404 with an empty body.
    httpx_mock.add_response(url="https://rest.kegg.jp/get/path:ath00020", status_code=404, text="")
    httpx_mock.add_response(
        url="https://rest.kegg.jp/get/path:ath00030",
        status_code=500,
        text="Internal Server Error",
        is_reusable=True,
    )
    async with httpx.AsyncClient() as client:
        result = await kegg.lookup_pathways(client, "AT1G01010", organism="arabidopsis_thaliana")
    assert result["pathways"] == [
        {"id": "ath00010", "name": "Glycolysis", "pathway_class": "Metabolism"},
        {"id": "ath00020", "name": "", "pathway_class": ""},
        {"id": "ath00030", "name": "", "pathway_class": ""},
    ]
    assert result["errors"] == [
        "ath00020: [NotFoundError] empty record from /get/path",
        "ath00030: [UpstreamUnavailableError] KEGG /get/path:ath00030 exhausted 3 retries "
        "(last HTTP 500)",
    ]


# ---------- a /get answer that is not a pathway record (#335) ----------

_GET10 = "https://rest.kegg.jp/get/path:ath00010"


@pytest.mark.parametrize(
    "body",
    [
        "Service temporarily busy, try again later\n",
        _record("ath00010", "CLASS       Metabolism\n"),
        # The parser reads a keyword from the first 12 columns, so this row
        # names nothing, and it was served as a pathway named "".
        _record("ath00010", "NAME Glycolysis\n"),
        # Longer than the 80 characters the error quotes.
        "Service temporarily busy: the KEGG API is down for scheduled maintenance until 06:00 JST\n",
    ],
    ids=["busy-page", "entry-without-name", "name-row-out-of-columns", "long-busy-page"],
)
async def test_a_get_answer_that_is_not_a_pathway_record_is_an_error_not_a_nameless_pathway(
    httpx_mock: HTTPXMock, body: str
) -> None:
    """It was served as a pathway named "" with no error, and stored for 24 h."""
    httpx_mock.add_response(url=_LINK, text="ath:AT1G01010\tpath:ath00010\n")
    for _ in range(2):
        httpx_mock.add_response(url=_GET10, text=body)
    httpx_mock.add_response(url=_GET10, text=_record("ath00010", "NAME        Glycolysis\n"))
    async with httpx.AsyncClient() as client:
        refused = await kegg.lookup_pathways(client, "AT1G01010", organism="arabidopsis_thaliana")
        # Positive control: nothing was stored, so the next answer is read.
        read = await kegg.lookup_pathways(client, "AT1G01010", organism="arabidopsis_thaliana")
    assert refused["pathways"] == [{"id": "ath00010", "name": "", "pathway_class": ""}]
    assert refused["errors"] == [
        "ath00010: [UpstreamUnavailableError] KEGG /get/path:ath00010 answered 200 twice "
        f"without a readable result (not a /get pathway record: {body[:80]!r}); "
        "this is not a count of zero"
    ]
    assert read["pathways"] == [{"id": "ath00010", "name": "Glycolysis", "pathway_class": ""}]
    assert read["errors"] == []


async def test_a_pathway_record_after_a_blank_line_is_read(httpx_mock: HTTPXMock) -> None:
    """The shape reads past leading blank lines as ``_list_shape`` does and the
    parser can: it refused such a record as an outage (#340 review)."""
    httpx_mock.add_response(url=_LINK, text="ath:AT1G01010\tpath:ath00010\n")
    httpx_mock.add_response(url=_GET10, text="\n" + _record("ath00010", "NAME        Glycolysis\n"))
    async with httpx.AsyncClient() as client:
        read = await kegg.lookup_pathways(client, "AT1G01010", organism="arabidopsis_thaliana")
    assert read["pathways"] == [{"id": "ath00010", "name": "Glycolysis", "pathway_class": ""}]
    assert read["errors"] == []


async def test_an_empty_200_is_an_outage_and_only_the_404_is_kegg_s_miss(
    httpx_mock: HTTPXMock,
) -> None:
    """KEGG's miss is a 404 with an empty body (live, 2026-12-07: path:ath99999).
    An empty 200 was read as that miss, NotFound, with nothing asked again."""
    httpx_mock.add_response(url=_LINK, text="ath:AT1G01010\tpath:ath00010\n")
    for _ in range(2):
        httpx_mock.add_response(url=_GET10, text="")
    httpx_mock.add_response(url=_GET10, status_code=404, text="")
    async with httpx.AsyncClient() as client:
        empty = await kegg.lookup_pathways(client, "AT1G01010", organism="arabidopsis_thaliana")
        # Positive control: the 404 that follows is still KEGG's miss.
        missing = await kegg.lookup_pathways(client, "AT1G01010", organism="arabidopsis_thaliana")
    assert empty["errors"] == [
        "ath00010: [UpstreamUnavailableError] KEGG /get/path:ath00010 answered 200 twice "
        "without a readable result (an empty 200; KEGG's miss is a 404); "
        "this is not a count of zero"
    ]
    assert missing["errors"] == ["ath00010: [NotFoundError] empty record from /get/path"]


# ---------- the bridge names its hop once, not the error tag twice (#335) ----------


async def test_a_bridge_error_carries_one_tag(httpx_mock: HTTPXMock) -> None:
    httpx_mock.add_response(
        url=_XREFS, json=[{"dbname": "ArrayExpress", "primary_id": "x", "display_id": "x"}]
    )
    httpx_mock.add_response(
        url="https://rest.ensembl.org/xrefs/id/Os01g0101200?species=oryza_sativa",
        status_code=503,
        is_reusable=True,
    )
    httpx_mock.add_response(url=_LINK, text="ath:AT1G01010\tpath:ath00010\n")
    httpx_mock.add_response(url=_GET10, text=_record("ath00010", "NAME        Glycolysis\n"))
    async with httpx.AsyncClient() as client:
        with pytest.raises(NotFoundError) as missing:
            await kegg.lookup_pathways(client, "Os01g0100100", organism="oryza_sativa")
        with pytest.raises(UpstreamUnavailableError) as down:
            await kegg.lookup_pathways(client, "Os01g0101200", organism="oryza_sativa")
        ok = await kegg.lookup_pathways(client, "AT1G01010", organism="arabidopsis_thaliana")
    assert str(missing.value) == (
        "[NotFoundError] KEGG bridge (Ensembl Plants /xrefs): KEGG: no Entrez Gene ID for "
        "Os01g0100100 (oryza_sativa) — Ensembl Plants /xrefs returned 1 cross-ref, none from "
        "EntrezGene"
    )
    assert str(down.value) == (
        "[UpstreamUnavailableError] KEGG bridge (Ensembl Plants /xrefs): Ensembl Plants "
        "/xrefs/id/Os01g0101200 exhausted 3 retries (last HTTP 503)"
    )
    assert down.value.status == 503
    assert [p["name"] for p in ok["pathways"]] == ["Glycolysis"]


def test_a_link_pair_splits_on_its_tab_only() -> None:
    """The gene column is ``[^\\t]+`` in ``_LINK_LINE``, so a bridged id with a
    space passes the shape and must still be read as one column."""
    body = "osa:4326 813\tpath:osa00010\nosa:4326 813\tpath:osa00020\n"
    assert kegg._link_shape(body) == body
    assert kegg._parse_link_pathway(body, "osa:4326 813") == ["osa00010", "osa00020"]
    # Positive control: an id without a space reads the same way.
    plain = "osa:4326813\tpath:osa00010\n"
    assert kegg._parse_link_pathway(plain, "osa:4326813") == ["osa00010"]


@pytest.mark.asyncio
async def test_an_entrez_id_that_is_not_an_entrez_id_is_never_spliced(
    httpx_mock: HTTPXMock,
) -> None:
    # Spliced into ``/link/pathway/osa:<id>``, ``4326813/../x`` asked another
    # KEGG path (#96).
    httpx_mock.add_response(
        url="https://rest.ensembl.org/xrefs/id/Os01g0100100?species=oryza_sativa",
        json=[{"dbname": "EntrezGene", "primary_id": "4326813/../x"}],
    )
    async with httpx.AsyncClient() as client:
        with pytest.raises(UpstreamUnavailableError) as e:
            await kegg.lookup_pathways(client, "Os01g0100100", organism="oryza_sativa")
    assert str(e.value) == (
        "[UpstreamUnavailableError] KEGG bridge (Ensembl Plants /xrefs): EntrezGene id"
        " '4326813/../x' for Os01g0100100 is not an Entrez id"
    )
    assert len(httpx_mock.get_requests()) == 1  # KEGG never asked
    # Positive control: a numeric id is the one the bridge hands KEGG.
    httpx_mock.add_response(
        url="https://rest.ensembl.org/xrefs/id/Os01g0100200?species=oryza_sativa",
        json=[{"dbname": "EntrezGene", "primary_id": "4326814"}],
    )
    async with httpx.AsyncClient() as client:
        got = await kegg._resolve_locus_to_entrez_id(
            client, "Os01g0100200", organism="oryza_sativa"
        )
    assert got == "4326814"
