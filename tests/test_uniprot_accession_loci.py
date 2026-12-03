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
async def test_an_unreadable_answer_is_an_outage_and_not_stored(httpx_mock: HTTPXMock) -> None:
    httpx_mock.add_response(url=SEARCH, json={"results": "nope"})
    async with httpx.AsyncClient() as client:
        with pytest.raises(UpstreamUnavailableError, match="accession loci"):
            await uniprot.accession_loci(client, ["Q5MK24"])
    httpx_mock.add_response(url=SEARCH, json=LIVE_BODY)
    async with httpx.AsyncClient() as client:
        assert (await uniprot.accession_loci(client, ["Q5MK24"]))["Q5MK24"] == ["AT1G01020"]
    assert len(httpx_mock.get_requests()) == 2  # the bad body was not cached


@pytest.mark.skipif(not LIVE, reason="set PLANT_GENOMICS_MCP_LIVE=1 to run")
@pytest.mark.asyncio
async def test_live_string_partner_accessions_map_to_loci() -> None:
    async with httpx.AsyncClient() as client:
        out = await uniprot.accession_loci(client, ["Q5MK24", "Q5VRM7"])
    assert out == {"Q5MK24": ["AT1G01020"], "Q5VRM7": ["Os06g0110000"]}
