"""Edges of the PlantCyc traversal that surviving mutants showed no test read (#96).

URLs, the BioVelo query and messages are literals: a test that rebuilds them
from the module's own constants cannot fail when those change.
"""

from __future__ import annotations

import httpx
import pytest
from pytest_httpx import HTTPXMock

from plant_genomics_mcp import _http, plantcyc
from plant_genomics_mcp.errors import NotFoundError, PlantGenomicsError, UpstreamUnavailableError
from tests.test_plantcyc import _FRAMES, _RESOLVE, _install_router

_FULL = {
    "locus": "AT3G51240",
    "organism": "arabidopsis_thaliana",
    "orgid": "ARA",
    "found": True,
    "gene_frame": "AT3G51240",
    "gene_common_name": "F3H",
    "enzymes": ["AT3G51240-MONOMER"],
    "reactions": [{"id": "RXN-1", "name": "naringenin 3-dioxygenase"}],
    "pathways": [{"id": "PWY-1", "name": "flavonoid biosynthesis"}],
    "reaction_count": 1,
    "pathway_count": 1,
}


@pytest.fixture
def _no_retry_wait(monkeypatch: pytest.MonkeyPatch) -> None:
    async def _instant(_s: float) -> None:
        return None

    monkeypatch.setattr(_http.asyncio, "sleep", _instant)


async def test_every_hop_asks_for_xml_by_get_at_its_own_url(httpx_mock: HTTPXMock) -> None:
    _install_router(httpx_mock)
    async with httpx.AsyncClient() as client:
        result = await plantcyc.lookup_locus(client, "AT3G51240", "arabidopsis")
    assert result == _FULL
    sent = httpx_mock.get_requests()
    assert [str(q.url) for q in sent[1:]] == [
        "https://pmn.plantcyc.org/getxml?ARA:AT3G51240",
        "https://pmn.plantcyc.org/getxml?ARA:AT3G51240-MONOMER",
        "https://pmn.plantcyc.org/getxml?ARA:RXN-1",
        "https://pmn.plantcyc.org/getxml?ARA:PWY-1",
    ]
    assert str(sent[0].url).split("?")[0] == "https://pmn.plantcyc.org/ARA/xmlquery"
    assert dict(sent[0].url.params) == {"query": '[x:x<-ara^^genes,x^accession-1="AT3G51240"]'}
    for q in sent:
        assert q.method == "GET"
        assert q.headers["accept"] == "application/xml"
        assert q.extensions["timeout"]["read"] == 30.0


async def test_a_second_lookup_reads_every_frame_from_the_cache(httpx_mock: HTTPXMock) -> None:
    """The xmlquery is asked again; the four getxml frames are not."""
    _install_router(httpx_mock)
    async with httpx.AsyncClient() as client:
        first = await plantcyc.lookup_locus(client, "AT3G51240", "arabidopsis")
        second = await plantcyc.lookup_locus(client, "AT3G51240", "arabidopsis")
    assert first == second == _FULL
    paths = [q.url.path for q in httpx_mock.get_requests()]
    assert paths.count("/ARA/xmlquery") == 2
    assert paths.count("/getxml") == 4


@pytest.mark.parametrize(
    ("down", "prefix"),
    [
        ("xmlquery", "[UpstreamUnavailableError] PlantCyc xmlquery ARA "),
        ("getxml", "[UpstreamUnavailableError] PlantCyc getxml ARA:AT3G51240 "),
    ],
)
async def test_an_outage_names_the_endpoint_and_frame(
    httpx_mock: HTTPXMock, _no_retry_wait: None, down: str, prefix: str
) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/xmlquery"):
            return httpx.Response(500 if down == "xmlquery" else 200, text=_RESOLVE)
        frame = request.url.query.decode().split(":", 1)[1]
        if down == "getxml" and frame == "AT3G51240":
            return httpx.Response(500, text="down")
        return httpx.Response(200, text=_FRAMES[frame])

    httpx_mock.add_callback(handler, is_reusable=True)
    async with httpx.AsyncClient() as client:
        with pytest.raises(UpstreamUnavailableError) as err:
            await plantcyc.lookup_locus(client, "AT3G51240", "arabidopsis")
        assert str(err.value).startswith(prefix), str(err.value)
        httpx_mock.reset()
        _install_router(httpx_mock)
        assert await plantcyc.lookup_locus(client, "AT3G51240", "arabidopsis") == _FULL


