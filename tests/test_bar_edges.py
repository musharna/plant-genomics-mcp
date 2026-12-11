"""BAR behavior surviving mutants showed no test observed (#96).

mutmut 3.8.1 over ``plant_genomics_mcp.bar``, re-run locally 2026-12-04: which
/gaia row gives the gene id, the world-eFP ecotype fields, AIV rows that are
not objects, the thalemine row-length edge and BAR's own error text could each
change with every test green.
"""

from __future__ import annotations

import copy
from typing import Any

import httpx
import pytest
from pytest_httpx import HTTPXMock

from plant_genomics_mcp import __version__, _http, bar
from plant_genomics_mcp.errors import (
    NotFoundError,
    OrganismNotSupported,
    UpstreamUnavailableError,
)
from tests.test_bar import _AIV_ARABIDOPSIS_OK, _AIV_RICE_OK, _EFP_OK, _GAIA_OK, _THALEMINE_OK


def _deep(value: Any) -> Any:
    """A deep copy typed for indexing: the fixtures are inferred as ``object``."""
    return copy.deepcopy(value)


_THALEMINE_ROW: list[Any] = _deep(_THALEMINE_OK)["results"][0]
_API = "https://bar.utoronto.ca/api"
_GI = f"{_API}/thalemine/gene_information/AT1G01010"
_GAIA = f"{_API}/gaia/aliases/AT1G01010"
_EFP = f"{_API}/microarray_gene_expression/world_efp/arabidopsis/AT1G01010"
_AIV_AT = f"{_API}/interactions/get_paper_by_agi/AT1G01010"
_AIV_OS = f"{_API}/interactions/rice/LOC_Os01g01080"


# ---------- _aliases: which /gaia row speaks for the locus ----------


def _row(locus: str, geneid: str | None, *aliases: str) -> dict:
    return {
        "species": "Arabidopsis_thaliana",
        "locus": locus,
        "geneid": geneid,
        "aliases": list(aliases),
    }


def test_the_row_for_the_locus_wins_over_an_earlier_row_with_a_gene_id() -> None:
    rows = [_row("AT1G01020", "111", "OTHER"), _row("at1g01010", "839580", "NAC001")]
    assert bar._aliases(rows, "AT1G01010") == ("839580", ["NAC001"])


def test_without_the_locus_the_first_row_with_a_gene_id_is_read() -> None:
    rows = [_row("AT1G01020", None, "NONE"), _row("AT1G01030", "222", "SECOND")]
    assert bar._aliases(rows, "AT1G01010") == ("222", ["SECOND"])


def test_without_any_gene_id_the_first_row_gives_its_aliases() -> None:
    rows = [_row("AT1G01020", None, "FIRST"), _row("AT1G01030", None, "SECOND")]
    assert bar._aliases(rows, "AT1G01010") == (None, ["FIRST"])
    assert bar._aliases([], "AT1G01010") == (None, [])


# ---------- world eFP ----------


def test_an_ecotype_name_is_the_text_before_the_first_break() -> None:
    assert bar._strip_html_break("Bay-0 (CS6608) from Bayreuth<br>E11/N50<br>~300m") == (
        "Bay-0 (CS6608) from Bayreuth"
    )
    assert bar._strip_html_break("  C24 (CS906)  ") == "C24 (CS906)"


def test_an_ecotype_reads_every_field_and_takes_its_code_from_the_key() -> None:
    entry = _deep(_EFP_OK)["data"]["111"]
    del entry["code"]
    eco = bar._ecotype("111", entry)
    assert eco["code"] == "111"
    assert eco["name"] == "Bay-0 (CS6608) from Bayreuth, Germany"
    assert eco["ctrl_samples"] == ["ATGE_113_A", "ATGE_113_C", "ATGE_113_D"]
    assert eco["source"] == entry["source"]
    assert eco["mean"] == pytest.approx((6.9 + 6.55 + 10.0) / 3)
    assert bar._ecotype("112", {"values": {}})["mean"] is None


