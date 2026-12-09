"""uniprot.accession_loci: UniProt accessions -> gene loci, for the STRING/ATTED merge."""

from __future__ import annotations

import json
import os
import re

import httpx
import pytest
from pytest_httpx import HTTPXMock

from plant_genomics_mcp import uniprot
from plant_genomics_mcp.errors import InvalidArguments, UpstreamUnavailableError

LIVE = os.environ.get("PLANT_GENOMICS_MCP_LIVE") == "1"
SEARCH = re.compile(r"^https://rest\.uniprot\.org/uniprotkb/search.*")

# Verbatim UniProt answer for accession:Q5MK24 OR accession:Q5VRM7 with the
# member fields (live, 2026-12-03): Arabidopsis carries Araport/TAIR xrefs,
# rice an EnsemblPlants xref whose GeneId is the RAP locus ATTED-II uses.
LIVE_BODY = json.loads(
    r"""{
 "results": [
  {
   "entryType": "UniProtKB reviewed (Swiss-Prot)",
   "primaryAccession": "Q5VRM7",
   "proteinDescription": {
    "recommendedName": {
     "fullName": {
      "evidences": [
       {
        "evidenceCode": "ECO:0000305"
       }
      ],
      "value": "Ent-kaurenoic acid oxidase"
     },
     "shortNames": [
      {
       "evidences": [
        {
         "evidenceCode": "ECO:0000303",
         "source": "PubMed",
         "id": "15075394"
        }
       ],
       "value": "OsKAO"
      }
     ],
     "ecNumbers": [
      {
       "evidences": [
        {
         "evidenceCode": "ECO:0000250",
         "source": "UniProtKB",
         "id": "O23051"
        }
       ],
       "value": "1.14.14.107"
      }
     ]
    },
    "alternativeNames": [
     {
      "fullName": {
       "evidences": [
        {
         "evidenceCode": "ECO:0000305"
        }
       ],
       "value": "Cytochrome P450 88A5"
      }
     },
     {
      "fullName": {
       "evidences": [
        {
         "evidenceCode": "ECO:0000303",
         "source": "PubMed",
         "id": "18083909"
        }
       ],
       "value": "Protein REDUCED POLLEN ELONGATION 1"
      }
     }
    ]
   },
   "genes": [
    {
     "geneName": {
      "evidences": [
       {
        "evidenceCode": "ECO:0000312",
        "source": "EMBL",
        "id": "ABY49048.1"
       }
      ],
      "value": "KAO"
     },
     "orderedLocusNames": [
      {
       "evidences": [
        {
         "evidenceCode": "ECO:0000312",
         "source": "EMBL",
         "id": "BAF18493.1"
        }
       ],
       "value": "Os06g0110000"
      },
      {
       "evidences": [
        {
         "evidenceCode": "ECO:0000305"
        }
       ],
       "value": "LOC_Os06g02019"
      }
     ]
    }
   ],
   "uniProtKBCrossReferences": [
    {
     "database": "EnsemblPlants",
     "id": "Os06t0110000-01",
     "properties": [
      {
       "key": "ProteinId",
       "value": "Os06t0110000-01"
      },
      {
       "key": "GeneId",
       "value": "Os06g0110000"
      }
     ]
    }
   ],
   "extraAttributes": {
    "uniParcId": "UPI0000457C4D"
   }
  },
  {
   "entryType": "UniProtKB reviewed (Swiss-Prot)",
   "primaryAccession": "Q5MK24",
   "proteinDescription": {
    "recommendedName": {
     "fullName": {
      "evidences": [
       {
        "evidenceCode": "ECO:0000303",
        "source": "PubMed",
        "id": "16725371"
       }
      ],
      "value": "Protein ARV 1"
     },
     "shortNames": [
      {
       "evidences": [
        {
         "evidenceCode": "ECO:0000303",
         "source": "PubMed",
         "id": "16725371"
        }
       ],
       "value": "AtArv1p"
      }
     ]
    }
   },
   "genes": [
    {
     "geneName": {
      "evidences": [
       {
        "evidenceCode": "ECO:0000303",
        "source": "PubMed",
        "id": "16725371"
       }
      ],
      "value": "ARV1"
     },
     "orderedLocusNames": [
      {
       "evidences": [
        {
         "evidenceCode": "ECO:0000312",
         "source": "Araport",
         "id": "AT1G01020"
        }
       ],
       "value": "At1g01020"
      }
     ]
    }
   ],
   "uniProtKBCrossReferences": [
    {
     "database": "Araport",
     "id": "AT1G01020",
     "properties": [
      {
       "key": "Description",
       "value": "-"
      }
     ]
    },
    {
     "database": "TAIR",
     "id": "AT1G01020",
     "properties": [
      {
       "key": "GeneName",
       "value": "ARV1"
      }
     ]
    }
   ],
   "extraAttributes": {
    "uniParcId": "UPI000049B80B"
   }
  }
 ]
}"""
)


async def _no_sleep(_seconds: float) -> None:
    pass


@pytest.fixture(autouse=True)
def _clear_cache() -> None:
    uniprot._CACHE.clear()