@pytest.mark.parametrize(
    ("bad", "prefix"),
    [
        ("xmlquery", "PlantCyc xmlquery ARA returned unparseable XML: "),
        ("getxml", "PlantCyc getxml ARA:AT3G51240 returned unparseable XML: "),
    ],
)
async def test_unparseable_xml_names_the_endpoint_that_sent_it(
    httpx_mock: HTTPXMock, bad: str, prefix: str
) -> None:
    frames = dict(_FRAMES)
    resolve = _RESOLVE
    if bad == "xmlquery":
        resolve = "<<not xml>>"
    else:
        frames["AT3G51240"] = "<<not xml>>"
    _install_router(httpx_mock, resolve=resolve, frames=frames)
    async with httpx.AsyncClient() as client:
        with pytest.raises(PlantGenomicsError) as err:
            await plantcyc.lookup_locus(client, "AT3G51240", "arabidopsis")
        assert str(err.value).startswith(prefix), str(err.value)
        httpx_mock.reset()
        _install_router(httpx_mock)
        assert await plantcyc.lookup_locus(client, "AT3G51240", "arabidopsis") == _FULL


async def test_a_locus_with_no_gene_frame_reports_zero_of_everything(httpx_mock: HTTPXMock) -> None:
    _install_router(
        httpx_mock,
        resolve="<ptools-xml><metadata><num_results>0</num_results></metadata></ptools-xml>",
    )
    async with httpx.AsyncClient() as client:
        result = await plantcyc.lookup_locus(client, "AT1G01010", "arabidopsis")
    assert result == {
        "locus": "AT1G01010",
        "organism": "arabidopsis_thaliana",
        "orgid": "ARA",
        "found": False,
        "gene_frame": None,
        "gene_common_name": None,
        "enzymes": [],
        "reactions": [],
        "pathways": [],
        "reaction_count": 0,
        "pathway_count": 0,
    }


async def test_a_gene_frame_without_a_gene_element_has_no_common_name(
    httpx_mock: HTTPXMock,
) -> None:
    _install_router(httpx_mock, frames={"AT3G51240": "<ptools-xml></ptools-xml>"})
    async with httpx.AsyncClient() as client:
        result = await plantcyc.lookup_locus(client, "AT3G51240", "arabidopsis")
    assert (result["found"], result["gene_common_name"], result["enzymes"]) == (True, None, [])


async def test_an_invalid_locus_is_refused_in_plantcycs_name(httpx_mock: HTTPXMock) -> None:
    async with httpx.AsyncClient() as client:
        with pytest.raises(NotFoundError) as err:
            await plantcyc.lookup_locus(client, "AT1G01010; DROP", "arabidopsis")
        assert httpx_mock.get_requests() == []
        _install_router(httpx_mock)
        assert await plantcyc.lookup_locus(client, "AT3G51240", "arabidopsis") == _FULL
    assert str(err.value) == (
        "[NotFoundError] PlantCyc: invalid locus 'AT1G01010; DROP' (must match ^[A-Za-z0-9._-]+\\Z)"
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("frame", ["RXN-1#x", "RXN-1?y", "..", "PWY 1"])
async def test_a_frame_plantcyc_named_that_is_not_a_frame_id_is_never_asked_for(
    httpx_mock: HTTPXMock, frame: str
) -> None:
    # Spliced raw into ``getxml?ARA:<frame>``, a ``#`` cut the request short
    # and its answer was stored under the uncut frame (#96).
    async with httpx.AsyncClient() as client:
        with pytest.raises(UpstreamUnavailableError) as e:
            await plantcyc._getxml(client, "ARA", frame)
    assert (
        str(e.value) == f"[UpstreamUnavailableError] PlantCyc named frame {frame!r}, not a frame id"
    )
    assert httpx_mock.get_requests() == []
    # Positive control: a frame id is asked for.
    _install_router(httpx_mock)
    async with httpx.AsyncClient() as client:
        root = await plantcyc._getxml(client, "ARA", "RXN-1")
    assert root.find(".//Reaction") is not None