@pytest.mark.asyncio
async def test_efp_without_probeset_or_codes_still_answers(httpx_mock: HTTPXMock) -> None:
    body = _deep(_EFP_OK)
    for entry in body["data"].values():
        del entry["probeset"], entry["code"]
    httpx_mock.add_response(url=_EFP, json=body)
    async with httpx.AsyncClient() as client:
        out = await bar.efp_expression(client, "AT1G01010")
    assert out["probeset"] is None
    assert [e["code"] for e in out["ecotypes"]] == ["111", "112"]


@pytest.mark.asyncio
async def test_efp_success_with_no_ecotypes_is_not_found(httpx_mock: HTTPXMock) -> None:
    httpx_mock.add_response(url=_EFP, json={"wasSuccessful": True, "data": {}})
    async with httpx.AsyncClient() as client:
        with pytest.raises(NotFoundError, match="wasSuccessful but empty data"):
            await bar.efp_expression(client, "AT1G01010")
    # Positive control: the same path with ecotypes answers.
    bar._CACHE.clear()
    httpx_mock.add_response(url=_EFP, json=_EFP_OK)
    async with httpx.AsyncClient() as client:
        assert (await bar.efp_expression(client, "AT1G01010"))["ecotype_count"] == 2


# ---------- gene_summary ----------


@pytest.mark.asyncio
async def test_bars_own_miss_is_named_in_the_not_found(httpx_mock: HTTPXMock) -> None:
    httpx_mock.add_response(url=_GI, json={"wasSuccessful": False, "error": "Invalid gene id"})
    httpx_mock.add_response(url=_GAIA, json=_GAIA_OK)
    async with httpx.AsyncClient() as client:
        with pytest.raises(NotFoundError, match=r"gene_information/AT1G01010: Invalid gene id$"):
            await bar.gene_summary(client, "AT1G01010")
    bar._CACHE.clear()
    httpx_mock.add_response(url=_GI, json=_THALEMINE_OK)
    httpx_mock.add_response(url=_GAIA, json=_GAIA_OK)
    async with httpx.AsyncClient() as client:
        assert (await bar.gene_summary(client, "AT1G01010"))["symbol"] == "NAC001"


@pytest.mark.asyncio
async def test_a_row_one_column_short_is_malformed(httpx_mock: HTTPXMock) -> None:
    """Nine columns are read (indices 0-8); a row of eight passed the length
    check under ``<`` and raised a raw ``IndexError``."""
    short = {**_THALEMINE_OK, "results": [_THALEMINE_ROW[:8]]}
    httpx_mock.add_response(url=_GI, json=short)
    httpx_mock.add_response(url=_GAIA, json=_GAIA_OK)
    async with httpx.AsyncClient() as client:
        with pytest.raises(UpstreamUnavailableError, match=r"malformed row \(list of len 8\)"):
            await bar.gene_summary(client, "AT1G01010")
    # A row that has no length is named as such, not a raw TypeError.
    bar._CACHE.clear()
    httpx_mock.add_response(url=_GI, json={**_THALEMINE_OK, "results": [5]})
    httpx_mock.add_response(url=_GAIA, json=_GAIA_OK)
    async with httpx.AsyncClient() as client:
        with pytest.raises(UpstreamUnavailableError, match=r"malformed row \(int of len \?\)"):
            await bar.gene_summary(client, "AT1G01010")
    # Positive control: nine columns, the last read, and no synonyms is [].
    bar._CACHE.clear()
    row = list(_THALEMINE_ROW)
    row[5] = ""
    httpx_mock.add_response(url=_GI, json={**_THALEMINE_OK, "results": [row]})
    httpx_mock.add_response(url=_GAIA, json=_GAIA_OK)
    async with httpx.AsyncClient() as client:
        out = await bar.gene_summary(client, "AT1G01010")
    assert out["tair_short_description"] == row[8]
    assert out["synonyms"] == []