@pytest.mark.asyncio
async def test_accessions_map_to_the_loci_atted_names(httpx_mock: HTTPXMock) -> None:
    httpx_mock.add_response(url=SEARCH, json=LIVE_BODY)
    async with httpx.AsyncClient() as client:
        out = await uniprot.accession_loci(client, ["Q5MK24", "Q5VRM7", "P99999"])
    # P99999 was not in the answer: absent, not an empty list.
    assert out == {"Q5MK24": ["AT1G01020"], "Q5VRM7": ["Os06g0110000"]}
    (req,) = httpx_mock.get_requests()
    assert req.url.params["query"] == "accession:Q5MK24 OR accession:Q5VRM7 OR accession:P99999"


@pytest.mark.asyncio
async def test_more_accessions_than_a_batch_take_one_query_per_batch(
    httpx_mock: HTTPXMock, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(uniprot, "ACCESSION_LOCI_BATCH", 2)
    httpx_mock.add_response(url=SEARCH, json=LIVE_BODY)
    httpx_mock.add_response(url=SEARCH, json={"results": []})
    async with httpx.AsyncClient() as client:
        out = await uniprot.accession_loci(client, ["Q5MK24", "Q5VRM7", "P99999", "Q5MK24"])
    assert sorted(out) == ["Q5MK24", "Q5VRM7"]
    queries = [r.url.params["query"] for r in httpx_mock.get_requests()]
    # Duplicates are asked for once.
    assert queries == ["accession:Q5MK24 OR accession:Q5VRM7", "accession:P99999"]


@pytest.mark.asyncio
async def test_a_hit_for_an_accession_its_batch_did_not_ask_for_is_not_an_answer(
    httpx_mock: HTTPXMock, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The first batch's answer also carries Q5VRM7, which only the second
    batch asks for, and the second batch's answer has no Q5VRM7: it is absent,
    not filled in from the first batch."""
    monkeypatch.setattr(uniprot, "ACCESSION_LOCI_BATCH", 1)
    httpx_mock.add_response(url=SEARCH, json=LIVE_BODY)
    httpx_mock.add_response(url=SEARCH, json={"results": []})
    async with httpx.AsyncClient() as client:
        out = await uniprot.accession_loci(client, ["Q5MK24", "Q5VRM7"])
    # Positive control: the asked-for hit in the same answer is read.
    assert out == {"Q5MK24": ["AT1G01020"]}


@pytest.mark.asyncio
async def test_a_value_that_is_not_an_accession_is_refused_unsent(httpx_mock: HTTPXMock) -> None:
    async with httpx.AsyncClient() as client:
        with pytest.raises(InvalidArguments, match="not a UniProt accession"):
            await uniprot.accession_loci(client, ["Q5MK24", "Q5MK24) OR (reviewed:true"])
    assert httpx_mock.get_requests() == []
    # Positive control: a clean list is sent.
    httpx_mock.add_response(url=SEARCH, json=LIVE_BODY)
    async with httpx.AsyncClient() as client:
        assert (await uniprot.accession_loci(client, ["Q5MK24"]))["Q5MK24"] == ["AT1G01020"]


@pytest.mark.asyncio
async def test_a_versioned_accession_is_asked_bare_and_answered_as_passed(
    httpx_mock: HTTPXMock,
) -> None:
    """#301 review: UniProt answers the bare primaryAccession, so Q5MK24.2
    never matched and came back absent, like an unknown accession."""
    httpx_mock.add_response(url=SEARCH, json=LIVE_BODY)
    async with httpx.AsyncClient() as client:
        out = await uniprot.accession_loci(client, ["Q5MK24.2", "Q5VRM7"])
    assert out == {"Q5MK24.2": ["AT1G01020"], "Q5VRM7": ["Os06g0110000"]}
    (req,) = httpx_mock.get_requests()
    assert req.url.params["query"] == "accession:Q5MK24 OR accession:Q5VRM7"


@pytest.mark.asyncio
async def test_an_answer_that_is_not_json_names_the_search(httpx_mock: HTTPXMock) -> None:
    """The retry layer passes a 200 that is not HTML, so it reaches the JSON
    read, whose error names this search."""
    httpx_mock.add_response(url=SEARCH, text="Service busy")
    async with httpx.AsyncClient() as client:
        with pytest.raises(UpstreamUnavailableError) as err:
            await uniprot.accession_loci(client, ["Q5MK24"])
    assert str(err.value) == (
        "[UpstreamUnavailableError] UniProt search (accession loci) returned non-JSON: Service busy"
    )
    # Positive control: a JSON answer on the same path is read.
    httpx_mock.add_response(url=SEARCH, json=LIVE_BODY)
    async with httpx.AsyncClient() as client:
        assert await uniprot.accession_loci(client, ["Q5MK24"]) == {"Q5MK24": ["AT1G01020"]}


@pytest.mark.asyncio
async def test_an_unreadable_answer_is_an_outage_and_not_stored(httpx_mock: HTTPXMock) -> None:
    httpx_mock.add_response(url=SEARCH, json={"results": "nope"})
    async with httpx.AsyncClient() as client:
        # The service is named exactly: the error text is the wire contract.
        with pytest.raises(
            UpstreamUnavailableError, match=r"(?<!X)UniProt search \(accession loci\)(?!X)"
        ):
            await uniprot.accession_loci(client, ["Q5MK24"])
    httpx_mock.add_response(url=SEARCH, json=LIVE_BODY)
    async with httpx.AsyncClient() as client:
        assert (await uniprot.accession_loci(client, ["Q5MK24"]))["Q5MK24"] == ["AT1G01020"]
    assert len(httpx_mock.get_requests()) == 2  # the bad body was not cached


@pytest.mark.asyncio
async def test_the_request_asks_for_the_member_fields_as_json(httpx_mock: HTTPXMock) -> None:
    """#96 survivors: format, fields, size, the Accept header and the timeout
    could each be dropped or mangled with every test still green."""
    httpx_mock.add_response(url=SEARCH, method="GET", json=LIVE_BODY)
    async with httpx.AsyncClient() as client:
        await uniprot.accession_loci(client, ["Q5MK24", "Q5VRM7", "P99999"])
    (req,) = httpx_mock.get_requests()
    assert req.method == "GET"
    assert dict(req.url.params) == {
        "query": "accession:Q5MK24 OR accession:Q5VRM7 OR accession:P99999",
        "format": "json",
        "fields": (
            "accession,reviewed,gene_primary,gene_oln,protein_name,"
            "xref_ensemblplants,xref_araport,xref_tair"
        ),
        "size": "3",
    }
    assert req.headers["Accept"] == "application/json"
    assert req.extensions["timeout"]["read"] == 30.0


@pytest.mark.asyncio
async def test_a_second_ask_is_answered_from_the_cache(httpx_mock: HTTPXMock) -> None:
    """#96 survivors: skipping the cache read or storing nothing passed."""
    httpx_mock.add_response(url=SEARCH, json=LIVE_BODY)
    async with httpx.AsyncClient() as client:
        first = await uniprot.accession_loci(client, ["Q5MK24", "Q5VRM7"])
        second = await uniprot.accession_loci(client, ["Q5MK24", "Q5VRM7"])
    assert first == second == {"Q5MK24": ["AT1G01020"], "Q5VRM7": ["Os06g0110000"]}
    assert len(httpx_mock.get_requests()) == 1
    # Control: a different list is a different question, asked upstream.
    httpx_mock.add_response(url=SEARCH, json={"results": []})
    async with httpx.AsyncClient() as client:
        assert await uniprot.accession_loci(client, ["P99999"]) == {}
    assert len(httpx_mock.get_requests()) == 2


@pytest.mark.asyncio
async def test_a_hit_for_an_accession_not_asked_for_is_dropped(httpx_mock: HTTPXMock) -> None:
    """UniProt's search can return hits the caller never named; the answer
    holds only the accessions asked for. (The batch check's ``and`` -> ``or``
    mutants are equivalent: the final mapping drops the extra hit too.)"""
    httpx_mock.add_response(url=SEARCH, json=LIVE_BODY)
    async with httpx.AsyncClient() as client:
        out = await uniprot.accession_loci(client, ["Q5MK24"])
    assert out == {"Q5MK24": ["AT1G01020"]}  # Q5VRM7 came back too, unasked


@pytest.mark.asyncio
async def test_an_html_page_in_place_of_json_names_the_service(
    httpx_mock: HTTPXMock, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An HTML page (a maintenance or challenge page) is refused by the retry
    layer before ``json_body`` runs, so this pins the service name in that
    retry-exhaustion message, not ``json_body``'s own (#304 review)."""
    httpx_mock.add_response(
        url=SEARCH,
        text="<html>maintenance</html>",
        headers={"Content-Type": "application/json"},
        is_reusable=True,
    )
    monkeypatch.setattr(uniprot._http.asyncio, "sleep", _no_sleep)
    async with httpx.AsyncClient() as client:
        with pytest.raises(
            UpstreamUnavailableError, match=r"(?<!X)UniProt search \(accession loci\)(?!X)"
        ):
            await uniprot.accession_loci(client, ["Q5MK24"])
    # Positive control: the JSON answer on the same path is read.
    httpx_mock.reset()
    httpx_mock.add_response(url=SEARCH, json=LIVE_BODY)
    async with httpx.AsyncClient() as client:
        assert await uniprot.accession_loci(client, ["Q5MK24"]) == {"Q5MK24": ["AT1G01020"]}


@pytest.mark.skipif(not LIVE, reason="set PLANT_GENOMICS_MCP_LIVE=1 to run")
@pytest.mark.asyncio
async def test_live_string_partner_accessions_map_to_loci() -> None:
    async with httpx.AsyncClient() as client:
        out = await uniprot.accession_loci(client, ["Q5MK24", "Q5VRM7"])
    assert out == {"Q5MK24": ["AT1G01020"], "Q5VRM7": ["Os06g0110000"]}