@pytest.mark.asyncio
@pytest.mark.parametrize("call", ["gene_summary", "efp_expression", "aiv_interactions"])
async def test_an_invalid_locus_is_refused_in_bars_name(httpx_mock: HTTPXMock, call: str) -> None:
    async with httpx.AsyncClient() as client:
        with pytest.raises(NotFoundError, match=r"^\[NotFoundError\] BAR: invalid locus"):
            await getattr(bar, call)(client, "AT1G01010<script>")
    assert httpx_mock.get_requests() == []
    # Positive control: the valid locus is sent.
    bodies = {
        "gene_summary": [(_GI, _THALEMINE_OK), (_GAIA, _GAIA_OK)],
        "efp_expression": [(_EFP, _EFP_OK)],
        "aiv_interactions": [(_AIV_AT, _AIV_ARABIDOPSIS_OK)],
    }[call]
    for url, body in bodies:
        httpx_mock.add_response(url=url, json=body)
    async with httpx.AsyncClient() as client:
        assert (await getattr(bar, call)(client, "AT1G01010"))["locus"] == "AT1G01010"


# ---------- AIV ----------


@pytest.mark.asyncio
async def test_arabidopsis_aiv_skips_a_non_object_row_and_reads_the_rest(
    httpx_mock: HTTPXMock,
) -> None:
    body = _deep(_AIV_ARABIDOPSIS_OK)
    body["data"][1]["tags"] = ["not", "a", "string"]
    body["data"].insert(0, "not-an-object")
    httpx_mock.add_response(url=_AIV_AT, json=body)
    async with httpx.AsyncClient() as client:
        out = await bar.aiv_interactions(client, "AT1G01010")
    first, second = out["papers"]
    assert out["count"] == 2
    assert first["source_id"] == 20
    assert first["comments"] == "Used enhanced yeast one-hybrid (Y1H)..."
    assert first["cyjs_layout"] == '{"name": "breadthfirst", "animate" : "true"}'
    assert first["tags"] == ["auxin:Misc", "cytokinin:Misc", "ESR1:Gene", "HSFB1:Gene", "PLT3:Gene"]
    assert second["tags"] == []


@pytest.mark.asyncio
async def test_rice_aiv_skips_a_non_object_row_and_names_the_other_side(
    httpx_mock: HTTPXMock,
) -> None:
    body = _deep(_AIV_RICE_OK)
    # The queried locus as protein_2: the partner is protein_1.
    body["data"][1]["protein_1"], body["data"][1]["protein_2"] = "LOC_Os08g39140", "LOC_Os01g01080"
    body["data"].insert(0, 7)
    httpx_mock.add_response(url=_AIV_OS, json=body)
    async with httpx.AsyncClient() as client:
        out = await bar.aiv_interactions(client, "LOC_Os01g01080", organism="oryza_sativa")
    assert [p["partner_locus"] for p in out["partners"]] == ["LOC_Os01g52560", "LOC_Os08g39140"]


@pytest.mark.asyncio
async def test_an_unsupported_organism_is_named(httpx_mock: HTTPXMock) -> None:
    async with httpx.AsyncClient() as client:
        with pytest.raises(OrganismNotSupported, match=r"'bar_aiv' has no ID for 'zea_mays'"):
            await bar.aiv_interactions(client, "GRMZM2G123456", organism="zea_mays")
    assert httpx_mock.get_requests() == []
    httpx_mock.add_response(url=_AIV_AT, json=_AIV_ARABIDOPSIS_OK)
    async with httpx.AsyncClient() as client:
        assert (await bar.aiv_interactions(client, "AT1G01010"))["count"] == 2


@pytest.mark.asyncio
async def test_a_failure_with_a_payload_is_still_not_a_miss(
    httpx_mock: HTTPXMock, monkeypatch: pytest.MonkeyPatch
) -> None:
    """``wasSuccessful: false`` with another error and a ``data`` list was read
    as a success under ``ok is True or isinstance(...)``, then as not found."""

    async def _no_sleep(_s: float) -> None:
        return None

    monkeypatch.setattr(_http.asyncio, "sleep", _no_sleep)
    failed = {"wasSuccessful": False, "error": "Service temporarily unavailable", "data": []}
    httpx_mock.add_response(url=_AIV_AT, json=failed, is_reusable=True)
    async with httpx.AsyncClient() as client:
        with pytest.raises(UpstreamUnavailableError, match="Service temporarily unavailable"):
            await bar.aiv_interactions(client, "AT1G01010")
    httpx_mock.reset()
    httpx_mock.add_response(url=_AIV_AT, json=_AIV_ARABIDOPSIS_OK)
    async with httpx.AsyncClient() as client:
        assert (await bar.aiv_interactions(client, "AT1G01010"))["count"] == 2


# ---------- surviving mutants, round 2 (#96) ----------


def test_a_row_without_a_locus_never_matches_the_locus() -> None:
    """A row with no ``locus`` is compared as "", which no locus equals; a
    stand-in text there matched the locus of that same spelling."""
    no_locus = {"species": "Arabidopsis_thaliana", "geneid": "111", "aliases": ["NOLOCUS"]}
    rows = [no_locus, _row("XXXX", "222", "NAMED")]
    assert bar._aliases(rows, "XXXX") == ("222", ["NAMED"])
    assert bar._aliases(rows, "xxxx") == ("222", ["NAMED"])
    # Positive control: without a row for the locus, the first with a gene id is read.
    assert bar._aliases(rows, "AT1G01010") == ("111", ["NOLOCUS"])


@pytest.mark.asyncio
async def test_an_ecotype_states_its_own_code_and_no_id_is_an_empty_name(
    httpx_mock: HTTPXMock,
) -> None:
    body = _deep(_EFP_OK)
    body["data"]["111"]["code"] = "CS6608"
    del body["data"]["112"]["id"]
    httpx_mock.add_response(url=_EFP, json=body)
    async with httpx.AsyncClient() as client:
        out = await bar.efp_expression(client, "AT1G01010")
    bay, c24 = out["ecotypes"]
    assert bay["code"] == "CS6608"
    assert bay["name"] == "Bay-0 (CS6608) from Bayreuth, Germany"
    assert c24["code"] == "112"
    assert c24["name"] == ""


@pytest.mark.asyncio
async def test_an_ecotype_that_is_not_an_object_is_named_with_its_code_and_type(
    httpx_mock: HTTPXMock,
) -> None:
    body = _deep(_EFP_OK)
    body["data"]["112"] = ["ATGE_112_A"]
    httpx_mock.add_response(url=_EFP, json=body, is_reusable=True)
    async with httpx.AsyncClient() as client:
        with pytest.raises(UpstreamUnavailableError) as refused:
            await bar.efp_expression(client, "AT1G01010")
    assert str(refused.value) == (
        "[UpstreamUnavailableError] BAR /microarray_gene_expression/world_efp/arabidopsis/"
        "AT1G01010 answered 200 twice without a readable result (ecotype '112' is list, "
        "not an object); this is not a count of zero"
    )
    # Positive control: every ecotype an object answers.
    httpx_mock.reset()
    httpx_mock.add_response(url=_EFP, json=_EFP_OK)
    async with httpx.AsyncClient() as client:
        assert (await bar.efp_expression(client, "AT1G01010"))["ecotype_count"] == 2


@pytest.mark.asyncio
async def test_an_ecotype_id_that_is_not_text_fails_on_strip(httpx_mock: HTTPXMock) -> None:
    """An id without "<br>" is only stripped; reading it as split would name
    the wrong method in the error the caller sees."""
    body = _deep(_EFP_OK)
    body["data"]["112"]["id"] = ["C24 (CS906)"]
    httpx_mock.add_response(url=_EFP, json=body, is_reusable=True)
    async with httpx.AsyncClient() as client:
        with pytest.raises(UpstreamUnavailableError) as refused:
            await bar.efp_expression(client, "AT1G01010")
    assert str(refused.value) == (
        "[UpstreamUnavailableError] BAR /microarray_gene_expression/world_efp/arabidopsis/"
        "AT1G01010 answered 200 twice without a readable result (AttributeError: 'list' "
        "object has no attribute 'strip'); this is not a count of zero"
    )
    # Positive control: a text id answers, stripped.
    httpx_mock.reset()
    body["data"]["112"]["id"] = "  C24 (CS906)  "
    httpx_mock.add_response(url=_EFP, json=body)
    async with httpx.AsyncClient() as client:
        out = await bar.efp_expression(client, "AT1G01010")
    assert out["ecotypes"][1]["name"] == "C24 (CS906)"


@pytest.mark.asyncio
async def test_a_404_with_bars_miss_envelope_is_not_found_at_once(
    httpx_mock: HTTPXMock, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def _no_sleep(_s: float) -> None:
        return None

    monkeypatch.setattr(_http.asyncio, "sleep", _no_sleep)
    miss = '{"wasSuccessful": false, "error": "There are no data found for the given gene"}'
    httpx_mock.add_response(url=_EFP, status_code=404, text=miss)
    async with httpx.AsyncClient() as client:
        with pytest.raises(NotFoundError) as missed:
            await bar.efp_expression(client, "AT1G01010")
    assert str(missed.value) == (
        "[NotFoundError] BAR /microarray_gene_expression/world_efp/arabidopsis/AT1G01010 "
        '→ HTTP 404 (not found): {"wasSuccessful": false, "error": '
        '"There are no data found for the given gene"}'
    )
    assert len(httpx_mock.get_requests()) == 1
    # Positive control: the same request answered 200 is read.
    httpx_mock.reset()
    httpx_mock.add_response(url=_EFP, json=_EFP_OK)
    async with httpx.AsyncClient() as client:
        assert (await bar.efp_expression(client, "AT1G01010"))["ecotype_count"] == 2


@pytest.mark.asyncio
async def test_the_request_names_this_server_as_its_user_agent(httpx_mock: HTTPXMock) -> None:
    httpx_mock.add_response(url=_EFP, json=_EFP_OK)
    async with httpx.AsyncClient() as client:
        await bar.efp_expression(client, "AT1G01010")
    (req,) = httpx_mock.get_requests()
    assert req.method == "GET"
    assert req.headers["User-Agent"] == f"plant-genomics-mcp/{__version__}"
    assert req.headers["Accept"] == "application/json"


@pytest.mark.asyncio
async def test_a_failed_envelope_is_quoted_to_120_chars(httpx_mock: HTTPXMock) -> None:
    # str(env) opens with the 35 chars "{'wasSuccessful': False, 'error': '",
    # so [:120] ends on the last "x" and one more char would show the "y".
    failed = {"wasSuccessful": False, "error": "x" * 85 + "yz"}
    httpx_mock.add_response(url=_AIV_AT, json=failed, is_reusable=True)
    async with httpx.AsyncClient() as client:
        with pytest.raises(UpstreamUnavailableError) as refused:
            await bar.aiv_interactions(client, "AT1G01010")
    assert str(refused.value) == (
        "[UpstreamUnavailableError] BAR /interactions/get_paper_by_agi/AT1G01010 answered "
        "200 twice without a readable result (no wasSuccessful with 'data' or a miss "
        "'error' in {'wasSuccessful': False, 'error': '" + "x" * 85 + "); "
        "this is not a count of zero"
    )
    # Positive control: a successful envelope answers.
    httpx_mock.reset()
    httpx_mock.add_response(url=_AIV_AT, json=_AIV_ARABIDOPSIS_OK)
    async with httpx.AsyncClient() as client:
        assert (await bar.aiv_interactions(client, "AT1G01010"))["count"] == 2


@pytest.mark.asyncio
async def test_a_paper_with_no_tags_has_none(httpx_mock: HTTPXMock) -> None:
    body = _deep(_AIV_ARABIDOPSIS_OK)
    del body["data"][0]["tags"]
    body["data"].append({**body["data"][1], "tags": ""})
    httpx_mock.add_response(url=_AIV_AT, json=body)
    async with httpx.AsyncClient() as client:
        out = await bar.aiv_interactions(client, "AT1G01010")
    assert [p["tags"] for p in out["papers"]] == [[], ["ABA:Misc", "stress:Condition"], []]
