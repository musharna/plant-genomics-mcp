# Changelog

## Unreleased

- **A backend down behind Cloudflare is retried and typed as an outage.** HTTP
  520-526 and 530 now retry like a 503 and end as `[UpstreamUnavailableError]`,
  not an untyped error on the first answer.
- **Prompt and resource errors keep their text under mcp 2.4.** mcp 2.4.0 sends
  any handler exception other than `MCPError` as a bare "Internal server error".
  An unknown or malformed `prompts/get` now comes back as invalid params with its
  `[NotFoundError]` text, and an unknown `resources/read` URI as invalid params
  naming the URI.
- **The ARF example's `genes.tsv` holds PANTHER release 20 subfamilies.**
  Release 20 renumbered the subfamilies of 33 of its 114 rows and left one,
  rice ARF7A (Os06g0702600), with none; each now holds the live value. The
  dossier in `PAGE.md` and its `raw/` captures stay as run, against release 19.
  Two live tests follow upstream changes: PANTHER now sends ATMG00940 with no
  GO terms, and OrthoDB refuses an unknown release with a 404, not a 302.
- **Patterns that check a whole value end in `\Z`, not `$`.** `$` also matches
  before a trailing newline. The one visible change: an AraGWAS study name that
  is a tuple repr followed by a newline is now returned as sent, not unwrapped.
- **Upstream ids are held to the shape of user input before they form a request (#96).**
  Values one service named were spliced into another request unchecked:
  - a UniProt accession into InterPro, AlphaFold, PDBe and the FASTA fetch;
  - an Entrez id from Ensembl into KEGG's paths;
  - an Ensembl region and its coordinates into the variant query;
  - a PlantCyc frame into its raw query;
  - InterPro's next link was checked as a raw string, not as httpx asks for it.

  With a `/`, `?`, `#` or `..` such a value asked another endpoint. Each
  is now checked before it is stored or sent, and refused as
  `UpstreamUnavailableError` (asked again first where the answer is stored).
  A UniProt record without an accession, served before with `web_url: null`,
  is refused the same way.

- **AraGWAS pages are asked for on the locus's own URL, not at the link the page names (#96).**
  `aragwas_associations` followed each page's `next` link, checked only for
  AraGWAS's host. A link naming another endpoint, the gene search the tool
  falls back on, stored the page under that endpoint's cache key. The link
  now says only that more rows follow; the next page is the locus's own URL
  at the offset read so far, which is the link's form today. A page that
  names a next page but holds no rows is unreadable: asked again, then
  `UpstreamUnavailableError`, not stored.

- **A JASPAR id that is not a JASPAR id no longer names another endpoint (#96).**
  The matrix ids in JASPAR's search rows and `versions/` rows go into the
  detail path a matrix is fetched by, and were checked only for being
  strings. One like `MA0570/versions` asked the versions endpoint instead
  and stored its answer under that endpoint's cache key, so
  `jaspar_motif` for `MA0570` could read a matrix for its version list, or
  a version list for its matrix, for the whole TTL. Such a search row is
  now no candidate, like a row with no id; such a `versions/` row makes the
  answer unreadable, reported as `UpstreamUnavailableError` and not stored.

- **A malformed id from Ensembl is an outage, not "invalid locus" (#96).**
  A transcript's own id, which `get_sequence` fetches by, was checked only
  where it entered the request path. A malformed one was stored for the
  whole TTL, served by `ensembl_plants_lookup_locus`, and reported as the
  user's `NotFoundError: invalid locus`. The lookup now refuses it before
  storing, as #328 did for the canonical transcript: it is asked for once
  more, then reported as `UpstreamUnavailableError`.

- **The nightly's last 139 surviving mutants are killed or listed (#96).**
  Once the equivalents list was in, 139 survivors were left counted. 123 are
  now killed by tests across 22 test files: error and notice text pinned in
  full (UniProt, BAR, ATTED, OrthoDB, PANTHER, Planteome, g:Profiler), the
  User-Agent and method each request sends, `make_key` order invariance,
  `expect_page` and `_coverage` called at test time (both run at import,
  where mutmut cannot see them), and inputs the code accepts that live
  upstreams have not sent yet: PolyPhen fields on a consequence, a flat
  `journalTitle`, a BLAST report repeating its marker, a GO term under two
  aspects, strand 0. 13 more go on the list, among them a `_spliceable`
  message no caller sees. The batch lookup no longer sets `Content-Type`
  itself; httpx sets the same header for a JSON body.

- **UniProt tests observe what surviving mutants showed they did not (#96).**
  Of the module's 223 surviving mutants, 95 are now killed (mutmut 3.8.1,
  re-run locally): the search, entry and InterPro caches (one InterPro
  entry could have vouched for every other), the release header in results,
  the request's fields, size, Accept header and timeout, rice ordered-locus
  names kept in their own case, non-string ids skipped, inactive-entry
  reasons of other shapes, a FASTA body without a header, a paging link
  without a cursor, and a forged cursor holding a number. The 128 left are
  message text or equivalent (a default passed explicitly, `split` on an id
  with one dot). Tests only; no code change.

- **`go_enrichment` tests read what is sent to g:Profiler (#96).** No test
  checked the request options, so flipping `no_iea` (whether electronically
  inferred GO annotations count), `no_evidences` or the threshold method
  changed every enrichment with the suite green. The request body, headers
  and timeout are now pinned, with the threshold's edges (0 refused, 1
  allowed), `top_n` below 2, a query of exactly the cap, terms without a
  p-value sorting last, and the per-query cache. mutmut 3.8.1 over the
  module: 61 survivors to 23, each left message text or equivalent. Tests
  only.

- **BLAST tests read the polls, the fetch and the hit table (#96).** No test
  read the poll or fetch request, so polling or fetching with no RID passed,
  and the hit-table parser could stop at its first header or rule row, drop
  the description's first word or the final hit's last character with the
  suite green. Now pinned: both requests' fields and timeout, the RID carried
  from the Put to every Get, header, rule and short rows skipped, non-numeric
  scores kept as text, megablast off unless asked, an estimate equal to the
  budget waited out without the over-budget notice, `elapsed_seconds` and a
  report of exactly the cap. mutmut 3.8.1 over the module: 90 survivors to
  34, left as message text, equivalents, and `allow_html` on the polls and
  the fetch, which needs a READY report's live body (no scripted search
  finished on 2026-12-04). Tests only.

- **PANTHER tests read the request, the cache and an empty gene list (#96).**
  No test asked for one locus twice, so a cache that was never read, stored
  nothing, or keyed every locus to the first answer passed; nor did one read
  the request's Accept header or timeout, send a gene list PANTHER left empty
  (indexing it would have raised), or check that an invalid locus is refused
  in PANTHER's name. mutmut 3.8.1 over the module: 31 survivors to 10, each
  left message text or equivalent (a default passed explicitly, method and
  header-name case, a validation-only read whose result is discarded). Tests

- **ATTED-II tests read a neighbour without a listed locus, a `result_set`
  object beside an error, `top_n` below 2 and the not-in-release message
  (#96).** An `other_id` that is empty or a bare string (indexing either
  would raise or give one letter), a `result_set` that is an object while
  the answer also carries an error, `top_n` of 0 or 1, the release named in
  the not-found, and the backend named in a refused locus could each change
  with the suite green. mutmut 3.8.1 over the module: 35 survivors to 20,
  left as message text, header case and checks `_answer_shape` already
  makes. Tests only.

- **The #96 request tests pin their values as literals.** The UniProt,
  BLAST and g:Profiler request tests compared the timeout, UniProt's member
  fields and g:Profiler's sources and query cap with the module constants
  the requests are built from, so any value those constants took (a timeout
  of `None` included) passed. Each is now a literal, seen to fail when its
  constant changes; two refusal tests gained the accepted answer beside
  them. Tests only.

- **Planteome tests read the Solr query and the rollup's edges (#96).** No
  test read the query parser (`defType=edismax`), fields or response format
  sent, the existence probe's path and row count, a `limit` below 2, or a
  versioned Arabidopsis locus (only tomato's version is dropped), so each
  could change with the suite green; nor did the rollup see a row without a
  term before the rest, or a term without a name. mutmut 3.8.1 over the
  module: 31 survivors to 13, each left message text or equivalent. Tests
  only.

- **OrthoDB tests read the target-organism answer, the members and the
  shared-match refusal (#96).** No test checked that an answer filtered to
  a target organism says `found: true`, pages from its offset with a cursor
  of its own, or names its group; nor read a member's `xref` and
  `description`, a gene row that is not an object before the rest, a 403
  rate refusal asked again, a group answer that is not an object, or the
  edges of the shared-match refusal (exactly two groups, a group without a
  name, the "first N listed" note). Each could change with the suite green.
  mutmut 3.8.1 over the module: 49 survivors to 11, each left message text
  or equivalent. Tests only.

- **BAR tests read which /gaia row speaks for a locus, the eFP ecotype fields
  and the AIV rows (#96).** No test put another row with a gene id before
  the locus's own, so matching the locus in the wrong case, or not at all,
  passed; nor did one omit `probeset` or `code`, cut an ecotype name with
  two `<br>` breaks, answer world eFP with no ecotypes, send a thalemine row
  one column short or without a length, put a non-object row before the
  rest of an AIV answer, or send a failure that carries a `data` list. Each
  is now pinned, with BAR's own miss text in the not-found and every invalid
  locus refused in BAR's name. mutmut 3.8.1 over the module: 100 survivors
  to 27 measured, then one more killed; the rest are message text or
  equivalent. Tests only.

- **`upstream_release` tests send answers of the wrong JSON type (#96).** Every
  broken-shape fixture was an object with a key missing, so a list where
  Ensembl, QuickGO or JASPAR send an object, a STRING row that is not an
  object or an empty STRING list, a QuickGO block that is not an object, or
  JASPAR `results` that is not a list could each have reached `.get` or `[0]`
  and leaked a raw `AttributeError` / `IndexError` with the suite green. Each
  is now refused as a changed shape, with the well-formed answer read by the
  same fetcher in the same test; the Ensembl and QuickGO reads are checked to
  ask for JSON. mutmut 3.8.1 over the module: 105 survivors to 89, left as
  message and description text and header-name case. Tests only.

- **Tests: an inert sleep patch removed from the ATTED edge tests** (#313 review). The patched retry path is never reached by a 200 answer.

- **Synthesis tests read what the orchestrators hand on: `top_n` to both consensus lists, the xrefs to the
  reconciliation, the accession-map step number, and the consensus edge rows (#96).** New
  `tests/test_synthesis_edges.py`: the tool named when no resolver finds the locus, a STRING accession with no locus
  or none ATTED-II names, an ATTED-II neighbour listed twice, a versioned query accession, a non-UniProt BLAST
  subject before a UniProt one, a non-string STRING id, and an identity that is not a percentage. Tests only;
  `_render_gene_report_md` is left to the rendering pass.

- **`_http` tests read cursor field checks, the interposed-HTML window, small Retry-After values and the length of
  quoted text (#96).** New `tests/test__http_edges.py`: every named cursor field is checked, offset 0 is a position,
  the 512-byte HTML window and BOM-only strip, a Retry-After of 0 or 0.5 s honoured, and the 200 / 160 / 120
  character caps on quoted bodies and faults. Tests only.

- **AraGWAS tests read a page whose `links` is not an object and the gene search's request and body check (#96).**
  New `tests/test_aragwas_edges.py`: such a page is refused before the store, the gene search asks for JSON within 30 s,
  a gene search that is not a list leaves the outage standing, and a refused AGI names AraGWAS. Tests only.

- **ThaleMine tests read the whole query each tool sends and the values that are not strings (#96).** New
  `tests/test_thalemine_edges.py`: the exact query XML, method and timeout for both tools, the wrong-payload
  messages, a gene symbol, partner symbol, PubMed id or time stamp that is not a string, empty or non-string
  evidence values, the refusal messages, `found` with a single row, and the interactions report URL. Tests only.

- **JASPAR tests read the consensus floor, the projected fields, the search page range and what `lookup_locus`
  hands UniProt (#96).** New `tests/test_jaspar_edges.py`: an enriched non-top base and one at exactly 0.25, every
  projected field, the request's method, Accept header and timeout, a 404 from `versions/`, pages 1-2 and the
  ten-page limit, an exact name checked before its renamed versions, the counts of an empty answer, the refusal
  messages, the caller's client, organism and the record's own taxid, a search row without a matrix id, and a
  candidate answered 404 before a confirmed one. Tests only.

- **Gramene tests read the enrichment join, the refusal messages and a target page past the first (#96).**
  New `tests/test_gramene_edges.py`: a malformed xref entry before a good one, an empty accession, enrichment rows
  for a locus not asked or with an empty or non-string species, a non-object enrichment row, the invalid-locus,
  no-record and wrong-type messages, a gene tree or category of the wrong type, `with_organism` through the
  caller's client, and the second page of a `target_organism` answer. Tests only.

- **HTTP transport tests read the exact 401, 413 and startup refusals, the body cap's edges, and `main()`'s defaults
  (#96).** New `tests/test_server_http_edges.py`: the 401 body and `WWW-Authenticate` header for a missing, wrong or
  non-Bearer credential; the cap at exactly its size and one byte over, declared or chunked; chunks that each fit
  still counted toward the cap, in process and through a real uvicorn with paced chunks (unpaced, the socket merged
  them and a cap counting only the latest chunk passed); the 2 MiB default; the token refusal's message and exit;
  the stateless and JSON switches; the CORS preflight refusal; and `main()`'s host, port and environment handling.
  Tests only.

- **Prompt tests read the three rendered prompts line for line (#96).** New `tests/test_prompts_edges.py`: the
  `analyze_locus`, `find_homologs` and `biological_context` messages are compared whole against literals, including
  step numbering per organism's backend coverage, the closing synthesis paragraph, the fenced FASTA block, the exact
  missing-argument refusals, and an empty `top_n` falling back to 10. Tests only.

- **Gene-report renderer tests read its placeholders, separators and empty-section wording (#96).** New
  `tests/test_synthesis_render_edges.py`: every UniProt name in the title, a location with no strand, the blank line
  before a section note, the empty-section messages word for word, the `?` for an unnamed domain, partner or
  cross-reference, comma-separated domain spans, a failed KEGG name whose error has colons, and a literature title
  that loses only its full stop. Tests only.

- **A KEGG pathway whose name could not be fetched is listed in the gene report as its bare id.** The line read
  `` - `ath00010` `` with a trailing space (the name is `""`), and `None` for a row without a name key. The
  `biological_context` prompt now backtick-quotes `[NotFoundError]` as the other prompts do.

- **KEGG tests read the link and list parsing, the pathway record rows and the per-pathway errors (#96).** New
  `tests/test_kegg_edges.py`: the bridge's cross-ref count in the singular and plural; the invalid-locus refusal in
  KEGG's name; every link pair for the gene read past blank lines and other genes' lines; a non-pair link line quoted
  to 80 characters; `/list` records after a blank line; pathway records read row by row (continuations, trailing
  blanks); and a pathway that cannot be fetched listed bare with its error. Tests only.

- **Model tests pin every shared field description whole, through the factory and a real tool's output schema
  (#96).** New `tests/test_models_edges.py`: `link_field`, `upstream_version_field` (stated, always-null, both, and the
  refusal when neither is given), `total_field`, `unstated_total_field` and `row_capped_total_field`, with default and
  required-ness. Tests only.

- **Batch tests read the concurrency setting, the empty-batch refusal and the Ensembl batch's refused loci (#96).** New
  `tests/test_batch_edges.py`: `PLANT_GENOMICS_MCP_BATCH_CONCURRENCY` defaults to 8, accepts 1 and refuses 0 by name; an
  empty batch is refused in so many words; a batch of only refused loci answers its whole envelope without a request,
  and a refused locus listed first does not stop the ones after it; a non-object answer names its type. Tests only.

- **STRING tests read every evidence score, the limit clamp and the refusals whole (#96).** New
  `tests/test_string_db_edges.py`: all four channel scores relayed; `limit` clamped to 1..500 on the wire; a non-string
  partner id named with its type and the query's accession; the no-partners message naming what was sent; a wheat locus
  resolved through UniProt in wheat while a wheat accession goes straight to STRING; and the invalid-identifier refusal
  in STRING's name. Tests only.

- **MaizeGDB tests read the table request, every refusal and every unreadable-table message whole (#96).** New
  `tests/test_maizegdb_edges.py`: the TSV `Accept` header and 60 s timeout; status counts from one row of each status;
  the outage named for the translation service; a bad line quoted to 80 characters with its line number, undecodable
  bytes, a repeated source and an empty table; bad IDs refused with the whole reason in either direction; and
  exactly 1000 IDs accepted. Tests only.

- **Phytozome tests read the BioMart request, its progress notices and every error message whole (#96).** New
  `tests/test_phytozome_edges.py`: the query posted as one `query` form field with a 30 s timeout, progress before and
  after the POST and none on a cache hit; the outage and missing-endpoint messages; a `Query ERROR` relayed to 300
  characters and a headerless body quoted to 120; the column-count error; other genes listed five then counted; and
  the invalid-locus refusal in Phytozome's name. Tests only.

- **Resource tests read the coverage matrix whole, the JSON rendering and two backends' status rows (#96).** New
  `tests/test_resources_edges.py`: the coverage matrix rendered exactly for a fully filled and a fully empty organism
  (em-dash gaps, Europe PMC's "None (no strip)"); JSON resources sorted with a two-space indent; and the UniProt ID
  mapping and MaizeGDB rows live, ungated, at their base URLs. Tests only.

- **Ensembl Plants tests read the refusals, limits and malformed-answer errors of every tool (#96).** New
  `tests/test_ensembl_plants_edges.py`: the invalid-locus refusal in Ensembl Plants' name for each tool; region
  query fields and one-base intervals; the `limit` bounds and truncation of paralogs, assembly and gene-tree members;
  a malformed lookup, sequence, gene tree, homology or assembly answer named in its error; and sort and roll-up edges
  (paralogues without identity, karyotype order, xrefs needing both a db and an id). Tests only.

- **PlantCyc tests read each hop's request, the frame cache and the errors' endpoint names (#96).** New
  `tests/test_plantcyc_edges.py`: every hop's URL, GET, `Accept: application/xml` and 30 s timeout, and the exact
  BioVelo query; a second lookup reading all four frames from the cache; outages and unparseable XML naming the
  xmlquery or getxml frame that failed; the not-found answer's zero counts; a gene frame with no `<Gene>`; and the
  invalid-locus refusal in PlantCyc's name. Tests only.

- **UniProt ID mapping tests read the job's refusals, request shape, polling and limits (#96).** New
  `tests/test_uniprot_idmapping_edges.py`: exact refusal messages; each step's method, Accept header, 30 s timeout
  and results parameters; the service and step named for a non-JSON, non-object or unreachable answer; a 303 with no
  body, `NEW`, a 200 `FINISHED` and a `results` body read as job states; the 0.5 s to 3 s poll back-off and the
  deadline at exactly the budget; the 500-id and 20-page limits; row-shape refusals quoted to 120 characters; and a
  cache that keeps different ids and source databases apart. Tests only.

- **Fixed: an unusable Ensembl canonical transcript is an outage, not an answer or a missing gene (#328).** A
  `/lookup/id` record whose `canonical_transcript` is not a string id is now refused by the lookup's shape, asked for
  once more and raised as `UpstreamUnavailableError`, and never stored. It was served: `ensembl_plants_lookup_locus`
  answered outside its own output schema, and `ensembl_plants_get_sequence` reported a malformed one as
  `NotFoundError: invalid locus`, an upstream fault read as the caller's missing gene. Every organism's live
  transcript passes (probed 2026-12-06).

- **Fixed: a KEGG `/get` answer that is not a pathway record is an error, not a nameless pathway; bridge errors carry
  one tag (#335).** A `/get/path` body that does not open with `ENTRY` and hold a `NAME` row (a busy page, a truncated
  record) is refused, asked for once more, listed in `errors[]` as an outage, and never stored; it was served as a
  pathway named `""` with no error and cached for 24 h. The Ensembl bridge's errors read `KEGG bridge (Ensembl Plants
  /xrefs): KEGG: …` instead of repeating `[NotFoundError]` (or `[UpstreamUnavailableError]`) inside the message.

- **Fixed: capped id lists in error messages say how many they did not list (#331, #338 reviews).** Past five ids,
  the MaizeGDB and UniProt ID-mapping bad-ID refusals, ID mapping's incomplete-answer error (both lists) and
  g:Profiler's non-string refusal now end "and N more"; each cut the list at five with no sign that more were left
  out, and the #326 test pinned the unmarked form.

- **Fixed: the always-null `upstream_version` description no longer reads "response, — always null" (#334).** The
  stray comma before the dash is gone from every backend whose field is always null; the stated form is unchanged.

- **Fixed: a Phytozome answer with a malformed row is no longer cached (#330).** Every row's column count is now
  checked before the BioMart body is stored. It was checked after, so the same "unexpected column count" error was
  served from the cache for the whole TTL without asking BioMart again; a malformed row after the matching one was
  not caught at all.

- **Fixed: the open items of the #96 mutation pass.**
  - `get_sequence` refuses a CDS, cDNA or genomic answer holding anything but IUPAC nucleotide letters; only a
    protein was checked, so a protein served for a CDS was relayed as the CDS (all 36 live answers, 12 organisms ×
    3 types, are ACGT).
  - KEGG: an empty 200 from `/get/path` is an outage, retried once and not stored; it was read as KEGG's miss,
    which is a 404 with an empty body (live).
  - `maize_gene_model_translation`'s `upstream_version` description says the value is the table's Last-Modified
    date, instead of "(MaizeGDB numbers no release)" beside "never that no release exists".
  - Phytozome's header check loses a dead `rstrip("\r")`; a CRLF answer is tested.
  - The batch lookup POST sends `json=` instead of raw bytes as `data=`, which httpx deprecates; pytest now fails
    on that warning.

- **`upstream_release` tests read what each fetcher names and states (#96).** Of the module's 89 surviving mutants,
  78 are now killed (mutmut 3.8.1): every fetcher's `reason`, the endpoint named in its outage, non-JSON and
  unusable-value errors, KEGG's 200-character quote and the GET method were unpinned. The 11 left are equivalent.

- **`gene_report` tests read the "no data" note of a step that failed without a message (#96).** Of
  `synthesis`'s 75 surviving mutants, the 2 that change output are now killed (mutmut 3.8.1); the 73 left are
  equivalent: deleted keywords equal to `StepRow` defaults, `split` variants that cannot differ on a UniProt
  accession, and guards for states the validator or the callers rule out.

- **BLAST tests read its messages whole and its byte cap (#96).** Of the module's 33 surviving mutants, the ones
  that change output are now killed (mutmut 3.8.1): every progress message, the still-waiting error, the outage
  names of the two Get requests, the Put refusal's 200-character quote, a Get(Text) report served as HTML, an
  indented header row, and a cap that splits a character. The rest are equivalent.

- **HTTP transport tests read the bearer and body readers (#96).** The
  bearer reader could return any non-empty filler for a Basic credential or
  a missing header, the body reader could stop after a `more_body` chunk or
  read past the last one, and a non-integer Content-Length could drop the
  request with no response, all with the suite green. Now pinned directly,
  each next to the case that must still pass. mutmut 3.8.1 over the module:
  21 survivors to 16, all equivalent (header defaults an ASGI scope always
  fills, `receive=None` to a Response that never reads it, defaults equal to
  the value passed). Tests only.

- **Server handlers are tested in-process (#96).** The resource, prompt and
  stdio entry-point handlers were reached only by the opt-in stdio smoke test,
  a subprocess that CI runs but the default suite and the mutation run do not,
  so a `read_resource` that served nothing, a `get_prompt` that dropped its
  arguments or a `_serve` that never started passed `pytest`. They now run
  through an in-process client and memory streams. Also pinned: the depth
  check past a scalar sibling, whole refusal messages for schema paths, the
  omit switch and `batch_locus_call`, the organism, limit and cursor passed
  on by `locus_go_annotations`, and the coverage sentence in full. mutmut
  3.8.1 over `server`: 48 survivors to 15, of which 7 are `_coverage`, which
  is run at import where mutmut cannot reach it (every one killed by
  `mutate-run`), 7 equivalent and 1 an infinite-loop timeout. Tests only.

- **Tests read the class methods the mutation passes skipped (#96).** The
  local passes filtered by function names, which leave out methods, so 90
  method mutants in `cache`, `quickgo`, `progress` and `_http` had never run.
  Of their 13 survivors, 9 are now pinned: the QuickGO taxonName memo read
  fresh, its age and wait text, and a second read after it expires; a
  progress `Reporter`'s total and default step; the cache's `NEGATIVE` repr.
  The 4 left are equivalent. Tests only.

- **InterPro tests read the refusal texts, partial fragments and GO terms
  (#96).** An off-API `next` link's 80-character quote, a non-string entry
  type (let through as a count key by one mutant), the service named on a
  non-JSON body, a fragment with a start but no end (kept as a location with
  `end: null` by one mutant) and `go_terms` were unread; now pinned, each
  refusal next to the readable page the same client is then answered.
  mutmut 3.8.1 over the module: 27 survivors to 14, all equivalent. Also,
  `test_now_iso_is_utc_second_precision_z` bounds the stamp by clock reads
  taken before and after the call instead of a 5-second budget, which a
  loaded host overran (7.8 s). Tests only.

- **Europe PMC tests read the refusal texts, the paging end and the size
  floor (#96).** A body with no `resultList` could surface as a bare
  `AttributeError` text, an empty `nextCursorMark` could still yield a next
  page, a size of 0 could ask for 2, and every refusal's wording (the
  unreadable-body reasons with their 120-character quote, a flag that is
  neither Y nor N, the backend named on an invalid locus) could change, all
  with the suite green. Now pinned, each next to the readable page the same
  client is then answered. mutmut 3.8.1 over the module: 27 survivors to 8,
  all equivalent. Tests only.

- **Ensembl variation tests read the 400 dialect and the VEP refusals
  (#96).** Dropping the "not found" 400 pattern, which turns Ensembl's miss
  into `NotFoundError`, and every word of the VEP refusals (empty arguments,
  a path metacharacter in the region or the allele, the backend named) went
  unnoticed. Now pinned, with the live answer for an unknown chromosome (400
  "No slice found for location ZZ9", 2026-12-08) as the 400 that stays plain.
  mutmut 3.8.1 over the module: 21 survivors to 8, all equivalent. Tests only.

- **QuickGO tests read the last page, the rollup's skips and the stated
  reasons (#96).** A last page flagged truncated (the page offset dropped or
  divided), a rollup that stopped at the first row it could not place, a
  made-up name for a term sent without one, `limit=1` asking for 2, and the
  wording of the taxon-name fallback and of a non-list `results` refusal all
  went unnoticed. Now pinned. mutmut 3.8.1 over the module's functions: 16
  survivors to 8, all equivalent. Tests only.

- **1001 Genomes tests read the refusals whole (#96).** Every word of the
  non-Arabidopsis refusal (the backend, the organism, the supported list) and
  of the malformed-AGI refusal went unnoticed; only the error types were
  checked. Now pinned beside a successful lookup. mutmut 3.8.1 over the
  module: 14 survivors to 5, all equivalent. Tests only.

- **AlphaFold tests read the refusals whole (#96).** The type named in the
  non-list payload refusal and the backend named in the malformed-locus
  refusal went unnoticed; the old test matched only "unexpected payload".
  Both pinned whole, each beside a successful lookup; the locus refusal is
  also seen to come before UniProt is asked. mutmut 3.8.1 over the module:
  13 survivors to 8, all equivalent. Tests only.

- **The Planteome organism refusal is read whole (#96).** The organism named
  in the refusal (`OrganismNotSupported.organism`) and every word of its text
  went unnoticed: the test matched only "'planteome'". Now pinned for each
  organism Planteome does not cover, beside a covered one that resolves.
  mutmut 3.8.1: organisms 6 survivors to 5 (2 are timeouts, which the hang
  itself catches, and 3 are in `compara_taxid_for`, which nothing calls);
  pdbe's 6 are all equivalent. Tests only.

- **#96 follow-ups: dead code, a stale docstring, five tests that could not
  fail.** `organisms.compara_taxid_for` is removed: nothing has called it
  since it was added (#130; `by_compara_taxid` carries the same rule). The
  QuickGO rollup docstring says it dedupes on goId, which is what it does.
  Two alphafold and three planteome tests now carry a positive control or
  compare with a literal instead of the module constant they test, each seen
  to fail on a mutant.

- **A region or allele Ensembl VEP refuses is `NotFoundError` (#96
  follow-up).** An unknown chromosome ("No slice found for location ZZ9"), a
  bad allele ("Allele must be A,T,G,C or SO term [got: QQ]") and an end
  before the start reached the caller as a plain HTTP 400 error, typed like
  an upstream fault. They are the caller's input, now refused as the
  region/allele metacharacter checks already refuse it, quoting Ensembl's
  reason (bodies read live 2026-12-08). Any other 400 stays a plain error.

- **A VEP region past its chromosome's end is refused, not answered with a
  made-up consequence.** Ensembl VEP answered one base past TAIR10
  chromosome 1 (`1:30427672`) with 200, reference `N` and an upstream-gene
  variant of AT1G80980 (live, 2026-12-08). `vep_annotate` now reads the
  region's length from Ensembl (`/info/assembly/{species}/{name}`, which
  resolves synonyms such as `Chr1` as VEP does) and raises `NotFoundError`
  naming the end and the length; the last base and an insertion after it are
  answered. An allele that is the reference ("request for consequence of [C]
  matches reference [C]") is `NotFoundError` too.

- **The nightly mutation issue counts only survivors a test could catch (#96).**
  `scripts/guardrails-equivalent-mutants.toml` lists 446 known-equivalent
  mutants (456 of the 12-08 nightly's 608 survivors), each with the code fact
  that makes it equivalent: a keyword that restates the callee's default, the
  case of an HTTP header name or method, a cache key read and written by the
  same expression. The nightly (synced from repo-template) drops them from the
  count and lists them apart. Mutants called equivalent only because live
  upstream data never sends the input that tells them apart stay counted.
  No code change.

- **Three inputs that were read as answers are refused (#96).** Each was a
  surviving mutant that earlier triage had called equivalent.
  - An edited paging cursor (a character added) is refused at every length.
    It used to decode as the original when its length was a multiple of 4,
    because the lenient base64 decoder drops characters outside its alphabet.
  - A KEGG pathway record whose NAME row is not in KEGG's 12 columns is an
    error. It used to be served as a pathway named "" and cached.
  - A JASPAR matrix with a NaN, infinite or negative count, or a column
    total past float range, has no consensus (`null`). It used to get one.
  Tests also pin the service named in UniProt's and InterPro's non-JSON
  errors and in AraGWAS's gene-search retry notice, and that a UniProt hit
  for an accession its batch did not ask for answers nothing.

## v1.33.0 — 2026-12-04

**58 tools / 24 backends** — no new tool. A minor release from a whole-project
audit: `biological_context_synth` merges STRING and ATTED-II partners again
(a new mapping step and result field), the HTTP image answers through its
published port, and over thirty fixes to answers that were wrong, partial or
mislabeled without saying so.

- **A `Retry-After` of `nan` or a negative number takes the backoff.**
  `float()` parses both, so `nan` reached `asyncio.sleep` and failed the call
  with a raw `ValueError` instead of retrying, and a negative value retried at
  once with no wait. Both now wait the normal backoff.

- **A body that fails to decode is an upstream fault, retried and typed.** A
  response labeled `Content-Encoding: gzip` whose body is not gzip raised a raw
  `httpx.DecodingError` on the first attempt, outside `PlantGenomicsError`, so
  a batch call aborted. It is now retried like a dropped connection and, once
  the retries are spent, raised as `UpstreamUnavailableError`.

- **The two-search BLAST cap works on every event loop.** It was a
  module-level `asyncio.Semaphore`, which binds to the first loop that waits
  on it, so after a host restarted its loop any BLAST call that had to queue
  failed with `RuntimeError: ... bound to a different event loop`. The cap is
  now kept per loop (`_http.UpstreamLimit`), still two searches at a time.

- **`panther_family` no longer caches an answer whose release it cannot
  read.** The stated release was checked after the answer was stored, so an
  unusable `product.version` failed every call for the cache lifetime without
  asking PANTHER again. It is checked before the store now.

- **The `analyze_locus` and `biological_context` prompts pass the organism to
  every tool that takes one.** The GO step of `analyze_locus` and the ATTED-II
  step of `biological_context` named only the locus, although the prompt says
  to pass the same organism to each, so for a non-Arabidopsis gene those tools
  fell back to their Arabidopsis default.

- **`locus_plant_ontology` upper-cases an AGI, as the other locus tools do.**
  Planteome's transcript-label match is case-sensitive, so a lowercase AGI
  answered with fewer annotations and no sign of it (live: `at5g16970` 31,
  `AT5G16970` 37). The answer now echoes the AGI upper-cased.

- **`go_enrichment` refuses an answer that does not list the genes g:Profiler
  could not map.** Without `meta.genes_metadata.failed` the tool reported
  every gene as mapped. Such an answer is now `UpstreamUnavailableError`
  (every live answer carries the list, empty when no gene failed).

- **`pytest -k`, `-m` and `--lf` runs exit 0 when their tests pass.** The
  suite-wide check that every tool's answers were schema-checked ran on any
  selection, because a selection has the same arguments as a whole-suite run,
  and failed it. It now skips a run that deselected tests.

- **`gene_tree_members` refuses a `gene_tree_id` with a trailing newline.**
  The id pattern ended in `$`, which accepts one, so the id reached httpx
  and failed as a raw `InvalidURL` with no error class. It is now refused
  before any request, as a malformed id.

- **Tool, prompt and resource text that contradicted the code is corrected.**
  `consensus_homologs` dedupes on UniProt accession, not a locus token; the
  `biological_context` prompt no longer says KEGG and ATTED-II are
  Arabidopsis-only (each runs for the organisms it covers); the coverage
  resource no longer points at a `resolve_organism` tool that does not exist;
  `blast_sequence`'s `poll_interval` is refused below 60 s, not clamped.

- **Docs and metadata state the current counts and settings.** CITATION.cff
  and .zenodo.json said 50 and 56 tools over 23 backends (58 over 24);
  `docs/reference.md` listed a `PLANT_GENOMICS_MCP_BLAST_CONCURRENCY` setting
  nothing reads (the cap is a constant, 2) and left out
  `PLANT_GENOMICS_MCP_BATCH_CONCURRENCY` and
  `PLANT_GENOMICS_MCP_MAX_RESPONSE_BYTES`, which are read; CONTRIBUTING.md
  and SECURITY.md carried 11- and 23-backend counts and an old CI matrix.

- **InterPro paging follows only links on InterPro's own API.**
  `interpro_domains` fetched each page's `next` link as given, so a page naming
  another host or scheme would have sent the next request there and merged its
  rows. A `next` off `https://www.ebi.ac.uk/interpro/api/` is now an unreadable
  page (an outage once retried), as AraGWAS and UniProt already do.

- **`PLANT_GENOMICS_MCP_BATCH_CONCURRENCY` below 1 stops the server at
  startup.** `0` built `Semaphore(0)`, so every batch call waited forever, and
  a negative value failed only at the first batch call.

- **A malformed BAR row is an outage, not "no such gene".** `bar_gene_summary`
  raised `NotFoundError` for a `gene_information` row too short to read, which
  told a caller the locus does not exist. It is now `UpstreamUnavailableError`.

- **CITATION.cff names only the concept DOI.** Its "DOI for this specific
  release" was v1.21.0's record (`10.5281/zenodo.21831506`) through v1.32.1.
  Zenodo mints a release's DOI after the release is published, so a tagged
  CITATION.cff cannot carry its own; the concept DOI
  (`10.5281/zenodo.21636352`) resolves to the latest release. A test now fails
  if CITATION.cff names any other Zenodo DOI.

- **`consensus_homologs` no longer lists the query as its own homolog.** BLAST
  runs on the query's own sequence, so SwissProt answered with the query
  protein at 100% identity, and it was listed as the top single-source hit,
  taking one of the `top_n` slots. The query's UniProt entry and its isoforms
  are now left out (**Behavior change**: one fewer row when BLAST finds the
  query).

- **`tf_binding_motifs` says when `found=false` is partial.** The name search
  read only its first page of 25, and only 25 candidates were identity-checked,
  in JASPAR's order, with nothing in the answer saying so. Every search page is
  now read, exact-name matches and the other versions of their base matrix (a
  newer version can be renamed: ERF3's MA1005.3 is "ERF082") are checked first,
  and the new `unchecked_candidates` field counts the candidates that were not
  checked (live: `CO` matches 1,149 plant matrices; 25 are checked, 1,124
  counted). The cap stays at 25 to bound the load on JASPAR.

- **The `plant-genomics-mcp-http` image answers through its published port.**
  The server's `127.0.0.1` default is the container's own loopback, which
  `docker run -p` cannot reach, so the published image served nothing. The
  image now sets `PLANT_GENOMICS_MCP_HTTP_HOST=0.0.0.0` (the container's own
  network); host exposure is set by `-p`, and SECURITY.md says to publish on
  loopback with `-p 127.0.0.1:8765:8765`. The bearer token is still required.
  A new `http-image` CI job runs the image that way and requires an MCP
  `initialize` to answer with the token and be refused without it.

- **README and the reference give the HTTP endpoint that actually answers,
  `/mcp/`.** Both said `http://host:port/mcp`, but `/mcp` without the slash
  answers 404 on purpose: the redirect to `/mcp/` downgraded HTTPS behind
  Tailscale Funnel. `test_documented_endpoint_is_routed` now reads the URL
  from both documents and requires it to reach the handler.

- **Every tool that submits a BLAST job is marked non-idempotent.**
  `find_homologs_synth` and `consensus_homologs` each run a BLAST step, and
  `batch_locus_call` can run `consensus_homologs` for up to 50 loci, but all
  three advertised `idempotentHint: true`, inviting hosts to retry them freely.
  Each retry put a new job in NCBI's rate-limited queue. They now carry the
  same `idempotentHint: false` as `blast_sequence`.

- **A malformed upstream body is an upstream error, not "not found" and not a
  raw Python error.** JASPAR `versions/`, ATTED-II, QuickGO, Planteome and
  g:Profiler rows that were not objects were dropped, so the answer was "not
  found" or short of its stated count; a ThaleMine row narrower than its view
  read as a gene with no data. PANTHER, OrthoDB, AraGWAS, STRING, BAR eFP,
  InterPro, UniProt and the JASPAR release lookup leaked `AttributeError`,
  `TypeError` or `ValueError` on a nested field of the wrong type, and Europe
  PMC, UniProt and the Ensembl paralogue and gene-tree readers did so after
  the body was cached, so the failure repeated for the cache lifetime. Each is
  now `UpstreamUnavailableError` naming the service, raised before anything
  is cached. A malformed `/gaia` part still only empties `gene_summary`'s
  aliases. A forged paging cursor (`offset: "x"`) is `InvalidArguments` in
  every paged tool.

- **A UniProt locus lookup answers with that locus's entry.** The shared-symbol
  check passes once the query appears in any hit, but the first hit was
  returned, which could belong to another locus that matched the search. The
  answer is now the first hit whose loci include the query.

- **Identifier checks take ASCII digits only and JASPAR ids any case.** `\d`
  accepted Arabic-Indic and other Unicode digits in AGIs and JASPAR matrix ids.
  `jaspar_motif` upper-cases the matrix id, so `ma0570.1` no longer comes back
  "no such matrix".

- **Bounds the tools advertise are enforced where they were missing.**
  `go_enrichment`'s `loci` takes 1 to 10,000 items and `background` up to
  10,000 (the g:Profiler cap the backend already applied); the
  `biological_context` prompt refuses a `top_n` outside 1-300, the range both
  tools it names accept; `gprofiler.go_enrichment` refuses a non-string gene
  (Python callers; `None` was sent as the gene "None").

- **`gene_report` says what its GO and KEGG sections leave out.** The GO
  section reads "From the first N of M QuickGO annotations" when QuickGO states
  more than the one page fetched, and the KEGG section names the pathways whose
  name fetch failed instead of printing bare ids.

- **`blast_sequence`'s `max_wait` counts the time polls take.** The elapsed
  time added up only the sleeps, so slow polls overran the budget and
  `elapsed_seconds` read low. The `max_wait` description now states NCBI's
  10 s minimum before the first poll.

- **`batch_locus_call` runs every locus on one HTTP client** instead of one per
  locus, and the response cache keys a parameter by the value httpx sends:
  `True` and `"True"` (sent as `true` and `True`) no longer share an entry.

- **Tests that could not fail now can.** Every fake BLAST answer in
  `test_synthesis.py` is validated against `BlastResult` when used: the fakes
  lacked `returned`, and the shape test validated a hand-made copy instead.
  The self-hit test now requires BLAST to have run. The perf ratchet fails on
  a baseline workload that no longer exists instead of printing it. The
  ThaleMine 400 test rejects a `NotFoundError` masquerade, and the batch
  concurrency test requires exactly the cap. Two retry tests no longer wait
  out a real 1 s backoff (`_http._FIRST_BACKOFF`).

- **A release tag must name pyproject's version.** `citation.yml` cited a
  "tag matches pyproject version" release gate that did not exist; a
  mislabeled tag would have published. `release.yml` now runs
  `scripts/check_release_tag.py` before building.
- CI no longer runs a third, unpinned ruff in `test.yml`: lint and format are
  checked once, in `guardrails.yml`, with the locked and pinned versions.
- `scripts/full_surface_sweep.py` reads `input_schema` (mcp 2.x); it raised
  `AttributeError` on every tool. Dead `docs/superpowers/` pointers removed;
  REGISTRIES.md describes the automated publishing instead of v1.0.4.

- **Size settings that break every call stop the server at startup.**
  `PLANT_GENOMICS_MCP_CACHE_SIZE` below 0 raised `KeyError` on every cache
  store, `PLANT_GENOMICS_MCP_MAX_RESPONSE_BYTES` below 1 refused every
  upstream body, and `PLANT_GENOMICS_MCP_HTTP_MAX_BODY` below 1 answered 413 to
  every request; each now refuses to start, as `BATCH_CONCURRENCY` below 1
  already did. `CACHE_SIZE=0` stays valid and caches nothing. A non-integer `HTTP_MAX_BODY` or
  `HTTP_PORT` now stops the HTTP server with the variable named, not a bare
  `ValueError`.

- **Synthesis tools report partial failures instead of hiding them.**
  `analyze_locus_synth` returned `result: null` whenever Ensembl failed, even
  with UniProt resolved; as in `gene_report` (#154), the result is null only
  when both fail, and otherwise `ensembl_record` is null and the rest
  composes. Each `find_homologs_synth` hit gains `uniprot_error`, the
  `[ExceptionClass] message` of a failed UniProt lookup (null on success and
  on "no such entry"), so a failure no longer reads as a missing entry.
  STRING 12.5 names partners by UniProt accession in every organism probed
  (Arabidopsis included, live 2026-12-03) and ATTED-II by locus, so every
  `biological_context_synth` consensus row was single-source; when STRING's
  partner ids are all accessions, `consensus_partners` is null and the new
  `consensus_partners_note` is `identifier_spaces_differ`. The BLAST
  still-waiting error and `blast_sequence` description told clients to
  re-poll an RID no tool accepts; they now say to retry with a larger
  `max_wait`, and give the RID's NCBI page.

- **Answers say when they were cut or ambiguous.** `orthodb_orthologs` asked
  OrthoDB for one group and answered with it, so a shared symbol (ARF1: 14
  groups, auxin response factor and ADP-ribosylation factor) chose one
  silently; it now refuses with the candidate groups named. The ThaleMine
  tools read at most 1,000 rows and returned a capped answer as whole; it now
  has `truncated: true` and `total: null` (schema: `total` may be null).
  `alphafold_structure` answers the entry for the accession asked, not the
  first listed. After QuickGO fails the search with `taxonName`,
  `locus_go_annotations` skips it for 10 minutes instead of waiting 16-20 s
  on every call. VEP and region paths refuse `.`, `..` and control
  characters. Two unused UniProt constants are gone.

- **The HTTP server accepts the `Bearer` scheme in any case.** The scheme name
  is case-insensitive (RFC 9110 §11.1), so `bearer <token>` was a valid
  credential refused with 401. The token still has to match exactly.

- **One set of release steps.** `docker.yml` described `gh release create` as
  the release method while `release.yml` pushes a tag; both now say to push
  the tag on its own, which is how v1.30.0 to v1.32.1 were built.
  CONTRIBUTING documents `scripts/check_denylist.py` as an opt-in pre-push
  hook. The unused stdio demo recording (`examples/_demo_stdio.py`,
  `examples/assets/demo.svg`) is removed, and the mutation run no longer skips
  the BLAST concurrency test, whose event-loop reason no longer applies.

- **`biological_context_synth` merges STRING and ATTED-II partners again.**
  STRING 12.5 names partners by UniProt accession and ATTED-II by locus, so
  the consensus list had been null since the identifier check. A new step,
  `map_string_partners_to_loci`, maps the accessions to loci with one UniProt
  query per 100 (EnsemblPlants GeneId, else Araport/TAIR, else ordered locus
  name), and the merge runs on loci. Live: CCA1 (AT2G46830) and TOC1
  (AT5G61380) gain partners named by both sources. Partners UniProt gives no
  locus for are listed in `consensus_unmapped_string_partners`; if the mapping
  fails, the list is null with `consensus_partners_note` as before. Python
  API: `uniprot.accession_loci`.

- **`phytozome_lookup_locus` answers only for the gene asked for.** It returned
  BioMart's first row unchecked, so a filter match on another gene would have
  answered for it. It now returns the row whose gene name is the queried
  locus (case-insensitive), wherever it is, and raises `NotFoundError` naming
  the other genes when none is. The verbatim live answer and the 12-organism
  live probes all name the queried gene, so correct lookups are unchanged.
  (Phytozome has been down for maintenance since 2026-11-09, so this was not
  re-checked live.)

## v1.32.1 — 2026-11-21

**58 tools / 24 backends** — no new tool. A patch release: two fixes, and a
nightly check that now fails on a test that cannot pass.

- **`blast_sequence` keeps polling when NCBI's estimate is longer than
  `max_wait`.** The first poll waited for NCBI's estimate (RTOE), capped at
  `max_wait`. NCBI has given estimates of hours (27,439 s on one test
  submission), so the tool slept its whole budget, polled once, slept one more
  interval and raised: a 600 s call took 660 s and asked NCBI once. Now, when
  the estimate is longer than the budget, polling starts at NCBI's
  once-a-minute floor and continues until `max_wait`. An estimate can be wrong
  in both directions, so a search can still come back READY. An estimate within
  the budget is waited out as before. The first poll is never sooner than 10 s
  after the submission, NCBI's limit on contact frequency (an RTOE of 0 polled
  at once), and no sleep follows the last poll. The still-WAITING error now
  includes NCBI's estimate along with the RID (#282).

- **The nightly live run now fails when a test is labeled upstream several
  nights in a row.** Upstream failures were listed in the job summary and
  the run stayed green, so a test that could not pass stayed hidden: the live
  BLAST test ended still WAITING on almost every scheduled night for six
  weeks. The classifier now reads the reports kept by earlier scheduled runs
  (the `live-junit` artifact, through the Actions API with the workflow's
  token). It fails the run when a test was labeled upstream on 3 scheduled
  nights in a row, this run included, and lists each such test with its
  streak under "Repeat upstream", separate from regressions. A cancelled
  night, or one whose report has expired, is skipped and neither extends nor
  ends a streak. History that cannot be read makes the run unusable. A real
  outage lasting 3 nights also turns the run red (#283).

- **`locus_go_annotations` answers when QuickGO cannot supply `taxonName`.**
  QuickGO has been failing every annotation search that asks for the
  `taxonName` field (a 500 after 16-20 s) while answering the same search
  without it in under a second. The client always asked for the field, so the
  tool failed for every caller. The search with the name now gets one try. If
  it fails, the same search is sent without the name and the answer is
  returned with two new payload fields: `taxon_name_included` is false and
  `taxon_name_missing_because` quotes the failure. `taxonId` is still on every
  row. If the search without the name fails too, that error is raised as
  before. While the outage lasts each call still waits out the one failed try
  (#284).

## v1.32.0 — 2026-11-15

**58 tools / 24 backends** — no new tool. One new setting
(`PLANT_GENOMICS_MCP_OMIT_OUTPUT_SCHEMAS`) and a corrected example row.

- **`PLANT_GENOMICS_MCP_OMIT_OUTPUT_SCHEMAS=1` leaves output schemas out of
  `tools/list`.** The list is 228 KB for 58 tools, and 65% of that is output
  schemas. A client that loads every tool definition before its first call
  pays for all of it. With the switch set the list is 80 KB. It is off unless
  set, on both transports, and changes nothing else: the same tools,
  descriptions and input schemas, and every result still carries
  `structuredContent`. A value that is neither on nor off stops the server at
  startup (#276).

- **ARF family example: ARF8 now reads `has_pb1_domain = true`.** InterPro
  now lists the AUX/IAA domain (IPR033389 / PF02309) for ARF8 (AT5G37020);
  when the table was built it did not, so the row said false and the live
  check failed. `PAGE.md` now says what the column means: InterPro lists one
  of those two entries, not "the protein has no PB1 fold" (#275).

- **Dependencies:** opentelemetry-api 1.45.2 (GHSA-mf5v-w3w3-f6cg) in the
  lock, which the Docker images install.

## v1.31.0 — 2026-11-13

**58 tools / 24 backends** — no new tool. One new output field
(`failed_steps`), two fixes and a benchmark result.

- **Synthesis envelopes name their failed steps at the top: `failed_steps`.**
  A `gene_report` whose Ensembl lookup failed came back as a normal result,
  with the failure visible only in that step's `status`. Every synthesis
  envelope now carries `failed_steps`, the step numbers whose status is
  `error`; `[]` means every backend answered. A partial report is still a
  result, not an error, and each step's `error` still says why (#271).

- **A NaN or infinite number is refused as `[InvalidArguments]`.** JSON
  Schema's `minimum` and `maximum` are comparisons, and every comparison with
  NaN is false, so `blast_sequence` with `poll_interval: NaN` passed
  validation and failed in `asyncio.sleep` with a raw `ValueError`. A NaN
  `max_wait` reported a false "still WAITING" without polling, and an
  infinite one polled forever. The server now refuses a non-finite number in
  any tool argument, `blast.blast_sequence` refuses one in `expect`,
  `poll_interval` or `max_wait`, and the synthesis tools refuse a `top_n`
  that is not an integer, all before any request (bot-filed fuzz issue 261,
  #271).

- **Phytozome: a 404 at BioMart's own URL now says the endpoint is missing.**
  BioMart answers every query, a missing locus included, at one URL, so a
  404 there means the endpoint itself is gone: moved, retired, or down for
  maintenance (it answered 404 through JGI's maintenance on 2026-11-09/10).
  The error read "exhausted 3 retries", the same as a timeout or a 5xx. It
  is still `[UpstreamUnavailableError]`, now with `status=404` and a message
  naming the URL. The live tests no longer skip on that 404 as an outage:
  they fail, so a move cannot read as an outage night after night.
  Timeouts and 5xx still skip when BioMart is down directly (#271).

- **Field-family benchmark: P3 confirmed on held-out ids.** The task is batch maize B73 v4 →
  v5 + every UniProt accession, 25 ids per question. On 10 questions drawn
  from ids never seen while building the tools (seed 20261026, 254 ids
  excluded), Sonnet 5.5 with 1.30.0 got 10/10 right (250/250 items) and web
  search 0/10, declining each. The exact sign test gives p = 0.002,
  pre-registered (`benchmarks/agent_qa/field_2026-10-26_confirm/`). The
  exploratory re-run on the pilot questions got 9/10; its one miss was a
  format slip. 1.29.3 had declined all 10. The README states it in one
  sentence, pinned to the rows by a test. `build_field.py` gains `--seed`,
  `--families`, `--exclude` and `--id-prefix`; with the default flags it
  reproduces the pilot draws exactly (#266).

## v1.30.0 — 2026-10-26

**58 tools / 24 backends** — two new tools, one new backend (MaizeGDB).

- **`maize_gene_model_translation`: maize B73 RefGen_v4 ↔ RefGen_v5 gene IDs.**
  UniProt and Ensembl Plants know only v5 IDs (Zm00001eb), so a v4 ID
  (Zm00001d) answered nothing anywhere on the server. The tool reads
  MaizeGDB's own translation table, both directions, and says per ID whether
  it is `mapped` (one or more models, since some split or merged),
  `no_counterpart`, or `not_in_table`. Each answer gives the table's URL,
  Last-Modified and sha256. A table with one malformed line is refused,
  never trimmed. In the agent benchmark's field family P3, the server arm
  declined all 10 questions, writing "There is no tool for MaizeGDB's v4-to-v5
  translation" (#264).
- **`uniprot_id_mapping`: every UniProtKB entry for a batch of up to 500 IDs.**
  The tool runs UniProt's own ID mapping job (`Ensembl_Genomes`,
  `Ensembl_Genomes_Transcript`, `Ensembl_Genomes_Protein` or `Araport`).
  `resolve_locus_to_uniprot` returns one entry per locus, so a gene with
  several (maize Zm00001eb181120 has four) lost the rest. IDs UniProt lists as
  failed come back `unmapped`. An ID it reports neither way is an error.
  `results/stream` is not used, because it drops `failedIds` (#264).
- **The README says what the benchmark compared, on all three model tiers.**
  On 36 multi-step gene questions, 3 runs each, Haiku 5.5 got 31 right in
  every run with the server and 9 with web search (pre-registered, Holm-adjusted
  McNemar p = 2.1e-5) at 0.07 times the cost; Sonnet 5.5 tied (35 and 35);
  with Opus 5.5 both got all 108 right (#246, #250, #254, #259). The
  reference tables moved to `docs/reference.md` (#249).
- **Dependencies:** certifi 2026.10.23 (PYSEC-2026-4320) and
  opentelemetry-api 1.45.1 (CVE-2026-114603) in the lock (#264).

## v1.29.3 — 2026-10-16

**56 tools / 23 backends** — no new tool and no code change. A docs release,
so the README on PyPI matches the repo's.

- **An agent benchmark: does Claude answer plant gene lookups better with the
  server?** `benchmarks/agent_qa/` asks Claude Opus 5.5 52 questions (location,
  protein length, name → locus, UniProt accession, ortholog; 12 genomes) three
  times each, alone, with web search and with this server (1.29.2). Right
  answers: 36, 151 and 156 of 156; all 52 questions right in every run only
  with the server, whose slowest answer took 86 s against 705 s with web
  search. The answer key is fetched straight from Ensembl, UniProt and NCBI,
  the databases the server reads, so it measures whether lookups are done
  correctly, not whether the databases are right. Re-running costs about $15
  (#237).
- **The README's screenshots are re-recorded** with Opus 5.5: the NAC001 record
  (on 1.29.1) and an orthologs run (on 1.29.2) that says which source does not
  back the rice match. Both are rendered from `examples/assets/cards/` (#234).
- **The README is cut from 347 to 255 lines**: each count is stated once,
  Quickstart is folded into "Try it", and configuration is one section (#238).

## v1.29.2 — 2026-10-16

**56 tools / 23 backends** — no new tool. A patch release: one fix.

- **`gene_tree_members` takes `locus=` (with `organism=`), and Ensembl finds
  the tree that gene is in now.** The tool was described as taking the
  `gene_tree_id` that `gramene_homologs` returns, but Gramene v69 is built on
  an older Compara than rest.ensembl.org serves (Ensembl 116 / EG 63,
  2026-10-16), and a tree rebuilt since has a new stable id: AT1G01010's
  Gramene tree EPlGT01130000406172 was a not-found there, its current tree is
  EPlGT01160000455820. Unchanged trees keep their id, so the hand-off worked
  for some genes and not others. `gene_tree_id=` still works; pass exactly one
  of the two (`InvalidArguments` otherwise). A tree id Ensembl does not know
  is still `NotFoundError`, and the message now says the id may come from an
  older release and to pass `locus=`. The answer's `gene_tree_id` is the tree
  served, and it carries `locus` and `organism` when asked by locus. Neither
  tool description promises the id hand-off any more. Found re-recording the
  README's ortholog demo (#234).

## v1.29.1 — 2026-10-15

**56 tools / 23 backends** — no new tool. A patch release: one fix and one
security update.

- **The locked MCP Python SDK is 2.2.0 (was 2.0.0).** 2.0.0–2.1.x let
  sessions accumulate without bound in the StreamableHTTP transport
  (GHSA-84m7-p3x7-pcfv, medium). The HTTP server here runs stateless by
  default (`PLANT_GENOMICS_MCP_HTTP_STATELESS`), but the Docker images are
  built from the lock, so they now carry the fixed SDK. A pip install already
  resolved the newest 2.x.

- **A deeply nested tool argument is refused as `InvalidArguments`, not a
  bare `RecursionError`.** jsonschema builds each error message with
  `repr(instance)`, which recurses once per nesting level, so an argument
  nested deep enough escaped validation as `RecursionError`, at a depth that
  moved with the caller's stack (#229, found by the nightly fuzz run).
  Arguments are now bounded at 32 container levels by an iterative walk
  before validation; the refusal names the field and the bound instead of
  echoing the value. The deepest argument any tool schema describes is 3
  levels (`batch_locus_call.args`).

Also: the weekly benchmark's KEGG baseline expects v1.29.0's ok answer for a
known gene with no pathways, and the nightly mutation run checks mutants again
(a source-text test had stopped it at 0 checked since 2026-09-29).

## v1.29.0 — 2026-09-30

**56 tools / 23 backends** — no new tool. A minor release rather than a patch, because several failures now arrive as a different class (**Behaviour change**): a 404 is an outage unless the upstream's own miss body says the record does not exist; a 403 that is not a rate refusal, and a BLAST search still queued at `max_wait`, are `UpstreamUnavailableError`; a deleted, merged or demerged UniProt accession, a never-issued InterPro, Pfam or PANTHER entry, and a gene AraGWAS does not have are `NotFoundError` saying why; and `locus_plant_ontology` refuses the eight organisms Planteome names by ids this server does not use (`OrganismNotSupported`) instead of answering "0 annotations". The rest are fixes and tests: a body of the wrong shape is a typed error and is never cached, and every live test runs nightly.

- **`blast_sequence` reports a search still queued at `max_wait` as
  `UpstreamUnavailableError` with its RID, not `NotFoundError`.** NCBI still
  has the search, so nothing is missing; `NotFoundError` told a client the
  record did not exist (live 2026-09-30: an RID still WAITING after 720 s). An
  RID NCBI no longer knows (Status=UNKNOWN) is still `NotFoundError`. The tool
  description and the BLAST prompt say so. The live BLAST test now has its own
  timeout covering its 720 s wait, so the nightly's 240 s per-test cap no
  longer kills it before its hit-count check.

- **A merged UniProt accession is "not found" and names the entry it merged
  into; a demerged one names where it went.** UniProt answers a merged
  accession with a 303 to its successor, the inactive record as the body (its
  FASTA: a 303 with no body), so `resolve_locus_to_uniprot` and
  `fetch_sequence` raised an untagged "HTTP 303" error. The reason also read a
  key UniProt does not send, so a demerged entry lost its successors. Q15086
  is now `NotFoundError` "(MERGED into P04637)", P01028 "(DEMERGED into
  P0C0L4, P0C0L5)". `request_with_retry` takes `see_other_ok`, like
  `no_content_ok`, for an upstream whose 303 carries its answer.

- **A 403 that is not a rate refusal is `UpstreamUnavailableError`
  (`status=403`), not an untagged error.** This server sends no credentials,
  so such a 403 is the upstream refusing to serve it (a firewall, an IP block,
  gated access). Untagged, it read as a regression to the nightly live run:
  on 2026-09-30 Planteome answered a GitHub runner with Apache's 403 page
  while answering this host, and those were all three of the night's
  regressions. It is still not retried; an unmapped 400 stays
  `PlantGenomicsError`, since it says our request was wrong. The KEGG bridge
  keeps `status` when it wraps an Ensembl outage; it rebuilt the error from
  its message and dropped it.

- **`aragwas_associations` says "not found" for a gene AraGWAS does not
  have, not "upstream unavailable".** AraGWAS answers an unknown gene with an
  HTTP 500 on every per-gene endpoint, so a never-issued AGI such as AT1G99990
  was reported as an outage after three retries. When the first page fails
  with a 500, AraGWAS's gene search now decides: no gene with that exact id is
  `NotFoundError`; a listed gene, or a search that fails too, keeps the
  outage. `UpstreamUnavailableError` carries the HTTP `status` its retries
  ended on.

- **`locus_plant_ontology` no longer answers "0 annotations" for genes it
  cannot see.** Planteome names genes by this server's locus ids for
  Arabidopsis, rice, wheat and tomato only; the other eight organisms it holds
  under other ids (maize v4, barley v2, grape `VIT_`, sorghum `Sobic`, protein
  accessions), so every gene there answered an empty list. Those organisms are
  now `OrganismNotSupported`. Wheat and tomato genes are also matched through
  Planteome's transcript labels (`TraesCS6D02G130400.2`, `Solyc01g005000.2.1`),
  which the gene id alone did not reach (tomato: 0 → 27 annotations for
  Solyc01g005000); tomato's SL4.0 version is dropped before asking. A gene
  Planteome has no record of is `NotFoundError`, not an empty list.

- **`uniprot_entry_members` says "not found" for an entry that does not
  exist.** UniProt's search answers a never-issued InterPro, Pfam or PANTHER
  accession with no hits, the same page as a real family with no members in
  the organism, so the tool answered "0 members" for both. An empty page now
  asks InterPro whether the entry exists: if not, it is `NotFoundError`; if
  so, "0 members" stands.

- **A deleted, merged or demerged UniProt accession is "not found", with
  UniProt's reason.** UniProt answers such an accession with a 200 whose
  entry is `Inactive` and carries no protein, so `resolve_locus_to_uniprot`
  answered it as found with no name, gene or organism. It now raises
  `NotFoundError` naming the reason (for example `DELETED: Not part of a
  reference proteome`, or the accessions a merged entry went into). An
  accession that was never issued is still a 404.

- **UniProt search, UniProt entry members and ThaleMine refuse a page with an
  unreadable row instead of storing it.** A UniProt search row that was not
  an object leaked a raw `TypeError` (first row) or `AttributeError` (a later
  row, in whichever reader reached it). `uniprot_entry_members` skipped such
  rows and answered none of UniProt's stated total as a complete page.
  ThaleMine dropped rows that were not lists, so a page of them was stored
  and read as "no such gene". Each page is now checked before it is stored,
  and a bad page is asked for again on the next call.

- **Three backends that keep their own cache no longer store a body they
  cannot read.** UniProt's FASTA fetch returned any 200 as the sequence with
  its header lines dropped, so `{}` or an empty body was stored and sent to
  BLAST by `consensus_homologs` for the whole cache lifetime; it now goes
  through the shared cache, which asks once more for a body that is not a
  FASTA record and stores nothing. UniProt's accession lookup stored `{}`
  and answered `primaryAccession: ''`; AlphaFold stored a list whose rows
  were not objects and then failed every call with a raw `AttributeError`.
  Both now refuse such a body before storing it. UniProt answers a deleted
  entry's FASTA with an empty 200 (checked live); a FASTA that stays
  unreadable is now "no sequence" only when the entry itself says it is
  inactive, and otherwise an upstream failure.

- **The check that a failed call is asked again now covers every tool.** It
  counted a failure only when the tool raised, and passed a call that made
  any request at all. So the eight batch tools, `gene_report` and
  `analyze_locus_synth`, which report a failed call inside their answer, and
  `kegg_pathways`, whose stored first answer led on to a fresh second
  request, passed it even with a bad body stored for the whole cache
  lifetime. It now also reads failures the answer reports, and requires the
  repeated call to ask every URL the failed one asked.

- **PlantCyc's answer to an unknown frame is checked live.** A `getxml` 404
  fails the call as an outage, which is safe only if PlantCyc answers a frame
  it does not have with a 404 rather than an empty 200 document. Local hosts
  cannot see PlantCyc behind its bot challenge; from the GitHub runner the
  answer is a 404. A live test now holds it.

- **Every test of a refused body also asks again and gets the answer.** Twelve
  tests of a 200 body the tools refuse (AraGWAS, Ensembl lookup, sequence,
  xrefs, region and variation, InterPro, 1001 Genomes, OrthoDB, Planteome)
  stopped at the error, so they passed with the refused body stored and
  served back for the whole cache lifetime. Each now serves the bad body
  twice, then a good one, and checks the next call returns it.

- **A tomato transcript or protein id in Ensembl's spelling is found.**
  Ensembl names SL4.0 tomato features by type: genes `gene-Solyc…`,
  transcripts `mRNA-Solyc….1.1`, proteins `CDS-Solyc….1.1`. The `gene-`
  prefix was put in front of every id, so the canonical transcript
  `ensembl_plants_lookup_locus` returns, and the protein id `get_sequence`
  returns, went out as `gene-mRNA-…` and `gene-CDS-…` and were "not found".
  They are now sent as given. A bare `Solyc….1.1` is still not an id
  Ensembl knows.

- **The Ensembl lookup and xrefs answers are checked for every organism.**
  The keys those answers may leave out, because they are copied from
  Ensembl's record, were listed from one Arabidopsis and one rice gene. A live
  test now runs both tools on one gene per organism, twelve in all, and fails
  on any declared key a record lacks that the list does not name.

- **An upstream outage in a live test is the upstream's, not a regression.**
  Seven live test calls used `client.get` directly, so an outage reached the
  nightly without the `[UpstreamUnavailableError]` tag it classifies on:
  Ensembl's 500 failed the no-release check as `assert 500 == 200`, and a
  STRING hiccup as `JSONDecodeError`, both reported as our regressions. They
  now go through `_http.request_with_retry`, which retries and tags an outage.
  A new test scans every test module for a raw HTTP call; the two outage
  probes that must read a raw answer are named with their reason.

- **A 404 is an outage, not a missing gene, unless the upstream says so.**
  Every 404 was `NotFoundError`, so 23 calls whose identifier travels in the
  query or body told the caller their gene or protein does not exist whenever
  the route itself was missing. They include UniProt search (behind seven
  tools), QuickGO, Planteome, Europe PMC, OrthoDB, ATTED-II, Gramene,
  PANTHER, ThaleMine, g:Profiler, BLAST, the Ensembl batch lookup and the
  release probes. A 404 is now retried and raised as `UpstreamUnavailableError`
  quoting the page. The seven upstreams that do answer an unknown identifier
  with 404 (AlphaFold, PDBe, KEGG, JASPAR, UniProt accession fetch, STRING,
  BAR's aliases) are read as a miss only when the body is that upstream's own
  miss answer, each checked live against the same upstream's missing-route
  page. PlantCyc `getxml` frames are named by PlantCyc itself, so a 404 there
  now fails the call as an outage instead of silently dropping a reaction or
  pathway.

- **A tomato gene id in Ensembl's own spelling is found.** Ensembl names
  SL4.0 tomato genes `gene-Solyc…`, and `ensembl_plants_lookup_locus`
  returns that as `id`, but every Ensembl tool prefixed `gene-` again, so
  that id fed back came out a false `NotFoundError` from lookup, xrefs,
  sequence, paralogs and the batch lookup. An id already carrying the
  prefix, in any case, is now sent once prefixed; the bare `Solyc…` locus
  works as before.

- **A protein with a stop symbol is not an answer.** During an Ensembl
  incident on 2026-09-29, `get_sequence` passed on what `/sequence` served:
  AT1G01010 at 430 aa (the protein is 429; its CDS is 430 codons with the
  stop) and, for another gene, a wrong-frame protein strewn with `*`. No
  Ensembl Plants protein holds a `*`: 0 of 694,618 in the current protein
  FASTA of all 12 organisms. A requested protein with one is now asked for
  once more, never stored, and raised as `UpstreamUnavailableError`. A
  wrong-frame protein is as long as the real one, so its length would not
  have told it apart; a wrong residue without a stop is still not caught.
  An empty, null or non-string `seq`, of any type, is refused the same way
  rather than relayed as a 0-length answer.

- **A Phytozome 404 is an outage, not a missing gene.** BioMart answers a
  locus it lacks with 200 and its header line alone, but a 404 was mapped to
  `NotFoundError`, so while every BioMart path answered Apache's own 404 page
  (2026-09-29, site root 200), `phytozome_lookup_locus` told callers
  that AT1G01010 does not exist. Every 404 is now retried and raised as
  `UpstreamUnavailableError` quoting the page. A wrong URL of ours answers 404
  too, so on an outage the live tests ask BioMart directly, at a URL written
  in the test: down there too is a skip listed by the nightly, up is a
  failure the nightly classes a regression. The outage itself is JGI's.

- **Every live test runs nightly.** Per PR, `live-smoke` runs only the ARF
  `verify_genes` pair; the other 105 of the 107 live tests ran in no CI
  job, so a live-only break went unseen until someone ran them by hand. The
  new `live-nightly` workflow runs the whole suite with the live gate set,
  once a day and on a PR that changes it, with a 240 s cap per test. A full
  pass took 25 min on 2026-09-29, and 12 of its 16 failures were
  upstream-side (Ensembl 500, Europe PMC 503, a PlantCyc challenge page,
  NCBI BLAST past the cap), so `scripts/classify_live_failures.py` classes
  each failure from the JUnit report and fails the run only on a
  regression; upstream-side failures, and skips by reason, are listed in the
  job summary. A run that did not complete fails on its own, as does one in
  which pytest did not see the live gate set (`tests/conftest.py` records the
  value in the JUnit report). Not a required check.

- **The output-contract check accepts `ensembl_region_query` rows as Ensembl
  sends them.** The rows are Ensembl's records copied as sent, but the check
  exempted only the three fields the Arabidopsis gene fixture lacked, so
  every other declared field a live row leaves out read as a broken answer:
  tomato and most rice genes carry no `external_name`, and exon and CDS rows
  of every organism probed carry no `biotype`, `external_name` or
  `description` (live, 2026-09-29). The live tomato test failed on it. The
  exemption is now every `RegionFeature` field. Tool answers are unchanged;
  the published schema already made these fields optional.

- **An unknown locus is a `NotFoundError` from BAR and 1001 Genomes, and a
  JSON API's unreadable 200 is an `UpstreamUnavailableError`.** BAR answers
  a miss with its `{"wasSuccessful": false, "error": ...}` envelope, on a 200
  from eFP and on a 400 from AIV and ThaleMine; the 200 was a
  `NotFoundError` and the 400 a plain `PlantGenomicsError`, so
  `bar_aiv_interactions` on an unknown AGI or rice locus and
  `bar_gene_summary` on a non-Arabidopsis locus read as a broken request.
  1001 Genomes answers an unknown transcript with
  `400 {"errors":[{"code":202,"message":"Gene identifier not found: ..."}]}`,
  which is now a miss in `arabidopsis_natural_variation`. Any other 400 from
  either stays a `PlantGenomicsError`. BAR's envelope is a miss only with
  one of its five miss messages, at any status; with any other error it was
  also read as "not found", and on a 200 stored for the hour, so it is now
  asked for again, never stored, and an `UpstreamUnavailableError` if it
  repeats. A 200 whose body is not JSON was a
  plain `PlantGenomicsError`; PANTHER sent non-JSON 200s in two live runs
  (2026-09-27, and -28 with an empty body on every call), and the live check
  read that as a regression. It is now an `UpstreamUnavailableError` (still a
  `PlantGenomicsError`), and the check's direct probe counts a 200 that is
  not JSON as down, where an empty 200 read as up.
- **AraGWAS, InterPro, Europe PMC and PDBe no longer drop rows they cannot
  read.** Each reader skipped a row that was not a JSON object, so an answer
  held fewer associations, domains, papers or structures than the upstream
  sent with nothing to say so, and PDBe answered "no structures" when every
  row was unreadable; an AraGWAS or InterPro page without its `results` list
  read as zero rows. Such a page is now refused before it is stored: asked
  for once more and then an `UpstreamUnavailableError` (PDBe, which caches
  by hand, raises its existing "unexpected payload" error). Every live row
  of the four is an object (probed 2026-09-28).
- **Five tools check an answer before caching it, not after.**
  `ensembl_plants_assembly`, `ensembl_plants_paralogs`, `gene_tree_members`,
  `locus_plant_ontology` and `locus_go_annotations` read their rows or count
  after the answer was stored. A region without a length, a repeated name, a
  paralogue in another species, a leaf without its gene or taxon, or a
  missing `numFound` / `numberOfHits` then failed every call for the cache
  lifetime without asking the upstream again. Each is now read in the
  answer's shape: asked for once more, never stored, and an
  `UpstreamUnavailableError` if it repeats. QuickGO also requires its
  `results` list, which it always sends (live, 2026-09-28); a body without
  one read as no annotations.

- **`examples/arf_family/` re-run at `1.28.0` (`12a5ec6`).** Same 64 calls
  over the same 114 genes, against the release; every call's ok, error and
  expected counts match the `1.27.0` run's, and no run was discarded. No
  answer is over 47,000 characters: the largest is 44,985 (`gene_report` on
  `AT1G19850`), and AraGWAS's 11,596 tokens, where at `1.27.0` all 22
  Arabidopsis AraGWAS answers and 10 of 114 reports were over the cap. The
  runner's rows fall from 15 to 8, all locus-level errors; 39 of the 43
  hand-logged gap rows stay closed. The figure now plots each call's largest
  answer against the 47,000-character line. `upstream_release` read all 8
  backends before and after the walk and none changed or went unread.

- **Every tool answer the test suite produces is checked against the tool's
  published `outputSchema`.** The unit tests call the backend functions
  directly, so no test compared an answer with the schema a client validates
  it against, and the nightly mutation run kept 377 mutants that rename an
  output key. For every test, the functions `server._dispatch` routes the 49
  single-call tools to are wrapped: each answer must validate and carry every
  key its schema declares, except keys listed with a reason (Ensembl fields
  passed through, keys written only under an organism filter, not-found
  echoes). A run of the whole suite fails if any tool's answers went
  unchecked. Surviving mutants fall from 2,289 to 2,085 (188 of the 377
  renamed keys killed; mutmut 3.7.0 at `d4c4f32` and at this change). Eight
  Ensembl lookup fixtures now carry `species`, which the live endpoint always
  sends. Test-only: no tool's behaviour changes.

- **`aragwas_associations` rows are tested field for field.** The row list
  has no per-key schema, so the check above cannot see inside it, and 51
  mutants that rename a row key or the AraGWAS key it is read from survived.
  A verbatim live row (AT1G01060) is now projected and compared with the
  whole expected row, written out by hand; a live-gated test checks that the
  16 fields AraGWAS sent on all 200 rows probed are filled on a real page.
  New tests also pin the page cap, the next-link truncation rule, the
  Accept header and timeout sent, and the fields of the unsupported-organism
  error. Each of the 78 targeted mutants now fails a named test. Test-only.

- **`alphafold_structure` answers are tested whole, through the tool.** The
  no-model tests called the accession-level helper, which the schema check
  above does not wrap, and read two or three keys, so 20 mutants renaming a
  key of the no-model answer survived, and 8 reading the model date or
  description under another name. The found, 404 and empty-array answers now
  go through the tool's own function and are compared whole; new tests also
  pin per-accession caching, the locus and organism passed to UniProt, and
  the method, Accept header and timeout sent. Live-gated tests check every
  field of a real model is filled and that an accession with no model
  (Q8WZ42, a live 404) answers `found=false`. 43 of the 47 targeted mutants
  now fail a named test; the other 4 are equivalent (defaults that match, and
  httpx upper-casing the method). Test-only.

- **Fixed: `vep_annotate` no longer promises PolyPhen.** Its description, its
  own docstring and the README said each coding-missense row carries
  SIFT/PolyPhen. Ensembl runs PolyPhen for human only ("Human only", VEP
  options page), and 0 of 10 missense consequences checked live in
  Arabidopsis and rice carried it, against 10 of 10 with SIFT, so
  `polyphen_prediction` and `polyphen_score` are always null here. They now
  say so; the fields stay, so the schema is unchanged. A live-gated test
  checks a plant missense has SIFT and no PolyPhen.

- **`locus_variants` and `vep_annotate` answers are tested whole.** Their row
  lists have no per-key schema and the tests read four or five keys, so 45
  mutants renaming a row key or the Ensembl key it is read from survived,
  and 15 misreading the VEP entry's own fields. A verbatim live variant row
  and VEP answer (AT1G01010, 1:3767 A/G) are now compared whole; new tests
  also pin the lookup arguments, each missing coordinate, the caller's
  `limit`, and the Accept header and timeout sent. Live-gated: every field of
  every variant row at AT1G01010 is filled. 76 of 86 targeted mutants now
  fail a named test; the other 10 are equivalent (PolyPhen is never sent,
  argument defaults match, and no Ensembl 400 on these endpoints says "not
  found").

- **`entry_members` answers are tested whole, with an unreviewed member.**
  Every mocked member was a hand-made reviewed hit named by
  `recommendedName`, and the request's own parameters were never read back,
  so mutants that judge an unreviewed entry reviewed, drop the
  `submissionNames` fallback, or rename `format`/`fields`/`size` survived.
  Two verbatim live hits now go through the tool: C0LGF4 (reviewed) and
  Q9ZVD4 (unreviewed, named only by submission names, as 44 of 500
  unreviewed Arabidopsis entries sampled are). The whole answer, the
  request's parameters, caching, the page-size clamp, and the method,
  Accept header and timeout are pinned. A live-gated test pages PF00069 in
  Arabidopsis and checks every member is named and both kinds appear. 66 of
  99 mutants in `_member` and `entry_members` now fail a named test; the
  other 33 are equivalent or reach only error text. Test-only.

- **Fixed: a 200 whose body is not JSON is a typed error from every backend.**
  PANTHER, UniProt (search, accession fetch, entry members), AlphaFold, PDBe,
  JASPAR, ThaleMine and g:Profiler read the body with `resp.json()`
  themselves, so an empty, truncated or plain-text 200 reached the caller as
  `Expecting value: line 1 column 1 (char 0)`, with no service and no error
  class; PANTHER sent one live on 2026-09-27. They now read it through the
  shared parser, which names the service (`PANTHER geneinfo returned
  non-JSON: …`); an HTML page on a 200 was already retried. The batch
  lookup's hand-written copy of that parser is gone. A test fails if any
  module but `_http` calls `.json()`, and each of the ten reads is tested
  with a body that is not JSON and then one that is.

- **Fixed: a 200 whose JSON is the wrong shape is a typed error from every
  tool.** A JSON array, string, number or `null` where an object was expected
  reached `.get` and leaked `'list' object has no attribute 'get'`, with no
  service and no error class, from 13 tools: UniProt search (behind
  `resolve_locus_to_uniprot`, `locus_go_annotations`, `alphafold_structure`,
  `experimental_structures`, `interpro_domains`, `tf_binding_motifs` and two
  batch forms), `entry_members`, and the Ensembl locus lookup (behind
  `get_sequence`, `locus_variants`, `analyze_locus_synth` and `gene_report`).
  `ensembl_plants_lookup_locus` answered the stray value itself, breaking its
  schema. Each now names the service (`UniProt search returned unexpected
  payload: list`). The parsed body is typed `object` rather than `Any`, from
  the shared parser through every backend's fetch helper, so mypy refuses an
  unchecked read in new code, and a test fails if a helper hands the body on
  as `Any` again. A test drives all 56 tools with each such body.

- **Fixed: one bad body no longer fails the same call for the whole cache
  TTL.** Most backends stored a parsed body first and checked its shape after,
  so one wrong-shaped 200 was served back as the same error for ten minutes
  without asking upstream again: 24 of 56 tools, plus PlantCyc's unparseable
  XML and Phytozome's `Query ERROR`. Each backend now states the shape it
  expects to `cached_get`, which checks it before storing, asks once more,
  and raises `UpstreamUnavailableError` (`… answered 200 twice without a
  readable result (row 0 is int, not an object)`) if the second body is bad
  too; backends that cache by hand check before they store. A "no record"
  answer is still cached. The shape now covers rows: `vep_annotate` answered
  `found: false` for a variant whose rows were not objects,
  `string_interactions` answered zero partners, and `get_gene_xrefs`, its
  batch form and `ensembl_region_query` returned rows that broke their
  schema. Also corrected: BAR's non-object body was "not found", JASPAR's
  release and search reads answered "not found" or `[]` for one, and Gramene
  and `locus_variants` skipped bad rows silently. A test makes every tool's
  failed call twice and fails if the second never reaches upstream.

- **Fixed: an overloaded InterPro is an outage, not a missing protein.**
  InterPro answers an absent protein with 204, but its overloaded database
  with `{"Error":1040}` (MySQL "too many connections") on a 404 or a 200.
  `interpro_domains` read the 404 as `NotFoundError`, telling a caller the
  protein had no InterPro record, and stored the 200 before finding it had no
  count, so the same call failed for the whole TTL. The 404 is now retried
  and raises `UpstreamUnavailableError` quoting the body (`_http`'s new
  `retry_404_pattern`, opt-in and body-matched like `retry_403_pattern`); the
  200 is asked once more and never stored. The live-smoke check read the same
  episode as a regression (three runs in a row on 2026-09-28): its probe of
  InterPro now reads the error body as down at any status, so an InterPro
  overload is a skip with a warning, like a PANTHER timeout.

- **Fixed: an object missing the fields a backend reads is no longer stored
  or served as an answer.** A 200 of `{}`, or InterPro's `{"Error":1040}`,
  passed the "is an object" check. `ensembl_plants_lookup_locus` returned it
  as its answer, which its own schema rejects, and `get_sequence`,
  `locus_variants` and the synthesis tools built on the lookup then failed on
  it for the whole cache TTL without asking Ensembl again; AraGWAS read its
  count only after storing the page, with the same result. The Ensembl lookup
  now requires the `id` and `species` every live record carries, and AraGWAS
  (like InterPro, through the new `_http.expect_count`) requires its integer
  count, both before the store: such a body is asked for once more, never
  stored, and a second one is `UpstreamUnavailableError`. `{}` is now among
  the bodies every tool is driven with.

- **Fixed: a body missing what every answer states is no longer read as an
  answer or as "not found".** Driven with `{}`, 17 of the 38 single-backend
  tools answered it or raised `NotFoundError`. UniProt's search read it as
  zero hits (the six tools that start from a locus's UniProt accession),
  PANTHER as an unmapped gene, OrthoDB as no ortholog group, Phytozome as a
  missing locus, and 1001 Genomes, BAR, ATTED, JASPAR and KEGG as a record
  with nothing in it. Each backend now requires what its live answers
  carry, hit or no hit (probed 2026-09-28): UniProt a `results` list, PANTHER
  `mapped_genes` or `unmapped_list`, OrthoDB `status: "ok"` (with its
  `data` for a group), Phytozome its header line, 1001 Genomes `regions` and
  `data`, BAR a boolean `wasSuccessful` with its data or its error, ATTED a
  `result_set` or an `error`, JASPAR `matrix_id` or `results`, KEGG lines
  of the form it answers. A body without it is an error that is not stored.
  Live answers, including every "no record" form, are read as before.

- **The BLAST submission, the OrthoDB group, Planteome annotations and the
  InterPro and PDBe tool paths are tested value for value.** These were the
  nightly mutation run's last high-priority survivors: no test read the form
  BLAST posts to NCBI, three OrthoDB group fields and six Planteome fields
  could be read under another name as null, and the InterPro and PDBe tests
  called the accession helper rather than the tool, so the locus and
  organism handed to UniProt, InterPro's page cap and PDBe's not-found
  answers went unchecked. Fixtures are the live answers of 2026-09-28, and
  live tests check that every field read is still sent. Of 127 mutants
  applied to these functions, 107 now fail a named test and 14 are
  equivalent (a default equal to the one passed, a re-cased HTTP method, a
  self-consistent cache key, InterPro's count label behind a page shape that
  refuses the page first); the other 6 are on lines that no longer exist.
  `blast.submit` no longer repeats `blast_sequence`'s defaults. No tool's
  behaviour changes.

## v1.28.0 — 2026-09-27

**56 tools / 23 backends** — no new tool. A minor release rather than a patch: `aragwas_associations` answers 25 rows by default and gains `limit`, and `gene_report` leaves abstracts and GO `withFrom` out of its sections (**Behaviour change** for both), so neither answers over Claude Code's 25,000-token default cap by itself.

- **`aragwas_associations` answers 25 rows by default and takes `limit`
  (1–100) — Behaviour change.** It used to follow up to 4 upstream pages to
  100 rows, and every Arabidopsis answer in the ARF dossier was then
  36,000–40,000 tokens, over Claude Code's 25,000-token default cap on a
  tool result by itself (22 of 22 loci; `count_tokens`). Rows still come
  strongest first, one upstream request per answer, and `next_cursor`
  resumes at the first row not returned; a cursor from an earlier call
  still works. `limit=100` gives the old answer.

- **`gene_report` leaves abstracts and GO `withFrom` out of its sections —
  Behaviour change.** Its Markdown lists each paper's title, authors and ids
  and each GO term with its evidence code, and never read either. With them,
  10 of the ARF dossier's 114 reports were over Claude Code's 25,000-token
  default cap on a tool result and 62 over its 10,000-token warning. Live,
  the `AT1G19850` report falls from 30,253 to 21,868 tokens (`count_tokens`;
  without abstracts alone it was 24,776). Every GO row is still fetched, as
  the Markdown groups them before its `top_n` cap. The sections say what was
  left out (`abstracts_included: false`, and a new `with_from_included`
  on GO answers), and `locus_literature` and `locus_go_annotations` still
  return both by default.

- **The ARF dossier measures one answer, not one batch call on the wire.**
  Its oversize check flagged batch calls over 200 kB on the wire, where
  every payload travels twice (as `structuredContent` and as a JSON text
  copy; a client reads one of the two). Each locus's answer is now measured
  as a client reads it, against 47,000 characters (the 25,000-token cap at
  the fewest characters per token counted, 1.88), and each call row records
  `max_answer_chars`. A batch is the sum of the answers its caller asked
  for; over the cap, Claude Code saves a result to a file rather than
  dropping it.

- **`live-smoke` tells an upstream outage from a regression.** Its 4
  failures in 60 runs were all `[UpstreamUnavailableError]` (PANTHER
  timing out 3 times, UniProt answering 503 once), each needing a manual
  re-run. When every failure in the live `verify_genes` check is that class
  and a direct request to the failing tool's backend fails too, the check
  is skipped and the job raises a warning naming the backend. If the
  backend answers directly, or anything else failed, it stays red. The
  probe URLs are written in the test, not imported from `src/`, so a
  server regression cannot also break the probe
  (`tests/_live_outage.py`); `verify_genes.verify_flags` keeps each failed
  call's tool and error class as fields.

- **`examples/arf_family/` re-run at `1.27.0` (`e43b45a`).** Same 64 calls
  over the same 114 genes, against the release; every call's ok, error and
  expected counts match the `1.26.0` run's.
  39 of the 43 hand-logged gap rows are closed (1 by this run):
  `provenance-null-rate`. Calls with no
  `upstream_version` fall from 42 to 34 of 64, `panther_family` (`19`) and
  `orthodb_orthologs` (`v12`) now stating one on all 114 answers. The other
  8 tools' backends state no release on a response; `upstream_release` read
  all 8 before and after the walk and none changed or went unread
  (`raw/_upstream_release.json`). Three earlier runs of the commit were
  discarded (an Ensembl HTTP 500 on the closing release read, a run stopped
  for low memory, PANTHER read timeouts on 47 loci), as the page records.

## v1.27.0 — 2026-09-26

**56 tools / 23 backends** — one new tool, `upstream_release`; `panther_family` and `orthodb_orthologs` now report `upstream_version` (null before), OrthoDB is pinned to `v12`, and always-null `upstream_version` descriptions name their `upstream_release` backend.

- **New tool `upstream_release`.** The release a backend's own endpoint
  calls current, for the backends whose answers state none (their tools'
  `upstream_version` stays null): Ensembl (`/info/eg_version`, e.g. `63`),
  STRING (`/api/json/version`, `12.0`), QuickGO (the GO annotation load date
  and the GO ontology date), JASPAR (the newest active release; several are
  active at once) and KEGG (the pathway and genes last-update dates; KEGG has
  no release number). PDBe, AraGWAS and Europe PMC publish no data release:
  `release` is null and `reason` says why. It is a separate request, so it is
  not proof of the release that answered any one call and is never copied into
  `upstream_version`; read it before and after a run, and equal values mean no
  release changed in between. Never cached. Every always-null
  `upstream_version` description now names its `upstream_release` backend.
- **`panther_family` reports its release.** Every PANTHER answer, mapped or
  not, states `search.product.version` (`19`); `upstream_version` was null.
- **`orthodb_orthologs` is pinned to OrthoDB `v12`** (was `/current/`, which
  answers the same today), and reports `v12` as `upstream_version`. `/v11/`
  answers with different group ids and an unknown release is refused, so the
  pin selects the data; it moves only when `ORTHODB_RELEASE` is bumped.

- **`examples/arf_family/` re-run at `1.26.0` (`75576d0`).** Same 64 calls
  over the same 114 genes, against the release; every call's ok, error and
  expected counts match the `1.25.0` run's.
  38 of the 43 hand-logged gap rows are closed (1 by this run):
  `ensembl_plants_assembly` lists Arabidopsis's 7 top-level regions and
  their lengths in one call (chromosome 1: 30,427,671, the length the
  enumeration's region walk read from a refusal), and
  `ensembl_region_query` answers each at a start equal to its length and
  refuses one base past it, for all 7 (`probe_gaps.py` now records those
  14 calls in `raw/_probe_rerun.json`). Locus-level errors 62, as on the
  last run.

## v1.26.0 — 2026-09-26

**55 tools / 23 backends** — one new tool, `ensembl_plants_assembly`; no existing tool changes its output (`ensembl_region_query` changes only its description).

- **New tool `ensembl_plants_assembly`.** An organism's Ensembl assembly
  (`/info/assembly`): name, GCA accession, date and karyotype, and every
  top-level seq-region with its length and coordinate system, karyotype
  regions first, the rest longest first (`limit` 100, max 2000; soybean has
  1,190). The dossier's region walk learned names and lengths only from
  `/overlap/region` refusals ("No slice found for location 6:1-4000000";
  "Cannot request a slice whose start (32000001) is greater than 30427671
  for 1."); the names this tool lists are the ones `ensembl_region_query`
  takes, and a start past a listed length is the one it refuses (an end
  past it is answered). `in_karyotype`, not the coordinate-system label,
  says which regions are chromosomes: tomato's, barley's, grape's and
  Medicago's are all `primary_assembly`. `organism` is required, with no
  default: it is what the tool is about, so a call that forgets it is
  refused rather than answered with Arabidopsis's assembly (every other
  tool's `organism` still defaults to `arabidopsis_thaliana`).
  `ensembl_region_query`'s description now points here.

- **`examples/arf_family/` re-run at `1.25.0` (`6cf5408`).** Same 64 calls
  over the same 114 genes, against the release; every call's ok, error and
  expected counts match the `1.24.0` run's.
  37 of the 43 hand-logged gap rows are closed (1 by this run):
  `ensembl_plants_paralogs` answers AT1G19850 with 24 paralogues, the 22
  other Arabidopsis loci in `genes.tsv` among them, so a paralog closure
  no longer stops at 6 loci. Locus-level errors 62, as on the last run.
  A first run of the same commit was discarded after 47 of its
  `panther_family` answers timed out, while minutes later PANTHER answered
  the 25 rice requests, sent at once outside the server, each in under 2
  seconds.

## v1.25.0 — 2026-09-26

**54 tools / 23 backends** — one new tool, `ensembl_plants_paralogs`; no existing tool changes its output (`gramene_homologs` changes only its description).

- **New tool `ensembl_plants_paralogs`.** The paralogues Ensembl Compara
  (plants) records for a locus (`/homology`, `type=paralogues`), closest
  first, each with its `type`, the `taxonomy_level` of the duplication,
  `perc_id`/`perc_pos` and `protein_id`. `gramene_homologs` carries Gramene
  v69's projection of Compara, which keeps `within_species_paralog` and
  drops `other_paralog` (Ensembl's "ancient paralogues", inferred across a
  super tree), so AT1G19850 had no paralog there at all; here it has 24,
  every other Arabidopsis ARF the dossier found among them. The description
  says a paralogue list is not a family list (an acyl-CoA
  N-acyltransferase-like gene is an `other_paralog` of the ARFs) and that
  an empty list is not proof of a single-copy gene. Compara answers the
  same empty `data` for an unknown id and for a real gene it keeps no
  homology for (a non-coding gene), so the tool asks `/lookup/id`: unknown
  is a not-found error, known is `found=false`. `batch_locus_call` takes it.
  `gramene_homologs`' description now points here for paralogs.

- **README breakdowns sum to the tool count.** The second breakdown lacked
  the "2 member lists" #130 added to the first, so it summed to 51 under a
  stated 53; a test now checks both stated counts and both sums against
  the server's tools.

- **`examples/arf_family/` re-run at `1.24.0` (`55dc6ca`).** Same 64 calls
  over the same 114 genes, against the release.
  36 of the 43 hand-logged gap rows are closed (4 by this run):
  `atted_coexpression` scores every rice neighbour under `LSmr` (50 of 50)
  as well as every Arabidopsis one under `z`; no `string_interactions`
  partner carries `accession` (0 of 1573); every description that offers
  a link says no tool fetches it; and `panther_family`'s schema documents
  its null family fields. `probe_gaps.py` now records the live
  descriptions of `atted_coexpression`, `panther_family`, `jaspar_motif`
  and `bar_aiv_interactions`. Locus-level errors 62 (63 on the last run;
  the KEGG ID-bridge timeout did not recur). A first run of the same
  commit was discarded after all 48 of its Arabidopsis and rice PANTHER
  answers timed out, while PANTHER itself answered a direct request with
  HTTP 500.

## v1.24.0 — 2026-09-25

**53 tools / 23 backends** — no new tool. A minor release rather than a patch: `atted_coexpression` and `gramene_homologs` change shape (**Behaviour change**), and `string_interactions` partners drop the `accession` deprecated in 1.22.0 (**Breaking**).

- **`atted_coexpression` neighbours carry a score in every species.
  Behaviour change.** ATTED-II names each release's index in
  `result_set[0].type`: `z` for Arabidopsis (`Ath-u.c4-0`), `LSmr` (a logit
  score) for the rice, maize, tomato, soybean, grape and Medicago releases.
  The tool read only `z`, so outside Arabidopsis every neighbour's score
  was null (live, 5 of 5 rice neighbours). Each neighbour now has `score`
  under the declared index, and the response names it in `score_type`;
  `z_score` stays, null unless the index is `z`. A result set that declares
  no index, or a row without the declared key, raises. `consensus_partners`
  reads `score`, so non-Arabidopsis coexpression now counts toward
  consensus.

- **`gramene_homologs` keeps syntenic orthologs and counts what a filter
  leaves out. Behaviour change.** The `homology_type` filter was a list of
  four category names, so `syntenic_ortholog_one2one` and
  `syntenic_ortholog_many2many` matched neither `ortholog` nor `paralog`
  and were dropped without a sign (AT2G28350: 2 + 2 rows). A category now
  passes when its name contains the filter word, and the new
  `excluded_categories` counts the rows each left-out category held
  (wheat's `homoeolog_one2one` appears only under `all`), so kept plus
  excluded is everything Gramene sent. An unknown `homology_type` passed
  to the Python function raises `InvalidArguments`; it used to mean `all`.

- **`string_interactions` partners no longer carry `accession` (#133).
  Breaking.** Deprecated in 1.22.0: it was always `string_id` again, a
  STRING id. Read `string_id`. The result-level `accession`, the UniProt
  accession queried, is unchanged.

- **Descriptions say which values are links and which nulls are answers.**
  Every tool description that offers a URL, logo or image now says no tool
  on this server fetches it (`tf_binding_motifs`, `jaspar_motif`,
  `resolve_locus_to_uniprot`, `locus_literature`, `bar_aiv_interactions`),
  held by a test over all tools. `panther_family`'s `found` means PANTHER
  mapped the locus; a mapped locus can have a null family and subfamily,
  which is PANTHER's answer.

- **`examples/arf_family/` re-run at `1.23.0` (`9054886`).** Same 64 calls
  over the same 114 genes, against the release.
  32 of the 43 hand-logged gap rows are closed (2 by this run): `locus_literature` hits carry one
  type per kind of value on all 358 hits (#134), and `gene_tree_members`
  takes the `gene_tree_id` that `gramene_homologs` hands back, 187 members
  for the ARF tree (#130; `probe_gaps.py` now asks it). Locus-level errors
  63 (62 on the last run); the one new error is an Ensembl read timeout on
  the KEGG ID bridge for a locus that answered before. A first run of the
  same commit was discarded after 45 PANTHER read timeouts; the same loci
  answered through the same server minutes later.

## v1.23.0 — 2026-09-25

**53 tools / 23 backends** — one new tool, `gene_tree_members` (#130). A minor release rather than a patch: `locus_literature` hit fields and the `gene_report` dossier when Ensembl is down change shape (the entries marked **Behaviour change** below).

- **New tool `gene_tree_members` (#130).** `gramene_homologs` returns a
  `gene_tree_id` on every homolog, and until now no tool took one back. The
  new tool lists a tree's member genes from Ensembl Compara (plants): locus,
  protein id, species, taxid and organism. `target_organism` keeps one
  organism's members. Barley is matched on the subspecies taxid 112509 that
  Compara tags its leaves with, and tomato's wire prefix `gene-` is stripped
  from its loci. An unknown tree is a not-found error. Live, the ARF tree
  `EPlGT00940000167082` has 187 members, and all 12 organisms are found. 53 tools.

- **`locus_literature` hits carry one type per kind of value (#134).
  Behaviour change.** `pubYear` is now an int (was the string `"2024"`),
  and `isOpenAccess` and `hasPDF` are booleans (were `"Y"` / `"N"`).
  `pmid` stays a string, as an identifier; `citedByCount` was already an
  int. A year or flag outside Europe PMC's documented form raises a
  `PlantGenomicsError` naming the value, rather than being passed through
  or read as either answer. Live, 103 hits over 5 loci all converted.

- **Shared core: 168 surviving mutants down to 21 (#96).** A bounded pass
  over `_http`, `organisms` and `cache`, the code every backend runs
  through. New tests read back what each path actually produces: every
  field of a "backend has no ID" error, the exact text of the retry and
  challenge-page errors, cursors at every encoded length, cache counters
  and the expiry instant. Two kinds of code no test could reach are now
  covered: code that runs only at import (the alias index, the cache knobs)
  is called directly, and branches no current organism takes are driven
  through a shadowed record. Four unreachable lines in `request_with_retry`
  (raises for 429 and 5xx, which are always retried first) are deleted. No
  behaviour changes. The 21 left are equivalent mutants (header-name case,
  values a later check overrides) and are listed in the PR.

- **`examples/arf_family/` re-run at `2fc3f92`.** Same 64 calls over the
  same 114 genes, after the fixes for #153, #154 and #155: OrthoDB and
  PANTHER answer for all 114 genes (27 and 51 on the last run), all 114
  `gene_report`s render, and 46 of the 66 wheat genes get STRING partners
  (0 before). Locus-level errors drop from 262 to 62.
  30 of the 43 hand-logged gap rows are closed (3 by this run). The runner now blanks
  every identifier-like token when it groups errors into auto-gap rows,
  not just the locus and bare numbers: STRING's new error names the
  accession it queried, and 18 identical wheat misses had split into 18
  rows.

- **`string_interactions` answers for wheat loci (#155).** STRING's alias
  table carries no IWGSC id for wheat proteins, only their UniProt accession,
  so every wheat locus was a 404. A wheat locus is now resolved through UniProt
  before it goes to STRING: of the 66 wheat ARF loci in `examples/arf_family`,
  46 now return partners and 2 are found with no partners (live, 2026-09-25).
  The other 18 accessions are not in STRING, and their error now names both
  the locus and the accession queried. The tool description no longer claims
  every locus is resolved via UniProt first, which has been untrue since
  v1.1.1.

- **`gene_report` renders the dossier when Ensembl is down (#154).
  Behaviour change.** An Ensembl lookup failure used to return `result: null`
  with the six later steps `skipped`, and the UniProt payload left under
  `steps[1].result`, although no later step reads the Ensembl record. The
  dossier now skips only when neither Ensembl nor UniProt resolves the locus;
  an Ensembl failure alone shows as an `Unavailable` note under the title, with
  `sections.annotation` null and every other section rendered.

- **CI: the required test job no longer depends on InterPro or PANTHER being up.**
  Two live tests of `examples/arf_family/` were gated on
  `PLANT_GENOMICS_MCP_STDIO_SMOKE`, the flag for the network-free stdio smoke
  tests, so they ran in the required `test` job and failed it whenever the
  upstreams failed the CI runners (twice on 2026-09-23: real ARF rows flagged,
  green on re-run; a local re-run the same night showed why, PANTHER
  `geneinfo` read timeouts on 4 rows). They are now gated on
  `PLANT_GENOMICS_MCP_LIVE=1` and run in a separate, non-required `live-smoke`
  job on one interpreter. The required job's pytest step runs behind a dead
  proxy with `faulthandler_timeout=300` and a 15 min cap, so an ungated live
  call fails every run and the stuck test is named. A `verify_genes` live failure now prints each flagged row's reason,
  and the planted negative row must be caught by the IPR010525 check, not by a
  failed call.

- **CI: `test_grafts_cannot_empty_the_listing[info-grafts]` no longer fails at
  random** (4 times on 2026-09-23/24, once in the required `test (3.11)` on
  `main`). Its setup gave the twin commit `main` as parent and then grafted
  `main` onto the twin — a cycle, so `git merge-base` answered by commit date
  and returned `main` whenever the feature commit fell a second after it. The
  twin is now parentless, and the test pins the feature commit one second
  after `main` so the case that used to fail runs every time. Test-only; the
  denylist gate was not at fault.

## v1.22.0 — 2026-09-23

**52 tools / 23 backends** — two new tools, `batch_locus_call` (#131) and `entry_members` (#124). A minor release rather than a patch: besides the new tools, several answers change shape or meaning (the entries marked **Behaviour change** below).

- **OrthoDB no longer refuses batched lookups as a rate limit (#153).**
  `_http.UpstreamLimit` caps one upstream's requests in flight across
  every tool, held per HTTP exchange and released during a retry's
  backoff; OrthoDB takes one at a time (live, 2026-09-23: widths 1 and 2
  both ran at 1.0 request/s, width 4 had 11 of 16 refused). A 403 whose
  body matches `retry_403_pattern` is retried on the 429 backoff and
  ends as `RateLimitError` quoting the page. `batch_locus_call` over
  `orthodb_orthologs` at the default width of 8 went from 7, 8 and 6 of
  23 Arabidopsis loci to 23 of 23 in three fresh-server runs, and 25 of
  25 rice.

- **`examples/arf_family/` re-run at `052e4ec` (`main` at `b05bb18`).**
  64 calls over 114 genes in three organisms: every chain tool now goes
  through a batch form, the 8 with no `batch_` form of their own through
  `batch_locus_call` (`run_dossier.LOCUS_BATCHED`, checked against the
  live enum). Wheat goes from 0 members to 66 now that IWGSC loci resolve,
  no enumeration candidate is left undecided, and the 23 Arabidopsis
  members equal `entry_members(IPR010525)`.
  27 of the 43 hand-logged gap rows are closed (20 by this run), each with what the run returned
  instead; `probe_gaps.py` re-asks the rows the chain does not answer.
  Three new rows: `batch_locus_call`'s eight-wide fan-out trips OrthoDB's
  rate limit (87 of 114 loci refused with HTTP 403; none at width 1,
  `probe_concurrency.py`), `gene_report` answers ok with an empty result
  when its first step fails, and STRING answers 404 for every wheat
  IWGSC id. `coverage.py` and the figure count a `batch_locus_call` call
  under the tool it ran.

Fixes from the 2026-09-22 bug audit:

- **Fix: `string_interactions` sent a dotted locus as its prefix (H1).**
  Soybean `Glyma.04G220900` went to STRING as `Glyma`, which STRING resolved
  to an unrelated protein and answered for. The STRING id is now derived per
  organism (`string_db.string_query_id`): soybean `Glyma.` → `GLYMA_`,
  sorghum `Sobic.` → `SORBI_3`, Brachypodium `Bradi1g…` → `BRADI_1g…v3`
  (each probed live), a `.N` is dropped only from a UniProt accession or an
  AGI transcript, and any other id goes whole. `query` now echoes the input.
- **Fix: `batch_ensembl_plants_lookup_locus` omitted tomato's `gene-` prefix
  (H2),** so every tomato batch lookup was NotFound. Single and batch forms
  share `ensembl_plants.wire_id`; a malformed locus in a batch is refused per
  locus, not for the whole batch.
- **Fix: `get_sequence` protein / cds / cdna failed on any multi-transcript
  gene (M3)** (Ensembl 400 "N sequences detected"). The gene resolves to its
  canonical transcript first; a transcript id is fetched as itself.
- **Fix: `interpro_domains` read InterPro's 204 "no entries" as an error
  (M4).** It is an ok answer with zero domains. `_http.request_with_retry`
  returns a 204 only for a caller that opts in (`no_content_ok=True`).
- **Fix: `entry_members` cursors are bound to entry, organism, filter and page
  size (M5),** like the other six cursor tools; one passed with another query
  is `InvalidArguments`. The cursor is now opaque (it wraps UniProt's).
- **Fix: a lowercase AGI reached KEGG (ok, no pathways) and AraGWAS (HTTP 500)
  as typed (M6, L7).** Validation returns the canonical spelling
  (`validators.canonical_locus`: AGIs upper-cased, other loci unchanged) and
  every backend uses it; ATTED-II and Europe PMC now validate too.
- **Fix: `resolve_locus_to_uniprot` spliced an unvalidated locus into a Lucene
  query (L8).** A UniProt accession is only `<acc>` or `<acc>.<digits>`.
- **HTTP transport: a non-ASCII bearer is 401, not 500 (L9); a chunked body
  over `PLANT_GENOMICS_MCP_HTTP_MAX_BODY` is 413 (L10)** — the cap counts the
  bytes that arrive, not only a declared `Content-Length`.
- **Behaviour change — `plantcyc_locus_info.pathway_count` is null (unknown)
  when the gene has more than `MAX_REACTIONS` reactions (L11);** it used to
  count only the walked subset and call it the total.
- **L12:** the four inline batch schemas state `minItems: 1`, so `loci: []` is
  `InvalidArguments`; an empty `locus_literature` locus is refused as input
  instead of reading as a Europe PMC outage.

- **One cache path for every backend (#96).** The 14 per-backend `_get`
  copies now call `_http.cached_get`, which owns the cache key, hit, fetch,
  parse and store. Fix: six of them (Ensembl Plants, Ensembl variation,
  Gramene, OrthoDB, QuickGO, InterPro) let a non-JSON 200 escape as a raw
  `JSONDecodeError`; every backend now raises the typed `PlantGenomicsError`
  ("returned non-JSON") and caches nothing. `tests/test_cache_contract.py`
  asserts the contract for all 14.

- **`batch_locus_call`: one batch form for every locus-keyed tool (#131).**
  `tool` names any tool whose only required argument is `locus` (32 today,
  including the 8 #131 found with no batch form: `interpro_domains`,
  `alphafold_structure`, `experimental_structures`, `tf_binding_motifs`,
  `panther_family`, `orthodb_orthologs`, `aragwas_associations`,
  `gene_report`); `args` holds its other arguments, checked against that
  tool's schema once before any locus runs. Returns the batch envelope with
  each result exactly what the single tool returns. The list is derived from
  the schemas, so a locus tool added later is batchable. 52 tools.

- **`gramene_homologs` can name each homolog's species without filtering
  (#130).** `with_organism=true` adds `organism` (Gramene species slug, null
  when Gramene has no record) to every returned row, using the enrichment
  `target_organism` and `consensus_homologs` already ran. Only the returned
  page is resolved (one call per 100 rows). Also on `batch_gramene_homologs`.
  Default off; output unchanged without it.

- **A symbol shared by several loci is refused, not answered with the first
  hit (#128).** `resolve_locus_to_uniprot` (and every tool that resolves a
  locus through UniProt) searched with `size=1` and answered with UniProt's
  top hit: `ARF1` returned auxin response factor 1 (AT1G59750) and hid
  ADP-ribosylation factor 1 (AT2G47170). When the hits of the answering pass
  name more than one locus and none is the input, the call is now
  `InvalidArguments` listing the loci. A symbol naming one locus (`ARF5`) and
  every locus id answer as before. Behaviour change.

- **Rows past the cap are reachable (#123).** `orthodb_orthologs`,
  `gramene_homologs`, `aragwas_associations`, `arabidopsis_natural_variation`,
  `locus_literature` and `locus_go_annotations` take `cursor` and return
  `next_cursor` (null on the last page). Europe PMC, QuickGO and AraGWAS resume
  at their own `cursorMark` / `page` / `offset`; OrthoDB, Gramene and 1001
  Genomes answer with the whole set, so a page is an offset into it. Cursors
  are opaque and bound to the tool and query: one passed to another tool, or
  with another locus or page size, is `InvalidArguments`. On later pages
  `truncated` means more rows remain after this one.

- **One pair of count names on every list tool (#123).** 16 tools now carry
  `total` (how many exist upstream, all pages), `returned` (rows in this
  payload) and `truncated` (`total > returned`), from one helper
  (`_http.counted`). The old names (`domain_count`, `hitCount`,
  `numberOfHits`, `member_count`, …) stay. `atted_coexpression`,
  `string_interactions` and `blast_sequence` rank a top-N and state no total:
  their `total` and `truncated` are null, meaning unknown. `locus_literature`
  and `locus_plant_ontology` gain the `truncated` flag they lacked.
- **`experimental_structures.entry_count`** counts distinct PDB entries;
  `structure_count` counts per-chain rows and now says so (#123).
- **Fix: `orthodb_orthologs.member_count` was documented as "returned
  (post-cap)"** while the code has reported the pre-cap total since the
  count fix it describes; the schema now says pre-cap.

- **`string_interactions` takes `locus`, `batch_string_interactions` takes
  `loci` (#129),** like every other tool; those are now the advertised,
  required names. The old `locus_or_accession` / `loci_or_accessions` are
  still accepted (mapped before validation) and deprecated; passing both
  names is `InvalidArguments`.
- **`string_interactions` partners: `accession` is described as what it is
  (#133)** — always equal to `string_id`, a STRING id, not a UniProt
  accession — and marked deprecated. The value is unchanged.

- **New tool `entry_members` — from a family or domain to its genes (#124).**
  Given an InterPro, Pfam or PANTHER accession and an organism, it lists every
  UniProt protein carrying it, each with the locus the locus-keyed tools accept
  (EnsemblPlants GeneId, else Araport / TAIR, else UniProt's ordered-locus
  name; null when UniProt links the protein to no gene). `total` is UniProt's
  count across pages; `truncated` + `next_cursor` page the rest. ARF
  (IPR010525): Arabidopsis 23 = the dossier's 23, rice 24, wheat 132
  unreviewed. The dossier enumerated its family through 742 locus-level
  calls; this is one call per organism and page.
  51 tools.

- **A missing upstream count is an error, not zero (#141).** Europe PMC
  intermittently answers `/search` with HTTP 200 and `{"version":"6.9"}`
  alone; `locus_literature` read that as `hitCount 0` and cached it, so genes
  with 22-91 papers came back empty with `ok=true`. The body is now checked
  before it is cached, asked for once more, then raised as
  `UpstreamUnavailableError`. QuickGO, Planteome, InterPro and AraGWAS read
  their totals the same way (`_http.stated_count`).
- **Behaviour change — `kegg_pathways`: a gene KEGG knows with no pathways is
  an ok answer with `pathways: []` (#140),** told apart from a gene KEGG has
  no record of (still `NotFoundError`) by KEGG's `/list`. `atted_coexpression`
  keeps `NotFoundError` for an empty answer, which means the gene is not in
  that ATTED-II release, and now says so.
- **Behaviour change — `batch_kegg_pathways` / `batch_atted_coexpression`
  refuse an uncovered organism with `OrganismNotSupported` before any request
  (#139),** as their single forms and descriptions already did. All four
  descriptions state the covered organisms from the registry; the KEGG ones
  had said only Arabidopsis resolved since v1.1.0.
- **Wheat IWGSC loci resolve to UniProt (#138):** the query also matches
  EnsemblPlants cross-references, which is the only place UniProt carries
  `TraesCS…` ids, so every protein-level tool now answers for wheat.
- **Payload fields that said less than they meant.** `locus_go_annotations`
  gains `truncated` and `by_aspect_deduped_on` (#132); `alphafold_structure`
  gains `plddt_band_ranges` (#135); `locus_literature` fills `journalTitle`
  from where `resultType=core` carries it (#134); every URL-valued output
  field says no tool dereferences it (#136); `aragwas_associations` unwraps
  its tuple-repr `study.name` and adds `study.thresholds` (#137);
  `atted_coexpression` spells AGI neighbours in upper case and
  `ensembl_plants_lookup_locus` drops the empty-version dot from
  `canonical_transcript` (#137). The batch forms of the GO and Ensembl tools
  now project rows exactly as their single forms do, which also brings them
  the `upstream_version` key (#121) they had been dropping.

- **Tool arguments are checked against the schema each tool advertises
  (#118).** The mcp SDK hands a call's `arguments` to the handler without
  validating them against its `inputSchema`, so the declared schema was
  documentation only: a JSON value of the wrong type reached backends
  annotated `str | int` and came back as whatever raw Python error it hit
  first — `{"organism": 3.5}` returned the unlabelled text `'float' object
has no attribute 'strip'` (the nightly fuzz found this one; `locus` and
  `matrix_id` were equally exposed through `validators`). `server._call_tool`
  now validates against the tool's own declared schema before dispatch and
  refuses violations as `[InvalidArguments] <tool>: <field>: <reason>`,
  which also covers a missing required argument (previously a bare
  `KeyError` text) and a mistyped optional one (`organsim=` silently ran
  against the default organism). `organisms.resolve` additionally honours
  its documented `OrganismNotFound` contract for input of any type, for
  in-process callers. `jsonschema>=4.20` is now a declared dependency — it
  was already required by `mcp`, so this is not a new install.
- **`examples/arf_family/` re-run at `967bc36`, the fixes below on the
  record.** 400 calls over 48 genes: the same 23 Arabidopsis members and
  25 rice (6 on the first run) once both ortholog tools filter by
  `target_organism`; wheat stays at 0 because none of the 56 IWGSC loci
  queried resolves to a protein. 7 of the 40 hand-logged gap rows are
  closed against the new run and listed last on the page with what the run
  returned instead (`render_gaps.py` renders a `closed` field;
  `run_dossier.py` logs the server commit beside its version, since a fix
  branch reports the release it fixes). `upstream_version` null rate
  250/400 (was 188/248); no `gene_report` response over 200 kB (was 6).
- **Every chain tool carries `upstream_version` (#121).** The ARF dossier
  found the key on 3 of 16 tools and a release under a private key on three
  more. Now `gramene_homologs` reports the release pinned in its request path
  (`v69`), `atted_coexpression` the `db=` it asked for (`Ath-u.c4-0`) and
  `alphafold_structure` the entry's own `latestVersion` (`'6'`), each keeping
  its old key; the ten backends whose answering response states no release
  (headers probed live 2026-09-22: Ensembl, Europe PMC, QuickGO, PDBe, JASPAR,
  PANTHER, OrthoDB, AraGWAS, KEGG, STRING) carry the key as `null` rather
  than omitting it, so one pass reads every tool. A separate `/info` call is
  still never consulted — it can describe a different release than the one
  that answered.
- **Fixed: the `gramene_homologs` and `orthodb_orthologs` output schemas
  contradicted their filtered results.** The `target_organism` keys added
  above (#125) were missing from the `additionalProperties: false` output
  models the server advertises; a client validating against `outputSchema`
  would have rejected every filtered answer.
- **`gramene_homologs`, `batch_gramene_homologs` and `orthodb_orthologs`
  take `target_organism` (#125).** The filter runs BEFORE the cap, so a hub
  gene's rice or wheat orthologs can no longer be pushed past `limit` by
  other species; the filtered answer reports `total` / `member_count` for
  the organism asked and `total_all_organisms` / `member_count_all_organisms`
  for everything. Live, ARF5 (AT1G19850) goes from 0 rice and 0 wheat hits
  in either tool to 1 rice + 3 wheat (Gramene) and 24 rice + 12 wheat
  (OrthoDB).
- **Fixed: Gramene enrichment resolved only 20 of every 100 ids.** The
  `genes?idList=` endpoint pages at 20 rows unless `rows` is sent, so
  `fetch_homolog_enrichment_batch` (used by `consensus_homologs`) silently
  dropped 80% of each chunk. Every chunk now asks for exactly the rows it
  sends.
- **`gene_report` carries each backend payload once (#122).** `steps[]`
  is now the audit trail (status, per-step `elapsed_s`, error) and the data
  lives under `result.sections` alone, halving the response. Every
  synthesis tool's phase-2 rows now report their own wall time instead of
  `null`. `result.gene_names` labels the Ensembl and UniProt gene names
  separately (`MP` vs `ARF5`) and the dossier title shows both when they
  differ; GO bullets are one per (term, evidence). `StepRow` allows
  `status="ok"` with `result=None` for audit rows.
- **`examples/arf_family/`: the ARF family dossier, built through the MCP
  alone.** A worked run of 16 tools over a whole gene family — 23
  _Arabidopsis thaliana_ members enumerated by `enumerate_family.py`
  (paralog closure, a genome walk with `ensembl_region_query`, and
  `interpro_domains` as the arbiter on 325 candidates), plus the 6 rice and
  0 wheat members the ortholog tools could name and verify — 248 MCP calls,
  every response captured under `raw/`, a per-tool coverage table and
  figure, and 49 logged gaps rendered onto `PAGE.md` by `render_gaps.py`
  with 19 issue drafts (not filed). Findings that came out of scaling up:
  both ortholog tools cap at 100 rows with no target-organism filter, so
  rice and wheat never come back from OrthoDB and rarely from Gramene; no
  wheat IWGSC locus resolves to UniProt, so no protein-level tool answers
  for wheat; `batch_kegg_pathways` reports a refused organism inside an ok
  envelope where the single tool raises; KEGG and ATTED-II deliver "nothing
  here" as `NotFoundError`; and `locus_literature` returned `hitCount: 0`
  for 6 genes that have 22–91 papers when asked again, with nothing in the
  answer to say the source had not responded.

- **`synthesis` is now pinned whole-envelope, not status-list.** 984 survivors
  in the nightly run, 505 behavioural: step numbers, skip reasons, tool names on
  skip rows, backend call arguments (`program`, `hitlist_size=50`, `organism=`,
  `limit=`, `homology_type="all"`), the sign of `elapsed_s`, the sort
  tie-break and `top_n` cut in both consensus composers, and every Markdown
  section of the gene dossier all changed freely under `"NAC001" in md` and
  `statuses == ["ok"] * 5`. Three new files: `test_synthesis_render.py`
  (byte-exact dossier for a fully populated and a sparse fixture, every fallback
  path), `test_synthesis_compose.py` (whole-row consensus lists, identity
  parser table), `test_synthesis_envelopes.py` (every failure envelope as a
  literal dict, every backend call recorded with its exact arguments, step
  helper tables). Two defects surfaced on the way: a literature hit with a null
  `authorString` rendered the word "None" (now blank, with no dangling dash),
  and the inline sequence-fetch handler wrote a literal `[HTTPError]` where
  both shared step helpers write the leaf class (`[ConnectError]`). Re-run of
  the module under mutmut: 2,446 of 2,546 killed; the 100 left are message
  text, `split(".", 1)` vs `2` on one-dot accessions, and `>= 0` vs `> 0` on a
  strand that is only ever ±1.
- **`_http` retry policy is now pinned by tests, not just bounded.** The nightly
  mutation run (#96) left 85 mutants alive in `_http.py`; 51 changed behaviour.
  The existing tests capped the sleep at 60 s and asserted "raises", so a wrong
  first delay, a non-doubling schedule, a fourth attempt past the budget, an
  ignored `Retry-After`, a `min(None, 60)` on an HTTP-date `Retry-After`, an
  off-by-one at the size cap, a missing `Content-Type`, a BOM-prefixed challenge
  page, and a dropped timeout all passed. Seven tests now assert each of those
  exactly (schedule `[1, 2, 4]` and four requests on all three retry paths).
  Re-run of the 85 under mutmut: 45 killed; the 40 left are equivalents
  (header-name case, message text, `None` vs `""` initialisers).
- **`batch` fan-out is now pinned end to end.** 91 survivors, 48 behavioural:
  the "mixed" tests checked the success/error split but never that the
  caller's client, organism, `limit`, `size`, `top_n` or `homology_type`
  reached the backend, that the Ensembl POST carried the documented body,
  headers and timeout, that a 400 "not found" body classified as
  `NotFoundError`, or that a 50-locus batch (the documented cap) is accepted.
  One parametrised test now asserts the whole call and the whole envelope
  for every wrapper, plus the two-stage GO wrapper. Re-run: 67 killed; the
  24 left are header-name case and the service label.
- **`server._dispatch` argument routing is now checked from the tool schema.**
  508 survivors, 346 behavioural, almost all `args.get("x", default)` -> `None`
  or a dropped keyword. `tests/test_server_dispatch_kwargs.py` uses the
  catalog as the oracle: for every tool, each optional argument must reach the
  backend as its schema default when omitted and as the caller's value when
  given, every required argument and the client must arrive, and a schema
  default that disagrees with the dispatcher is caught (the three arms that
  forward `limit=None` are checked against the backend's own resolution of
  `None`). Plus the 2.x `_call_tool` wire contract on error and success.
  Re-run: 504 of 508 killed; the 4 left are equivalents.

## v1.21.0 — 2026-08-06

Still **50 tools / 23 backends** — no tool, schema, or response-payload changes. A minor rather than a patch release because the supported SDK range **moves**: an environment that satisfied v1.20.0 may not satisfy this one.

**Changed — minimum SDK is now mcp 2.x**

- **`mcp>=1.28.1,<3` → `mcp>=2,<3`.** The range moves rather than widens: `server.py` migrated off the `@server.list_tools()` decorator family, which mcp 2.x removed, onto `Server(on_list_tools=..., on_call_tool=..., ...)`. That code cannot import on 1.x at all, so leaving the old floor would let a resolver install a version this package can no longer run.

  Handlers now take `(ctx, params)` and return `*Result` objects instead of bare lists, and the wire-format keys are snake_case (`input_schema`, `output_schema`, `mime_type`, `is_error`, and the `ToolAnnotations` hints). `Resource.uri` is a plain `str` rather than a pydantic `AnyUrl`.

- **Error results are built explicitly now.** mcp 1.x routed an exception raised inside the tool handler through the SDK's outer `except Exception`, which turned it into `isError=true`. 2.x removed that conversion. Without catching it, a `PlantGenomicsError` would have escaped as a protocol-level crash instead of the documented error result — silently changing what every client sees on a bad locus. The `[ClassName]` prefix contract is unchanged.

- **The progress bridge reads `progress_token`, not `progressToken`,** and reads it off a plain dict — `RequestParamsMeta` is a TypedDict in 2.x. The context arrives as a handler argument, so `server.request_context` (and its `LookupError` branch) is gone.

## v1.20.0 — 2026-07-28

Still **50 tools / 23 backends** — no new tools. A minor rather than a patch release because tools gain new parameters and response fields, and two tools change behaviour.

**Added — provenance**

- **Every backend is now creditable.** The `backends-status` resource carries `citation: {doi, first_author, year}` for all 24 client modules. An inventory found 18 of 50 tools exposed something provenance-ish (`accession`, `source_url`, `release`, `atted_release`, `latest_version`, `primaryAccession` — no two alike) and 32 exposed nothing.

  Every DOI was resolved from a live registry and then independently verified against the CrossRef record for **first-author surname and year**, because wrong-author-for-right-DOI is the dominant ghost-citation failure mode. Taking the obvious search hit would have shipped a wrong one: for PlantCyc it is a _Populus_-specific PoplarCyc paper rather than the resource paper.

- **`upstream_version` on `resolve_locus_to_uniprot` and `interpro_domains`** — the release that produced _that response_, taken from the upstream's own header (`X-UniProt-Release`, `InterPro-Version`).

  Deliberately not filled in from `/info` endpoints for the backends that lack such a header: a separate metadata call is a different request and may describe a different release than the one that served your data. `null` means "the upstream did not state one", never "no release exists".

**Changed — response size**

- **`gramene_homologs` now caps rows at 100** and accepts `limit`. It was the only row-returning backend with no cap at all: a locus with 176 homologs serialized all 176 (~18 KB) with nothing in the response admitting the list was unbounded. `total` reports the true pre-cap count and `truncated` says whether the cap bit. **This is a behaviour change** — a locus with more than 100 homologs now returns 100 rows.

- **`locus_variants` and `orthodb_orthologs` accept `limit`.** Both had internal caps but no way for a caller to ask for less. 28,468 → 4,874 bytes at `limit=20`, and 14,573 → 1,724 at `limit=10`.

- **`locus_literature` accepts `include_abstract`.** `abstractText` measured 10,968 of 16,360 bytes — 67% of the payload. Opting out gives 16,388 → 5,461 bytes with all hits retained. The default is unchanged, and the response echoes `abstracts_included` so a null abstract is not mistaken for an article that has none.

**Fixed**

- **`orthodb_orthologs.member_count` reported the number of rows returned, not the number that exist.** The flattening loop stopped counting on reaching the cap, so a caller seeing `member_count: 100, truncated: true` could not tell whether 101 or 10,000 orthologs existed. `AT3G51240` has **626**; the tool said 100.

- **`locus_variants.truncated` compared the total against the cap rather than against the rows returned.** Non-dict entries are skipped during projection, so a list shortened by malformed rows was flagged untruncated.

## v1.19.5 — 2026-07-28

No new tools or backends (still **50 tools / 23 backends**), and no behaviour change to any
tool. Release cut so the repository can be archived to Zenodo and receive a DOI.

**Added**

- `CITATION.cff` (CFF 1.2.0, validated against the schema, wired to ORCID
  [0009-0003-4055-5238](https://orcid.org/0009-0003-4055-5238)) and `.zenodo.json`. GitHub
  now renders a **Cite this repository** panel, and Zenodo mints DOI records from pinned
  metadata rather than inferring it from the repository.

**Fixed**

- `CITATION.cff` said `1.19.3` while the project had already shipped `1.19.4`. It drifted
  within two hours of the file first landing — the same way `ghostcite` ended up claiming
  `0.4.0` while shipping `0.5.0`. Stale citation metadata is machine-readable and reaches
  other people's bibliographies, so it is worse than none at all.
- A `citation` CI job now fails any change where `CITATION.cff`'s version disagrees with
  `pyproject.toml`. It mirrors the existing tag/pyproject release gate, one layer earlier
  and on every pull request.

**Internal**

- Audit sweep results refreshed against v1.19.4.

## v1.19.4 — 2026-07-28

**Urgent — v1.19.3 breaks `arabidopsis_natural_variation`. Upgrade from v1.19.3.**

No new tools or backends (still **50 tools / 23 backends**).

**Fixed**

- **The interposed-page check now inspects the response body, not `Content-Type`.** v1.19.3 rejected any 200 whose `Content-Type` was `text/html`. `tools.1001genomes.org` serves perfectly valid JSON under `Content-Type: text/html; charset=UTF-8`, so v1.19.3 retried a good response three times and then failed it as `UpstreamUnavailableError`. `arabidopsis_natural_variation` is broken on v1.19.3 for every locus.

  This was the same mistake as the bug the check exists to fix — trusting a **label** over the content it describes. v1.19.3 stopped believing the status code and started believing the media type; both are upstream assertions, and neither is the payload. Detection now sniffs the leading bytes for `<!doctype html` / `<html`, so only a body that actually _is_ HTML is treated as an interposed page.

  It also catches strictly more than the header check did: a challenge page served under `application/json` was invisible to v1.19.3 and is now detected. No WAF is obliged to label its own challenge honestly.

  Found by probing all 23 backends from the production deployment after the v1.19.3 rollout — the fixture suite could not have caught it, because the fixtures assert the content type the real server _ought_ to send.

**Added**

- `CITATION.cff` and `.zenodo.json` for a citable DOI (#60).

**Internal**

- CI action bumps: `actions/setup-python` 6.2.0 → 7.0.0, `astral-sh/setup-uv` 8.2.0 → 9.0.0, plus the actions-minor-patch group (#54, #55, #56).

## v1.19.3 — 2026-07-28

Robustness patch. No new tools or backends (still **50 tools / 23 backends**). Affects every backend's HTTP path; `blast_sequence` is explicitly exempt.

**Fixed**

- **An HTTP 200 carrying an HTML body is no longer treated as data.** Every backend here serves JSON, XML, plain text or FASTA, so HTML on a 200 means something was _interposed_ between the client and the API — a WAF bot-challenge, a captive portal, a login wall, a maintenance page. The interposer answers 200 because, to it, serving the challenge _is_ success, so the status code alone could not distinguish it from real data and the page went straight to the caller's parser.

  PlantCyc/PMN sits behind Imperva and does this intermittently: `plantcyc_locus_info` reported `PlantCyc getxml ARA:xmlquery returned unparseable XML: mismatched tag: line 1, column 356`, which blamed the upstream's **data** for what was really a blocked request (column 356 is the challenge page's `</head>`). All 21 upstream errors in the v1.19.2 full-surface sweep were this.

  Such a response is now retried on the existing backoff and, if the budget is spent, raises **`UpstreamUnavailableError`** naming the received media type. Retrying is a real fix rather than a relabel — the challenge is issued per request, so the same URL alternates between a challenge and real data seconds apart, and because it arrived as a 200 it never reached the retry path before. A live 6-locus PlantCyc probe went from 20/24 calls failing to **5 of 6 succeeding**, with the remainder correctly typed.

  `blast_sequence` is unaffected: NCBI's QBlast returns the RID inside an HTML page, so BLAST opts out via `allow_html=True`. It is the only backend that legitimately consumes HTML.

- **PlantCyc named the wrong endpoint when a parse failed.** A failure in the `xmlquery` hop was reported as `PlantCyc getxml <ORG>:xmlquery` — an endpoint that does not exist — because the message template hardcoded `getxml` while both endpoints share the parser. Debugging started at the wrong request.

## v1.19.2 — 2026-07-25

Correctness patch from the semantic ("wrong but plausible") audit. No new tools or backends (still **50 tools / 23 backends**). Both changes are caller-visible but neither breaks an existing call.

**Fixed**

- **`orthodb_orthologs` promised an organism filter it never applied.** The tool accepts an `organism` argument that is validated and echoed back, but never reaches the wire: OrthoDB resolves the ortholog group from the locus id alone, at the Viridiplantae level (taxid 33090). The catalog nonetheless said _"Defaults to arabidopsis_thaliana; pass organism= for other species"_, which reads as a filter. A caller who believed it received real data stamped with an organism that had **no bearing on the result** — the tool description and the output field now both state that `organism` is validated and echoed only.

  Verified this was the **only** organism-inert tool making such a promise; the other ten declare "ARABIDOPSIS-ONLY" or say nothing, so no other tool contract changed.

- **Ensembl "unknown ID" is now typed as `NotFoundError`.** Ensembl answers an unknown identifier with `400 {"error":"ID '...' not found"}` rather than 404, so the shared 404→`NotFoundError` mapping never fired and callers received a generic `PlantGenomicsError` instead. A caller catching `NotFoundError` to distinguish "no such gene" from "the backend is broken" could not. **Affects `ensembl_plants_lookup_locus`, `get_gene_xrefs`, `get_sequence`, `ensembl_region_query`, `locus_variants`, `vep_annotate`, and `batch_ensembl_plants_lookup_locus`** — the wire-format error prefix changes from `[PlantGenomicsError]` to `[NotFoundError]` for a genuinely missing id.

  The match is body-anchored and opt-in per backend rather than a blanket 400 mapping, because Ensembl **overloads** 400: an oversized region span returns 400 too, and calling that "not found" would trade one wrong answer for another.

**Testing**

- The audit's full-surface sweep now attributes skips **per tool**. A name in `never_reached` previously could not be distinguished between "this backend is broken" and "every corpus locus legitimately has no data here" — both cases had occurred, and telling them apart cost a live probe each. `kegg_pathways` is confirmed healthy by this route (its Entrez bridge resolves correctly; the corpus simply selects the first locus per organism, and chromosome-start genes are typically unannotated).
- Fixed two invariant-checker defects that were reporting a healthy server as broken: `check_truncated_flag` compared a `RETURNED` count against its own list length — unsatisfiable by construction — and `orthodb_orthologs` was missing from the organism-inert set, so its negative control demanded a rejection the backend cannot produce. Each new invariant ships a negative control proving it can still fail.

## v1.19.1 — 2026-07-25

**Urgent patch. v1.19.0 and v1.18.2 are broken for every gzipped upstream — upgrade immediately.**

**Fixed**

- **Gzipped responses were decoded twice, breaking most of the tool surface.** The streaming size-cap added in v1.18.2 (PR #42) reassembled each response with the upstream headers copied verbatim. `aiter_bytes()` yields _already-decoded_ bytes, so carrying `Content-Encoding: gzip` across made httpx decompress a second time and raise `DecodingError: Error -3 while decompressing data: incorrect header check`.

  **Affected any backend whose upstream gzips** — UniProt, Phytozome, InterPro — **and therefore everything downstream of the locus→UniProt resolution**: `resolve_locus_to_uniprot`, `locus_go_annotations`, `alphafold_structure`, `experimental_structures`, `interpro_domains`, `panther_family`, `orthodb_orthologs`, `tf_binding_motifs`, `phytozome_lookup_locus`, and the synthesis tools that compose them.

  The fix drops `Content-Encoding` and `Content-Length` when reassembling: those headers describe the compressed wire representation, while the reassembled body is post-decode. No caller-visible API change — the affected tools simply work again.

**Testing**

- The regression test spins a **real uvicorn serving real gzip over a real socket**. This is not belt-and-braces: `pytest_httpx` _cannot_ serve gzip over a streaming read — plain `client.stream()` + `aiter_bytes()` against a gzipped mock fails identically with no project code involved — so the mocked fixture layer could not reach this path at all. That is why the full suite stayed green against a broken build.

## v1.19.0 — 2026-07-24

Protocol-metadata release from the 2026-07-24 comparative MCP audit (P1 tier). No new tools or backends (still **50 tools / 23 backends**), no change to any tool's inputs, outputs, or dispatch behaviour. **The caller-visible change is how hosts present the tools**, described below.

**Added**

- **MCP tool annotations on all 50 tools.** Every tool now declares `readOnlyHint: true`, `destructiveHint: false`, and `openWorldHint: true`. Hosts treat an _omitted_ annotations block as destructive + open-world, so the entire surface — which only ever reads from external public databases — was being presented with confirmation friction it does not warrant. **`blast_sequence` is the sole `idempotentHint: false`**: NCBI's URLAPI is asynchronous (Put → RID → poll), so each call enqueues a _new_ rate-limited job upstream. It reads, but it is not freely repeatable, and hosts should not retry it blindly.
- **Display `title` on all 50 tools** — a unique human-readable name (e.g. `Ensembl Plants: Locus Metadata`, `Synthesis: Gene Report (Markdown dossier)`) for host UIs, distinguishing single-locus from `Batch:` and `Synthesis:` variants.
- **Four coverage-lock tests** (`test_server_schema.py`) asserting that every tool declares annotations, that the whole catalog is read-only + open-world, that `blast_sequence` remains the only non-idempotent tool, and that display titles stay unique. A tool added later cannot silently ship unannotated.

**Changed**

- **`uvx` is now the headline install path** in the README (`claude mcp add plant-genomics --scope local -- uvx plant-genomics-mcp`); `pipx` moves into the alternatives block alongside Docker and from-source.
- **`mcp` dependency pinned `>=1.28.1,<2`** (was `>=1.0`). The floor is the version the suite actually runs against. The upper bound is deliberate: the 2026-07-28 spec revision is breaking (stateless core, no `initialize` handshake), so a major SDK bump is opted into rather than inherited by everyone who installs the package.
- **Python 3.13 and 3.14 trove classifiers added**, matching the CI matrix and `requires-python >= 3.11`.

## v1.18.2 — 2026-07-24

Patch release: bug-audit remediation (a 7-agent correctness sweep of all 38 source modules — no Critical/High) plus the test-suite type-checking and HTTP-hardening work. No new tools or backends (still **50 tools / 23 backends**), no breaking API changes. **One caller-visible behaviour change** (`ensembl_region_query` now rejects malformed `region` input), called out below.

**Fixed** (bug audit `bug_audit_2026-07-23` — 2 MEDIUM + 6 LOW, all verified against live code)

- **`ensembl_region_query` input validation (caller-visible):** the `region` argument is now rejected (`NotFoundError`) if it contains URL path/query metacharacters (`?`/`/`/`#`/`&`/`%`/whitespace), before any network call — the same guard `vep_annotate` already applied. Closes a query-parameter/path-injection vector where a `region` like `1?feature=exon` could override request params on rest.ensembl.org. **A caller passing such a `region` now gets a typed error instead of a silently-altered request.**
- **`biological_context` prompt now covers non-Arabidopsis organisms.** The KEGG and ATTED-II steps are included per-organism by **registry capability** (independently), instead of being skipped for every non-Arabidopsis species with a false "those backends are Arabidopsis-only" note. Rice, maize, soybean, barley, poplar, brachypodium (KEGG) and rice, maize, soybean, tomato, grape, medicago (ATTED) now get the steps their data actually supports.
- **HTTP responses are streamed with a real size cap.** `request_with_retry` refuses an over-cap body _before_ buffering it — a declared `Content-Length` over the limit is rejected without reading the body; a chunked body is capped mid-read. Bounds peak memory against a hostile/buggy upstream.
- **Typed errors on malformed JSON:** `string_db`, `planteome`, `europe_pmc`, `onekg`, and `aragwas` now raise a typed `PlantGenomicsError` (not a raw `JSONDecodeError`) when a 200 carries non-JSON.
- **AraGWAS pagination SSRF guard tightened** to a host match (`BASE_URL + "/"`), so a look-alike host (`…1001genomes.org.evil.example`) in an upstream `next` link is no longer followed.
- **`assert_valid_locus`** rejects punctuation-only loci (`.`, `..`) that would otherwise collapse a URL path segment.
- **Batch tools de-duplicate loci**, so the envelope `count` can no longer disagree with the number of results + errors.

**Changed**

- **CI now type-checks `tests/`** in addition to `src/` (two mypy invocations), and the test matrix spans the full `requires-python` range (3.11–3.14).
- **`server.py` docstring** tool count corrected (46 → 50).

## v1.18.1 — 2026-07-23

Patch release: hardening from the 2026-07-22 quality audit plus routine dependency bumps. No new tools or backends (still **50 tools / 23 backends**), no breaking API changes. **One caller-visible behaviour change** (`pdbe` `structure_count`), called out below.

**Fixed**

- **Negative caching for suppressed 404s** (`alphafold`, `pdbe`, `jaspar`, `plantcyc`) — a "no deposited structure / no curated motif / not a metabolic gene" answer is now cached like any hit, so a repeated lookup for the same absent accession stays off the wire. For **PDBe the 404 _is_ the hot path** (most plant proteins have no deposited structure), so this was the highest-value case. Implemented with a shared `cache.NEGATIVE` sentinel that survives the cache's deep-copy-on-read — without a custom `__deepcopy__` the sentinel would read back as a _different_ object, fail the `is NEGATIVE` identity test, and silently defeat the cache.
- **`pdbe` count hygiene (caller-visible):** `structure_count` now counts _valid structure rows_ (non-dict rows filtered out **before** counting) instead of the raw upstream list length. A malformed row previously inflated the count and could flip `truncated` on a list that was never truncated. A consumer reading `structure_count` will now see the number of structures actually returned — a payload of two structures plus one junk row reports `2`, not `3`.
- **`jaspar` version sort is numeric-safe** — resolving an unversioned matrix id (`MA0570` → newest) coerces `version` to an int, so a string payload of `"10"` sorts above `"9"` instead of lexicographically resolving to a stale matrix; an unparseable value sorts lowest rather than sinking the lookup.

**Changed**

- **CI matrix spans the full `requires-python` range** — `3.11, 3.12, 3.13, 3.14` (was `3.11, 3.12`). PyPI installers on the newest interpreters had been running code CI never exercised; both new legs pass.
- **Dev-setup docs** (`README.md`, `CONTRIBUTING.md`) — document that a bare `uv sync` _removes_ pytest (dev deps are an optional-dependency extra, not a dependency group), with the `uv sync --extra dev` fix and a `ModuleNotFoundError` warning; corrected a stale tool/backend count in the CONTRIBUTING headline.
- **Dependencies** — `mcp` 1.27.1 → 1.28.1 (#22); GitHub Actions minor/patch group bump (#37).

**Notes**

- The backend count is documented as **23 data providers** while `pgmcp://backends/status` enumerates **24 client modules** — `ensembl_plants` + `ensembl_variation` are two modules against one provider (rest.ensembl.org). Both numbers are correct; the discrepancy is now explained in the resource docstring.

## v1.18.0 — 2026-07-21

Adds **`experimental_interactions`** and **`locus_gene_rifs`**, wrapping [ThaleMine](https://bar.utoronto.ca/thalemine) — BAR's Arabidopsis InterMine instance, and the one the InterMine registry lists as canonical for _A. thaliana_. Fills the server's **experimental-evidence gap for protein interactions** (STRING is predicted / text-mined; BAR AIV returns GRN paper references, not partner pairs) and adds **curated GeneRIF functional statements**, a category no existing backend covered. Tool count 48 → 50; backend count 22 → 23. Minor: two new tools + one new backend, no breaking changes, no new dependencies.

**Added**

- **`experimental_interactions`** (`thalemine.lookup_interactions`, async, organism-aware) — curated experimental interaction partners for an Arabidopsis locus, sourced from **BioGRID + IntAct + PSI-MI**. Per partner: `detection_methods` (two hybrid, pull down, genetic interference, …), `relationship_types` (PSI-MI terms), `interaction_types` (physical vs genetic), `sources`, `pubmed_ids`, and an `evidence_count`. ThaleMine emits **one row per evidence record**, so the same partner recurs once per method / relationship / source; rows are aggregated to one entry per partner with the union of its evidence, ordered by evidence count then locus for a stable tie-break.
  - This is the **experimental** counterpart to `string_interactions`, not a duplicate of it: STRING returns predicted / text-mined partners with channel sub-scores but carries no per-pair detection method or publication. Verified live on HY5 (`AT5G11260`), whose best-supported partner is **COP1** with 21 evidence records across 13 publications — the canonical photomorphogenesis interaction.
- **`locus_gene_rifs`** (`thalemine.lookup_gene_rifs`) — curated **GeneRIF** statements: one-sentence, manually curated descriptions of what a gene does, each anchored to the PubMed ID of the publication that demonstrated it (HY5 has 114). Citable functional context that neither GO terms (`locus_go_annotations`) nor raw abstracts (`locus_literature`) provide directly. Upstream order is preserved because ThaleMine supplies no meaningful ranking — so `truncated` means later statements were cut, **not** that they were less relevant.
- **New backend** `thalemine.py` on the standard template (per-module `TTLCache`, shared retry, typed errors, `MAX_PARTNERS`/`MAX_RIFS` caps with `truncated`). No new organism-registry slot — Arabidopsis-only, so non-Arabidopsis input raises `OrganismNotSupported`. Distinct from the narrow BAR proxy (`/api/thalemine/gene_information/{locus}`) that `bar.py` already uses for the gene summary; this talks to the full InterMine **query web service**.
- **Resources** — ThaleMine appears in `pgmcp://cache/stats` and `pgmcp://backends/status` (`kind=live`, not gated).
- **Tests** — `test_thalemine.py` (34 mocked + 7 live) drives `thalemine.py` to **100%** coverage, including live assertions that HY5–COP1 is the top partner with two-hybrid evidence from both BioGRID and IntAct, and a **guard test that ThaleMine's `Allele` / `Strain` classes are still empty** — if that ever fails, the data has landed and an allele tool becomes buildable. Dispatch spec, stdio-smoke name + organism sets, and resource assertions updated. Suite 649 → 685; total coverage 95.79%.

**Fixed**

- **`tests/test_server_stdio.py`** — the module docstring claimed "all 46 tools"; it had been stale since v1.17.0. Now 50.

**Notes**

- **ThaleMine has no 404.** An unknown locus and a real gene with no data _both_ answer `HTTP 200` with rows. Both tools disambiguate with an InterMine **`OUTER` join**, which makes an existing-but-empty gene emit one row of nulls (`AT1G01010` → `['AT1G01010','NAC001',None]`) versus no rows at all for a gene that does not exist — so one request settles both existence and emptiness. Unknown locus → `NotFoundError`; real gene with no data → `found=false`, which is a normal answer rather than an error.
- **Its advertised alleles / phenotypes / germplasm do not exist.** The 2026-07-21 gap audit scoped this backend around them; live counts show `Allele`, `Strain` and `RegulatoryRegion` all hold **zero rows**, and the model has **no `Phenotype` class at all** (release `5.1.0-20250704`, web-service API v35). The claim came from reading the _generic_ InterMine model — **model-presence is not data-presence**. For any InterMine-family backend, `format=count` the class before scoping work against it. This also **subsumes the separate EBI IntAct candidate** from that audit: same IntAct data, keyed directly on AGI with no UniProt hop, plus BioGRID on top.
- **`InteractionDetail.relationshipType` is a plain attribute, not a reference** — appending `.name` yields `HTTP 400 "Path … in view list is not in the model"`. Bad view paths fail loudly rather than silently returning empty columns, so typos surface in tests.
- **Validation is a security boundary here.** The locus is interpolated into the query XML, so `assert_valid_locus` is load-bearing: its character class excludes `< > & " '` and therefore closes the XML-injection route into the query.

**Changed**

- **`README.md`** — 48 → 50 tools, 22 → 23 backends; two new matrix rows (Interactions, Function) with rows 26+ renumbered; backend list + hero counts.
- **`server.py` / `pyproject.toml` / `__init__.py` / `server.json`** — docstrings + description updated (50 tools / 23 backends; ThaleMine). `server.json` bumped to 1.18.0 in the feature PR, per the v1.15.0 release lesson.

## v1.17.0 — 2026-07-21

Opens a wholly **new biological axis: cis-regulatory / TF binding**. Adds **`tf_binding_motifs`** and **`jaspar_motif`**, wrapping [JASPAR](https://jaspar.elixir.no) — the reference open database of curated, non-redundant transcription-factor binding profiles (1745 plant matrices from SELEX / ChIP-seq / PBM / DAP-seq). Top pick of the 2026-07-21 competitor/gap audit refresh: no competitor exposes JASPAR for plants, and it is UniProt-keyed, so it reuses the `locus → UniProt` resolution the server already performs. Tool count 46 → 48; backend count 21 → 22. Minor: two new tools + one new backend, no breaking changes, no new dependencies.

**Added**

- **`tf_binding_motifs`** (`jaspar.lookup_locus`, async, organism-aware) — resolves the locus → UniProt accession + gene symbol, searches JASPAR by symbol scoped to the organism's NCBI taxid, then **confirms each candidate by matching the accession against the profile's `uniprot_ids`**. Returns per motif the `matrix_id`, `tf_class`, `tf_family`, `data_type` (assay), an **IUPAC `consensus` derived from the position-frequency matrix**, `length`, `pubmed_ids`, and the SVG `sequence_logo` URL. `found=false` when the gene has no curated profile (not a TF, or an unprofiled family) — a normal outcome, not an error.
  - **The confirmation step is load-bearing, not decorative.** JASPAR's `?search=` is fuzzy: `?search=CCA1&tax_id=3702` returns seven matrices, one of which (`MA1187.1`) is **RVE4 — a different gene**. Reporting it as CCA1's motif would be a false scientific attribution. Name-similarity hits belonging to another gene are therefore quarantined in a separate **`name_only_matches`** list rather than flagged with a boolean a consumer could ignore.
- **`jaspar_motif`** (`jaspar.lookup_matrix`) — one profile by matrix id including the **raw PFM** counts, plus source species. The drill-down companion to `tf_binding_motifs`, which carries the derived consensus but not the matrix. Accepts a versioned id (`MA0570.1`) or a bare base id (`MA0570` → newest version).
- **New backend** `jaspar.py` on the standard template (per-module `TTLCache`, shared retry, typed errors, `MAX_MOTIFS`/`MAX_CANDIDATES` caps with `truncated`, bounded concurrent detail fan-out). UniProt-keyed — no new organism-registry slot: JASPAR filters on plain NCBI taxid, which the registry already carries.
- **`validators.assert_valid_jaspar_matrix_id`** + `JASPAR_MATRIX_RE` — the matrix id is templated into the REST path, so it gets a dedicated shape check (path-traversal input is rejected before the wire).
- **Resources** — JASPAR appears in `pgmcp://cache/stats` and `pgmcp://backends/status` (`kind=live`, not gated).
- **Tests** — `test_jaspar.py` (38 mocked + 4 live) drives `jaspar.py` to **100%** coverage, including a regression guard that a fuzzy hit for another gene never reaches `motifs`, and live assertions that ABF1 yields a `CACGTG`-containing consensus (the G-box / ABRE core) and CCA1 yields `AAATATCT` (the Evening Element). Dispatch spec, stdio-smoke name + organism sets, and resource assertions updated. Suite 609 → 649; total coverage 95.64%.

**Fixed**

- **Routed around a JASPAR upstream defect:** `/matrix/{base_id}/` answers **HTTP 500 — not 404** — when an _unversioned_ base id is unknown (probed 2026-07-21: `MA1234` → 200, `MA9999` → 500, while the versioned `MA9999.9` → 404). A typo'd id would therefore have burned the retry budget and surfaced as `UpstreamUnavailableError` ("JASPAR is down"). `jaspar_motif` now resolves unversioned ids through `/matrix/{base_id}/versions/`, which has no such defect (200 with `count: 0`), so only _versioned_ detail paths are ever fetched and an unknown id is a clean `NotFoundError` on the first call.

**Notes**

- **Do not use JASPAR's `?uniprot_id=` parameter** — it looks like a filter and is silently ignored, returning the full 5935-matrix set (identical to a nonsense parameter). Only `search` and `tax_id` actually filter; `search` is empirically case-_insensitive_ despite the API docs stating otherwise.
- **Coverage is Arabidopsis-heavy and thin elsewhere** (probed 2026-07-21): Arabidopsis 1236 profiles, maize 131, soybean 91, wheat 58, tomato 51, rice 10, Medicago 4, barley / grape / poplar 2, Brachypodium and sorghum 0. No organism is gated — a species with no profiles simply yields `found=false`.

**Changed**

- **`README.md`** — 46 → 48 tools, 21 → 22 backends; two new matrix rows (TF motifs); backend list + hero counts.
- **`server.py` / `pyproject.toml` / `__init__.py` / `server.json`** — docstrings + description updated (48 tools / 22 backends; JASPAR TF binding motifs). `server.json` bumped to 1.17.0 in the feature PR, per the v1.15.0 release lesson.

## v1.16.0 — 2026-07-21

Adds **`experimental_structures`** — PDBe experimentally-solved (X-ray / cryo-EM / NMR) protein structures per locus, the experimentally-_solved_ companion to `alphafold_structure`'s _predicted_ view. The last wholly-uncovered slice of the protein-structure axis from the 2026-07-20 competitor/gap audit. Like AlphaFold/InterPro it is **UniProt-keyed** — reuses the `locus → UniProt` resolution the server already performs, so no new organism-ID mapping and **all 12 organisms** work. Tool count 45 → 46; backend count 20 → 21. Minor: one new tool + one new backend, no breaking changes, no new dependencies.

**Added**

- **`experimental_structures`** (`pdbe.lookup_locus`, async, organism-aware) — resolves the locus → UniProt accession, then fetches PDBe's `best_structures` mapping (ranked best-first). Returns per entry the `pdb_id`, `chain_id`, `experimental_method`, `resolution`, `coverage`, and modelled `residue_range`; `structure_count` is the true total (capped at `MAX_STRUCTURES`=25, `truncated` flagged). Most plant proteins have **no deposited structure** — PDBe answers HTTP 404, surfaced as `found=false` (a normal outcome); a locus with no UniProt entry raises a typed `NotFoundError`. Includes the `validators.assert_valid_locus` boundary guard (the convention hardened in the 2026-07-21 audit). New `ExperimentalStructures` output model.
- **New backend** `pdbe.py` (www.ebi.ac.uk/pdbe) on the standard template (per-module `TTLCache`, shared retry, typed errors). UniProt-keyed like alphafold/interpro — no coverage-slot gating, no coverage-matrix column.
- **Resources** — PDBe appears in `pgmcp://cache/stats` and `pgmcp://backends/status` (`kind=live`, not gated).
- **Tests** — `test_pdbe.py` (9 mocked + 2 live, incl. 404-graceful, empty-mapping, truncation, residue-None, before-network validation) drives `pdbe.py` to **100%** coverage. Dispatch spec, stdio-smoke name + organism sets, and resource assertions updated. Suite 599 → 609; total coverage 95%.

**Changed**

- **`README.md`** — 45 → 46 tools, 20 → 21 backends; new `experimental_structures` matrix row (Structure); backend list + hero counts.
- **`server.py` / `pyproject.toml` / `__init__.py` / `server.json`** — docstrings + description updated (46 tools / 21 backends; PDBe experimental structures).

## v1.15.0 — 2026-07-20

Adds the **build-now follow-on tier** from the 2026-07-20 competitor/gap audit — three new data axes in one release: **variation**, **orthology**, and **Arabidopsis diversity**. Six new tools: **`locus_variants`** + **`vep_annotate`** (Ensembl variation / VEP), **`panther_family`** (PANTHER protein families), **`orthodb_orthologs`** (OrthoDB orthology), **`aragwas_associations`** (AraGWAS GWAS hits), and **`arabidopsis_natural_variation`** (1001 Genomes). Ensembl variation/VEP ride the REST wrapper the server already owns; PANTHER + OrthoDB are keyed on native gene ids (no UniProt hop) and cover **all 12 organisms**; AraGWAS + 1001 Genomes are **Arabidopsis-only** by construction. Tool count 39 → 45; backend count 16 → 20 (four new data sources: PANTHER, OrthoDB, AraGWAS, 1001 Genomes). Every upstream shape was re-probed live before build (the audit's prior-session field lists were treated as hypotheses). Minor: six new tools, no breaking changes, no new dependencies.

**Added**

- **`locus_variants`** (`ensembl_variation.locus_variants`, async, organism-aware) — resolves the locus → gene coordinates, then lists EVA/dbSNP-sourced variants overlapping the span via `/overlap/region?feature=variation`. Each row: `id`, `source`, `consequence_type`, `alleles`, `clinical_significance`, position. `variant_count` is the true overlap total; the list is capped at `MAX_VARIANTS`=500 with `truncated` flagged. All 12 organisms.
- **`vep_annotate`** (`ensembl_variation.vep_annotate`, async, organism-aware) — **variant-first** (region + allele, not locus): Ensembl VEP consequence prediction. Returns `most_severe_consequence` + one row per overlapping transcript (consequence terms, IMPACT, SIFT / PolyPhen when coding-missense). `found=false` when no feature overlaps. All 12 organisms.
- **`panther_family`** (`panther.lookup_locus`, async, organism-aware) — PANTHER `geneinfo` classification: family + subfamily (id + name), GO terms grouped by aspect (MF / BP / CC), PANTHER protein class, and pathways. `found=false` when unclassified. Keyed on the native gene id + an NCBI organism taxid — new `panther_taxid` slot on `OrganismRecord` (barley uses subspecies taxid 112509, not species 4513). All 12 organisms.
- **`orthodb_orthologs`** (`orthodb.lookup_locus`, async, organism-aware) — three-hop OrthoDB flow (search → group → orthologs) at the Viridiplantae level. Returns the group metadata (name, evolutionary rate) + cross-species member genes; `organism_count` is the true cluster total, members capped at `MAX_MEMBERS`=100 with `truncated`. `found=false` when the locus maps to no group. All 12 organisms.
- **`aragwas_associations`** (`aragwas.lookup_locus`, async) — **Arabidopsis-only** GWAS hits per AGI locus (paginated, capped at `MAX_PAGES`=4). Each hit: `score`, `maf`, `mac`, significance flags, the SNP's molecular effect, and phenotype/study. `association_count` is the true total. Any non-Arabidopsis organism raises `OrganismNotSupported`.
- **`arabidopsis_natural_variation`** (`onekg.lookup_locus`, async) — **Arabidopsis-only** 1001 Genomes natural-variation effects across 1135 accessions (gi2coords → effects.json). The effects endpoint returns headerless positional arrays; the 14-column order is fixed by the API docs and mapped to named fields (`chr`, `position`, `accession_id`, `effect`, `impact`, `amino_acid_change`, `transcript`, …). `variant_count` is the true row total. Non-Arabidopsis raises `OrganismNotSupported`.
- **Five new backend modules** (`ensembl_variation.py`, `panther.py`, `orthodb.py`, `aragwas.py`, `onekg.py`) on the standard template (per-module `TTLCache`, shared retry, typed errors) + six new output models. `panther_taxid` slot + `panther_taxid_for` accessor on the organism registry (12/12 populated).
- **Resources** — all five backends appear in `pgmcp://cache/stats` and `pgmcp://backends/status` (`kind=live`, not gated).
- **Tests** — `test_ensembl_variation.py`, `test_panther.py`, `test_orthodb.py`, `test_aragwas.py`, `test_onekg.py` (mocked, incl. pagination, truncation caps, positional-column mapping, organism gating, + live real-execution) drive all five modules to **100% line coverage**. Dispatch specs, stdio-smoke name + organism sets, and resource assertions updated. Suite 527 → 566; total coverage 95%.

**Changed**

- **`README.md`** — 39 → 45 tools, 16 → 20 backends; six new matrix rows (variation / orthology / diversity); breakdown adds a variant annotator.
- **`server.py` / `pyproject.toml` / `__init__.py`** — docstrings + description updated (45 tools / 20 backends; variation + orthology + diversity tier).

## v1.14.0 — 2026-07-20

Adds the **protein structure + domain-architecture** view — the largest wholly-uncovered biological category per the 2026-07-20 competitor/gap audit, and the category every general-bio MCP competitor already ships. Two new tools over two new backends: **`alphafold_structure`** (AlphaFold DB predicted model) and **`interpro_domains`** (InterPro domain / family architecture, Pfam included). Both are **UniProt-keyed** — they reuse the `locus → UniProt` resolution the server already performs, so no new organism-ID mapping is needed and **all 12 organisms** work. InterPro domains also feed the `gene_report` dossier. Tool count 37 → 39; backend count 14 → 16. Minor: two new tools + two new backends, no breaking changes, no new dependencies.

**Added**

- **`alphafold_structure`** (`alphafold.lookup_locus`, async, organism-aware) — resolves the locus → UniProt accession, then fetches AlphaFold DB's `/api/prediction/{acc}`. Returns the predicted model's global mean pLDDT (`mean_plddt`), the per-band confidence distribution (`plddt_bands`), modelled residue span, latest model version, and mmCIF / PDB / PAE download URLs. A valid protein with **no deposited model** returns `found=false` (a normal outcome); a locus with no UniProt entry raises a typed `NotFoundError`. New `AlphaFoldStructure` output model.
- **`interpro_domains`** (`interpro.lookup_locus`, async, organism-aware) — resolves the locus → UniProt accession, then fetches InterPro's per-protein entries (paginated, capped at `MAX_PAGES`=5). Each row: `accession`, `name`, `type` (domain / family / homologous_superfamily / …), `source_database` (**Pfam appears here** as `source_database="pfam"`, not a separate tool), integrated InterPro `interpro` accession, and residue `locations` — plus a `count_by_type` rollup. A protein with no annotated domains returns `found=true` with an empty list; `domain_count` is the true total even when page-capped. New `InterProDomain` + `InterProDomains` output models.
- **Two new backends** (`alphafold.py`, `interpro.py`) on the standard template (per-module `TTLCache`, shared retry, typed errors). Both key on the universal `locus → UniProt` seam (mirrors quickgo), so there is **no coverage-slot gating and no coverage-matrix column** — organisms resolve via UniProt.
- **`gene_report` gains a `## Protein domains` section** — a phase-2 `interpro.lookup_by_uniprot` call keyed on the accession already resolved in phase 1 (step 8), rendered with the same graceful-degradation pattern as the other sections; `result.sections` gains a `domains` key.
- **Resources** — both backends appear in `pgmcp://cache/stats` and `pgmcp://backends/status` (`kind=live`, not gated).
- **Tests** — `test_alphafold.py` (6 mocked + 1 live) and `test_interpro.py` (6 mocked + 1 live, incl. pagination follow + cap) drive the two modules to **100% line coverage**; `gene_report` dossier test extended for the domains section. Dispatch specs, stdio-smoke name + organism sets, and resource assertions updated. Suite 520 → 527; total coverage 95%.

**Changed**

- **`README.md`** — 37 → 39 tools, 14 → 16 backends; new `alphafold_structure` + `interpro_domains` matrix rows; `gene_report` row notes the domains section.
- **`server.py` / `pyproject.toml` / `__init__.py`** — docstrings + description updated (structure + domains; 39 tools / 16 backends).

## v1.13.0 — 2026-07-19

Turns **`plantcyc_locus_info`** from a subscription-gated stub into a **live PlantCyc / Plant Metabolic Network (PMN) metabolism backend**. The earlier stub's "subscription_required" was a **misclassification** — the BioCyc web-services API (`getxml` / `xmlquery`) is free and open, re-probed 2026-07-19. The tool now returns real metabolic annotation: the enzymes, reactions, and PlantCyc pathways a locus participates in — the metabolic-pathway view that KEGG and GO don't provide. Tool count unchanged at 37 (in-place upgrade); live backend count 13 → 14. Minor: no new tool, no breaking dependency; the `plantcyc_locus_info` output schema changes from a redirect record to metabolic annotation.

**Added / Changed**

- **`plantcyc_locus_info` is now live** (`plantcyc.lookup_locus`, async, organism-aware). Walks the BioCyc data model — locus → (BioVelo `accession-1` resolution) gene frame → product enzyme(s) → catalyzed reactions → `in-pathway` pathways — with bounded, cached, concurrency-limited `getxml` hops (`MAX_REACTIONS`=25, `MAX_PATHWAYS`=40, 6-way concurrency). Returns `enzymes[]` + `reactions[]` (id/name) + `pathways[]` (id/name) + `reaction_count` / `pathway_count` (true totals even when capped). A non-enzymatic gene (e.g. a transcription factor) returns `found=false` with empty lists — a normal result, not an error. New `PlantCycReaction` / `PlantCycPathway` / `PlantCycLocusInfo` models replace the retired `SubscriptionGatedRedirect`.
- **`plantcyc_orgid` slot on `OrganismRecord`** (+ `plantcyc_orgid_for` accessor + coverage-matrix column) — maps each organism to its PMN PGDB org id (AraCyc=`ARA`, OryzaCyc=`ORYZA`, CornCyc=`CORN`, …). 11 of 12 mapped and verified via `getxml?<ORGID>:PWY-101` (2026-07-19); wheat's PGDB (wheatCyc) exists but its orgid was not resolved — left gated.
- **Resources** — PlantCyc flips from `kind=stub` to `kind=live` in `pgmcp://backends/status`, joins `pgmcp://cache/stats`, and gains a `plantcyc` column in `pgmcp://organisms/coverage`.
- **Tests** — `test_plantcyc.py` fully rewritten from the stub: 8 mocked tests driving the multi-hop traversal via a frame-routing callback (full traversal, unresolved→graceful, gene-without-enzyme, BioVelo unquoted-slot guard, malformed-XML, bad-locus typed error, unsupported-organism, 11-PGDB registry check) + 3 `PLANT_GENOMICS_MCP_LIVE=1` real-execution tests (F3H → flavonoid pathway; a TF → empty; rice cross-species via OryzaCyc). Dispatch spec (now async + organism), stdio-smoke organism set, and resource assertions updated. `plantcyc.py` at 94% coverage; suite 513 → 520.

**Changed**

- **`README.md`** — backends 13 → 14, `plantcyc_locus_info` matrix row (subscription redirect → live metabolism).
- **`server.py` / `pyproject.toml` / `__init__.py`** — docstrings + description updated (PlantCyc now live; 14 backends).

## v1.12.0 — 2026-07-19

Adds **`locus_plant_ontology`** — Plant Ontology (PO) + Trait Ontology (TO) + experimental-condition (PECO) annotations for a locus — over a new **Planteome** backend (browser.planteome.org, AmiGO2/GOlr Solr; free, no API key). Complements `locus_go_annotations`: QuickGO serves GO (species-agnostic), Planteome serves the plant-specific ontologies GO doesn't cover. Backend count 12 → 13, tool count 36 → 37. Minor: one new tool + one new backend, no breaking changes, no new dependencies.

**Added**

- **`locus_plant_ontology`** (`planteome.lookup_locus`) — queries Planteome's open Solr `/select` endpoint (edismax across searchable bioentity fields) and filters by the organism's **NCBI taxon**, so a locus that exists in multiple species resolves to the requested organism. Returns `annotations[]` (`term_id` / `term_name` / `ontology` / `aspect` / `evidence` / `reference` / `assigned_by`) + a `by_ontology` rollup (`{PO: [{term_id, term_name}], TO: […], PECO: […]}`, deduped on term_id — mirrors QuickGO's `by_aspect`). New `PlantOntologyAnnotation` + `LocusPlantOntology` output models.
- **Planteome backend** (`planteome.py`) — new live backend on the standard template (TTLCache, shared retry, typed errors). Organism handling uses the universal NCBI taxid (every organism has one), so there is **no coverage-slot gating and no coverage-matrix column**: organisms Planteome doesn't curate return an **empty** annotation list rather than an error. Coverage is strong for arabidopsis, rice, maize, grape, soybean, tomato (probed live 2026-07-19); thinner elsewhere — documented honestly in the tool description.
- **Resources** — Planteome now appears in `pgmcp://cache/stats` and `pgmcp://backends/status` (the coverage matrix is unchanged — Planteome keys on taxon, not a per-backend ID slot).
- **Tests** — 10 mocked unit tests (happy path, PO/TO namespace rollup + term_id dedup, empty-is-graceful, taxon-filter-tracks-organism, limit clamp, malformed-term-id skip, empty-locus / non-dict / missing-`response` / docs-not-list guards) + 2 `PLANT_GENOMICS_MCP_LIVE=1` real-execution tests (NAC001 → PO terms incl. "guard cell"; a thin-coverage organism returns empty, not an error). Dispatch-coverage spec, stdio-smoke name/organism sets, and resource assertions updated. `planteome.py` at 98% line coverage.

**Changed**

- **`README.md`** — tool count 36 → 37, backends 12 → 13, new `locus_plant_ontology` matrix row.
- **`server.py` / `pyproject.toml` / `__init__.py`** — module docstring and package description tool counts updated to 37.

## v1.11.0 — 2026-07-19

Adds **`go_enrichment`** — GO + KEGG over-representation analysis for a gene **list** — over a new **g:Profiler g:GOSt** backend (free, no API key). This closes the last P1 backlog item: `locus_go_annotations` answers "what terms does _this locus_ have?", while `go_enrichment` answers the dominant downstream question — "what is my differential-expression / co-expression _set_ enriched for?". First new live backend since v1.x; backend count 11 → 12, tool count 35 → 36. Minor: one new tool + one new backend, no breaking changes, no new dependencies.

**Added**

- **`go_enrichment`** (`gprofiler.go_enrichment`) — POSTs a query gene list to g:Profiler's `/api/gost/profile/`. Inputs: `loci` (the gene set), `organism` (any of the 12, resolved to a g:Profiler org ID), `sources` (default `GO:BP`/`GO:MF`/`GO:CC`/`KEGG`), optional `background` (custom statistical domain → `domain_scope=custom`), `user_threshold` (default 0.05, g:SCS-corrected), `top_n` (default 50, capped at 200). Returns `enriched[]` (term_id / name / p_value / intersection_size / precision / recall, sorted by p-value) plus **`unmapped[]`** — query loci g:Profiler could not recognize, surfaced rather than silently dropped so a locus-namespace mismatch is visible. New `GoEnrichmentTerm` + `GoEnrichmentResult` output models.
- **g:Profiler backend** (`gprofiler.py`) — new live backend on the standard template (TTLCache, shared retry, typed errors). All 12 organisms covered; the `gprofiler_id` slot on `OrganismRecord` maps each to its g:Profiler org ID (verified against `/api/util/organisms_list/` 2026-07-19 — _not_ derivable from taxid: barley → `hvulgare`, wheat → the Lancer cultivar). A `json=` passthrough was added to `_http.request_with_retry` for POST-with-JSON backends.
- **Resources** — g:Profiler now appears in `pgmcp://cache/stats` and `pgmcp://backends/status`; `pgmcp://organisms/coverage` gains a `gprofiler` column (12-organism × 6-backend matrix).
- **Tests** — 14 mocked unit tests (happy path, p-value sort + top_n cap, unmapped surfacing, default/subset/empty sources, custom background payload, bad-source / empty-loci / non-list / oversized-query / bad-threshold validation, non-dict + result-not-list payload guards) + 2 `PLANT_GENOMICS_MCP_LIVE=1` real-execution tests (Arabidopsis clock genes enrich for circadian rhythm `GO:0007623`; rice resolves to `osativa`). Dispatch-coverage spec + stdio-smoke name/organism sets + resource assertions updated. `gprofiler.py` at 100% line coverage.

**Changed**

- **`README.md`** — tool count 35 → 36, backends 11 → 12, new `go_enrichment` matrix row.
- **`server.py` / `pyproject.toml` / `__init__.py`** — module docstring and package description tool counts updated to 36.

## v1.10.0 — 2026-07-19

Adds two Ensembl Plants query tools — **`get_sequence`** and **`ensembl_region_query`** — both new query modes on the existing Ensembl REST client (no new backend, no new dependencies). Tool count 33 → 35. Minor: two new tools, no breaking changes.

**Added**

- **`get_sequence`** (`ensembl_plants.get_sequence`) — fetches a locus's sequence from Ensembl `/sequence/id`, `seq_type` ∈ `genomic` / `cds` / `cdna` / `protein` (default `protein` — the canonical-transcript product). Closes the **lookup → fetch → BLAST** loop: the returned `sequence` feeds straight into `blast_sequence` (protein for `blastp`, cds/cdna for `blastn`). Previously a user had to bring their own sequence to `blast_sequence`; now the server can produce one from a locus. New `EnsemblSequence` output model.
- **`ensembl_region_query`** (`ensembl_plants.region_query`) — lists features overlapping a genomic interval via Ensembl `/overlap/region`. Inputs: `region` (seq-region name, e.g. `"1"`), `start`, `end` (1-based inclusive), `feature` ∈ `gene` / `transcript` / `cds` / `exon` (default `gene`). Answers "what genes are in this QTL interval / assembly window" without a per-locus lookup. New `EnsemblRegionFeatures` + `RegionFeature` output models. Ensembl caps the span; oversized regions surface as `PlantGenomicsError`.
- **Tests** — 11 mocked unit tests (success paths, `seq_type`/`feature`/coordinate validation, malformed-locus-before-HTTP, non-dict/non-list payload guards, empty region) + 2 `PLANT_GENOMICS_MCP_LIVE=1` real-execution tests (protein length 429 for NAC001; AT1G01020/ARV1 found in `1:3000-10000`). Dispatch-coverage specs + stdio-smoke name/organism sets updated. Suite 471 → 492 mocked.

**Changed**

- **`README.md`** — tool count 33 → 35, two new matrix rows.
- **`server.py` / `pyproject.toml`** — module docstring and package description tool counts updated to 35.

## v1.9.0 — 2026-07-19

Adds `gene_report`, a **5th cross-source synthesis tool** — the one-shot "tell me about this gene" dossier. A single call fans out across seven live backends (Ensembl Plants annotation, UniProt, Ensembl xrefs, KEGG pathways, STRING interactors, Europe PMC literature, QuickGO GO terms) and returns a `SynthesisEnvelope` whose `result.markdown` is a rendered Markdown gene dossier — the headline, screenshot-worthy output — alongside a structured `result.sections` mirror. Minor: one new tool, no breaking changes, no new dependencies. Tool count 32 → 33; synthesis tools 4 → 5.

**Added**

- **`gene_report` synthesis tool** (`synthesis.gene_report` + `_render_gene_report_md`) — unions the `analyze_locus` chain (annotation, cross-refs, protein, GO, literature) with the `biological_context` pathway + interaction backends. Phase 1 runs Ensembl (root) + UniProt in parallel; phase 2 fans out xrefs / KEGG / STRING / literature, plus QuickGO GO when UniProt resolved. Ensembl is the root — its failure returns `result=None` with every downstream row `skipped`; any individual phase-2 failure degrades **only** that section to an "Unavailable — <reason>" note in the Markdown (and `null` in the structured mirror) so the rest of the dossier still renders. Reuses the existing `SynthesisEnvelope` `outputSchema` and `_EDAM_SYNTHESIS` tags; no new Pydantic model.
- **Tests** — 4 mocked orchestrator tests (all-backends-succeed dossier, phase-1 ensembl-failure skips rest, UniProt-failure skips GO but composes, unknown-organism root-fail) + 1 `PLANT_GENOMICS_MCP_LIVE=1` real-execution test that drives the tool against every live upstream. Dispatch-coverage spec + stdio smoke tool count updated. Suite 467 → 471 mocked.
- **Example walkthrough** — [`examples/gene_report_AT1G01010.md`](examples/gene_report_AT1G01010.md), a real-execution transcript for NAC001 (`AT1G01010`) showing the composed dossier and the graceful KEGG degradation (this locus has no KEGG pathway membership).

**Changed**

- **`README.md`** — tool count 32 → 33, synthesis 4 → 5, new `gene_report` matrix row + examples-table entry.
- **`server.py` / `pyproject.toml`** — module docstring and package description tool counts updated to 33.

## v1.8.0 — 2026-05-29

Hardens the scientific-validation benchmark (shipped in v1.6.0) into a continuously-monitored drift detector, and resolves the long-standing Phytozome rice/soybean "data drift" caveat. **No runtime change to the MCP server** — no new tools, output fields, schemas, or dependencies; the published package behaves identically. Everything added is developer/operator tooling, CI, tests, docs, and the benchmark corpus. Minor (not patch) because it lands a substantial new validation + monitoring capability and a 3×-expanded corpus, consistent with versioning repo milestones in this changelog. These are the four v1.7+ benchmark seeds carried from `workflow_audit_2026-05-29` / the v1.7.0 deploy memo, plus two roll-ins. Detail: project memory `v1_7_seeds_2026-05-29.md`.

**Added**

- **KEGG happy-path benchmark coverage (seed 1)** — `scripts/probe_kegg_happy_path.py` discovers one pathway-annotated locus per KEGG organism (chr1-window scan → bridge → confirm through production `kegg.lookup_pathways`); 7 happy-path loci added to the corpus (Arabidopsis + the 6 bridge organisms), asserting the KEGG _success_ path that the original corpus — all `expects_exception` for non-Arabidopsis — never exercised.
- **Cross-source consistency invariants (seed 2)** — a new assertion class in `scripts/benchmark_annotations.py` (`INVARIANTS` registry) checking agreement _across_ backends for one locus: `kegg_entrez_in_ensembl_xrefs` (the Entrez id KEGG's bridge resolved to must be one Ensembl `/xrefs` attests — guards the v1.4 bridge against phantom resolutions) and `kegg_orgcode_matches_resolver` (KEGG gene-id org-code prefix == resolver `kegg_org_code`). Rendered in a CROSS-SOURCE INVARIANTS report block + per-locus sidecar key; verdicts fold into the exit code.
- **Phytozome happy-path coverage for all 12 organisms (seed 3 + roll-in)** — the rice/soybean Phytozome `NotFoundError` was diagnosed (via the new `scripts/probe_phytozome_namespace.py`, sweeping all 12 proteomes) as an **ID-namespace mismatch, not data drift**: Phytozome's `gene_name_filter` indexes each genome's native ids (rice MSU `LOC_Os…`, soybean `Glyma.…`), not the Ensembl-style ids the corpus used. Native ids round-trip-confirmed live and rolled into the corpus as happy-path loci for every supported organism (was rice/maize/soybean only; wheat + tomato gain their first happy-path assertions). The `organism_name` echo is asserted via a `startswith` prefix so a Phytozome assembly-version bump doesn't FAIL.
- **Scheduled drift monitoring (seed 4)** — `.github/workflows/benchmark.yml` runs the benchmark weekly (Mon ~6–7am ET) + on manual dispatch. Two-strikes anti-flake: on a non-zero run it re-runs only the failing loci (via the new `scripts/benchmark_failing_loci.py` classifier) and pages an ntfy push (over a Tailscale-join step) + red ✗ only if the same loci fail twice. Every run uploads the sidecar(s) as an artifact. Not run on push/PR — that CI stays mocked/offline.
- **Offline corpus-integrity test** — `tests/test_benchmark_corpus.py` validates the committed `expected.json` (27 loci) against the live `_TOOLS` registry + organism resolver + fact-shape schema in normal PR CI, so a malformed corpus edit fails the PR instead of only the weekly live run. Plus unit tests for the invariants, the failing-loci classifier, and the Phytozome TSV parser (+31 tests; suite 432 → 463).

**Changed**

- **Benchmark corpus grew 9 → 27 loci** — original 9 + 7 KEGG happy-path + 11 Phytozome native-id happy-path (one per organism). Latest full sweep: 250 assertions, 0 DRIFT / 0 FAIL / 11 EXCEPTION_OK, exit 0. The originally-flagged rice/soybean Phytozome `expects_exception` entries are **kept** as namespace-mismatch regression guards.
- **`README.md`** — tool-matrix row 9 (`kegg_pathways`) corrected from 4 to the actual 7 KEGG-supported organisms (adds barley/poplar/brachypodium, the v1.5 bridge extension); new "Scientific validation / drift detection" note in the Development section pointing to the benchmark, the monitoring workflow, and `docs/benchmarking.md`.
- **`docs/benchmarking.md`** extended with Cross-source invariants, KEGG/Phytozome happy-path, and Continuous-monitoring sections (incl. the three operator secrets the workflow needs).

**Operational**

- **New operator setup for monitoring to page:** add repo secrets `BENCHMARK_NTFY_URL`, `TS_OAUTH_CLIENT_ID`, `TS_OAUTH_SECRET` (OAuth client tagged `tag:ci`), then trigger one manual `gh workflow run benchmark.yml` to validate end-to-end — PR CI cannot exercise it (live calls + secrets) and the cron won't fire until its next slot.
- No new MCP tools/resources/prompts, no new dependencies, no HTTP-transport/auth/registry change.

## v1.7.0 — 2026-05-29

Remediates all 13 findings from the first multi-agent `/workflows` code audit of v1.6.0 (0 blockers / 4 important / 9 polish, each adversarially verified against live source). No release-blocker was found; this release closes contract inconsistencies, backfills the dispatch/batch/progress/consensus test gaps that let the v0.9 wrong-arg-key class ship undetected, and makes the cache + locus-validation contracts uniform across all backends. Happy-path behavior is unchanged. Minor (not patch) for the new `KeggPathways.organism` output field + the surface-wide input-validation tightening; not major (nothing removed; only undocumented extra args are now rejected). Audit + per-finding rationale: project memory `workflow_audit_2026-05-29.md`.

**Added**

- **`KeggPathways.organism`** — `kegg_pathways` / `batch_kegg_pathways` now echo the resolved canonical organism slug, matching every other species-scoped wrapper (`EnsemblPlantsLocus`, `GeneXrefs`, `LocusLiterature`, `StringInteractions`, `BarAIVInteractions`). The output model also now declares the conditionally-emitted `entrez_gene_id` field (present for the non-Arabidopsis KEGG↔Entrez bridge, absent for `ath`), so the advertised output schema matches runtime. (audit P3)
- **`additionalProperties: false` on all 28 single-locus/batch tool input schemas** — uniform reject-unknown-args contract matching the 4 synthesis tools. A misspelled or spurious arg key (e.g. `organsim=`) is now rejected at the boundary instead of silently dropped by the `args.get(...)` dispatcher. (audit I1/P4)
- **Coverage floor** — `[tool.coverage.report] fail_under = 92` in `pyproject.toml`, honored by the existing CI `pytest --cov` run; coverage can no longer regress silently. (audit P8)
- **Tests (+45):** `tests/test_server_dispatch.py` (every tool arm through `server._dispatch` with stubbed backends; identifier+default-organism routing; spec↔`TOOLS` lock; unknown-tool branch — audit I2), three batch tools incl. the two-stage `batch_locus_go_annotations` resolve-ok/QuickGO-404 split (I4), `tests/test_progress_bridge.py` (progressToken→Reporter bridge end-to-end — I3), `consensus_homologs` phase-1.b error arms (P7), `tests/test_server_schema.py` (P4 invariant), plus cache copy-on-hit / make-key-collision / bar trailing-newline / string_db separator regressions. server.py coverage 41%→91%, TOTAL 90%→94%.

**Changed**

- **`biological_context` prompt** — dropped the bogus `organism=` from the step-1 `gramene_homologs` instruction (both Arabidopsis and non-Arabidopsis branches). `gramene_homologs` accepts only `locus` + `homology_type`; the Gramene locus already encodes species, so the key was silently dropped — a model following the prompt could have believed it scoped to a species it never did. `organism=` is kept on the kegg/uniprot/string/atted steps where the tools accept it. (audit I1)
- **`TTLCache.get` / `set` now copy on read and store** (`copy.deepcopy`) — a consumer that mutates a returned value (or aliases it into tool output) can no longer corrupt the shared cache entry for the next concurrent reader. Fulfills the cache's own share-safety docstring promise at the store layer, making the read-only-cached-value contract uniform across all 9 backends in one place rather than per-helper. `ensembl_plants.lookup_locus` also rebuilt to construct a fresh dict instead of mutating the response in place. (audit P5)
- **`cache.make_key` params serialization** — JSON-serializes the sorted `(k, v)` pairs instead of joining with literal `&`/`=`, so a param value containing those separators can't alias a different param set. Order-invariance preserved. (audit P6)
- **`string_db.lookup_partners` now validates its identifier** via `validators.assert_valid_locus` — it was the lone locus-accepting backend that skipped pre-flight validation, letting an identifier with cache-key separators reach `make_key` unescaped. UniProt accessions and loci both match the `[A-Za-z0-9._-]` class, so only genuinely malformed input is rejected. (audit P6)
- **`bar.py` switched to the shared `\Z`-anchored validator** (`validators.assert_valid_locus`) at all three path-interpolating sites, replacing its local `$`-anchored regex (Python's `$` matched before a trailing newline). Now every path-interpolating backend rejects the same inputs. (audit P2)

**Fixed**

- **`bar.py` module docstring** column order corrected to match the verified ThaleMine index map (`brief_description`@3, `tair_short_description`@8; the nonexistent `display_name` removed). Code and tests already used the correct indices — this was a stale doc that could have misled a maintainer editing the constants. (audit P1)

**Operational impact**

- **Input contract tightening:** clients passing unrecognized arguments to any tool now receive a rejection instead of having the extra key silently ignored. No documented argument is affected; only typos/extras. Review any client that relied on passing ignored keys before upgrading.
- **Output additive:** `KeggPathways` gains `organism` (always present) and `entrez_gene_id` (present for non-Arabidopsis). Consumers reading specific fields are unaffected; strict-schema consumers gain two fields.
- No new MCP tools/resources/prompts. No new dependencies. No HTTP-transport, auth, or registry-metadata change.
- Verification: 432 passed / 41 skipped, coverage 94% (floor 92), `ruff check .` clean, CI green on 3.11 + 3.12.
- Docker tags `:1.7.0` / `:1.7` / `:latest` republish on tag-push; the demo host redeploy via `docker compose pull && docker compose up -d` (Diun is notifier-only per internal notes).

## v1.6.0 — 2026-05-26

Added `scripts/benchmark_annotations.py` — operator-runnable scientific-validation + drift detector covering all 9 backend modules + 5 synthesis pipelines against a curated 9-locus corpus. Twin-tier assertions: strict for stable facts (organism canonical, taxid, KEGG org code, gene_id prefix), tolerance-band for variable facts (annotation counts). Operationalizes external review critique #3 (scientific validation) + #4 (benchmark/eval script).

**Added**

- **`scripts/benchmark_annotations.py`** — driver script (single Python file, sync `main()`, async backend calls via `asyncio.run`). Reuses production async code path; no new HTTP logic. Per-organism `signal.alarm(120)` walltime guard. 2s sleep between organism-blocks. Verdict enumeration: PASS / DRIFT / FAIL / EXCEPTION_OK / EXCEPTION_BAD / EXCEPTION_DIFFERENT / TIMEOUT / SKIPPED.
- **`scripts/benchmark_annotations.expected.json`** — frozen baseline corpus (9 loci × 12 tools = 92 assertions). Hand-curated stable facts + first-run-captured variable facts with default 25% tolerance bands and floors. Re-baselineable via `--regenerate-baseline-all` (interactive confirmation) or `--regenerate-baseline <locus> <key>` (per-key).
- **`scripts/benchmark_annotations.last_run.json`** — most-recent run output committed for diff visibility against `expected.json`.
- **`docs/benchmarking.md`** — operator guide (read-the-table / triage-drift / re-baseline / pre-release ritual / known sparse-coverage caveats).

**First-attested baseline**

- 92 assertions / 81 PASS / 11 EXCEPTION_OK / 0 DRIFT / 0 FAIL. Exit code 0.
- 11 EXCEPTION_OK cases: 8 KEGG NotFoundError (rice/maize/soybean/barley/poplar/brachypodium chr1-first-gene loci aren't pathway-annotated; bridge mechanism still validated via resolved Entrez ID in error message) + 2 KEGG OrganismNotSupported (wheat + tomato matrix-falsified) + 1 Phytozome NotFoundError (rice + soybean canonical loci return empty BioMart response; possibly upstream data drift).
- No KEGG happy-path is currently validated — pathway-annotated loci per organism would need to be operator-selected; out of scope for v1.6.

**Operational impact**

- Non-breaking. No runtime code change. No new dependencies. No new MCP tool/resource/prompt. No CI changes.
- Added to per-release ritual: run `benchmark_annotations.py` pre-tag; pin summary counts in deploy memo. Establishes per-release benchmark history.
- Exit codes: 0 = all PASS+DRIFT (safe to ship). 1 = any FAIL (block release; investigate). 2 = script error.
- Default sweep ~3-5 min wall (without `--include-blast`); ~10-15 min with BLAST opt-in.
- Frozen baseline + tolerance bands honor the v1.4.0 #10 doctrine: Ensembl/KEGG/UniProt drift on ~6-monthly release cycles surfaces as DRIFT, not FAIL.
- Docker tags `:1.6.0` / `:1.6` / `:latest` republish on tag-push; the demo host redeploy via `docker compose pull && docker compose up -d` (Diun is notifier-only per internal notes). No HTTP-transport, auth, or registry-metadata change.

## v1.5.0 — 2026-05-25

KEGG ↔ NCBI Entrez bridge extended to 3 additional organisms: barley (`hordeum_vulgare` → `hvg`), poplar (`populus_trichocarpa` → `pop`), Brachypodium (`brachypodium_distachyon` → `bdi`). `kegg_pathways` and `batch_kegg_pathways` now exercise the v1.4.0 bridge for these organisms instead of raising `OrganismNotSupported` at the matrix guard. The bridge mechanism is unchanged from v1.4.0 — these organisms passed the same Ensembl Plants `/xrefs/id → EntrezGene → KEGG /link/pathway` round-trip; v1.4.0 helpers in `kegg.py` are organism-agnostic and required no code change. Frozen probe evidence at `scripts/probe_kegg_bridge_candidates.json`.

**Added**

- **`kegg_org_code` flipped from `None` → populated for 3 matrix organisms:** `hordeum_vulgare` (`"hvg"`), `populus_trichocarpa` (`"pop"`), `brachypodium_distachyon` (`"bdi"`). The matrix guard at `organisms.kegg_org_code_for` now accepts these organisms; `OrganismNotSupported` is no longer raised for them.
- **`scripts/probe_kegg_bridge_candidates.py`** — operator/CI tool that probes each candidate organism's chromosome-1 first protein-coding locus through Ensembl `/info/assembly` (to discover the chromosome region name), `/overlap/region` (to pick the first gene), `/xrefs/id` (to check for EntrezGene cross-references), and KEGG `/link/pathway` (to confirm the org code is accepted). Emits a structured `pass` / `falsified` verdict per organism. Reusable for future organism additions.
- **`scripts/probe_kegg_bridge_candidates.json`** — frozen probe evidence for the 8 v1.5-scope organisms (verdict, observed cross-reference dbnames, chr1 probe locus, Entrez Gene ID, KEGG pathway count for the specific probe locus). Matrix line comments in `organisms.py` cite this artifact.

**Probed but still deferred**

- 5 organisms still raise `OrganismNotSupported` at matrix-guard time because Ensembl Plants `/xrefs/id` does not expose `EntrezGene` cross-references for the probed chr1-first-gene locus (only `ArrayExpress`-tier dbs): `triticum_aestivum`, `sorghum_bicolor`, `vitis_vinifera`, `medicago_truncatula`, `solanum_lycopersicum`. Matrix comments in `src/plant_genomics_mcp/organisms.py` document the probe date and observed cross-reference dbnames per organism. A UniProt → Entrez two-hop bridge is a candidate v1.6+ mechanism for organisms returning only non-EntrezGene cross-references; no version commitment (the UniProt fallback has not been probed against these loci).

**Pathway-annotation coverage caveat**

- The 3 v1.5 pass organisms' chr1-first-gene loci (the probe loci) happen to have 0 KEGG pathway annotations. Calling `kegg_pathways(<chr1-first-gene>, organism="hordeum_vulgare")` etc. raises `NotFoundError` ("no pathway memberships") — the bridge mechanism fires, the gene_id is constructed, but KEGG returns an empty pathway body. This matches v1.4.0 behavior for any un-annotated rice/maize/soybean locus. KEGG indexes 163 pathways for each of `hvg`/`pop`/`bdi`; pathway-annotated loci within these organisms return real data. The v1.5 ship-set widens which organisms the bridge CAN serve, not which loci are KEGG-annotated.

**Operational impact**

- Non-breaking. The 3 newly-enabled organisms previously raised `OrganismNotSupported` at resolution time, so no live consumer has stable behavior to regress against.
- Output schema unchanged — the additive `entrez_gene_id` field shipped in v1.4.0 appears for the expanded organism set; Arabidopsis still omits it.
- One additional Ensembl `/xrefs/id` call per newly-enabled `kegg_pathways` invocation, same shape as v1.4.0. Both calls share their respective `_CACHE` TTL (~24h); cold call ≈ 1 Ensembl + 1 KEGG `/link` + N KEGG `/get` in parallel (or zero KEGG `/get` if `/link` returned empty → NotFoundError); warm call hits zero network.
- `batch_kegg_pathways` picks up the new organisms automatically via composition — it fans out to `lookup_pathways` per locus.
- Docker tags `:1.5.0` / `:1.5` / `:latest` republish on tag-push; the demo host redeploy via `docker compose pull && docker compose up -d` (Diun is notifier-only per internal notes). No HTTP-transport, auth, or registry-metadata change.

## v1.4.0 — 2026-05-25

KEGG ↔ NCBI Entrez bridge — `kegg_pathways` + `batch_kegg_pathways` now return real pathway memberships for rice (`oryza_sativa` / `osa`), maize (`zea_mays` / `zma`), and soybean (`glycine_max` / `gmx`) instead of `OrganismNotSupported`. The v1.1.0 KEGG migration intentionally left `kegg_org_code = None` for these organisms because KEGG's non-Arabidopsis scopes index NCBI Entrez Gene IDs, not the community locus namespaces (RAP-DB, MaizeGDB, SoyBase) the rest of the project speaks. v1.4.0 adds the missing locus → Entrez bridge via Ensembl Plants `/xrefs/id`. Tomato (`solanum_lycopersicum`) and the other 7 matrix organisms remain `kegg_org_code=None` — tomato was falsified at pre-impl probe (Ensembl /xrefs does not expose `EntrezGene` for tomato, only `ArrayExpress`; deferred to v1.5.0 via a different mechanism), and the other 7 are queued for a future wave once the bridge proves stable in the wild.

**Added**

- **Locus → Entrez bridge inside `kegg.py`.** Private async helper `_resolve_locus_to_entrez_id(client, locus, *, organism)` reads `ensembl_plants.lookup_xrefs(...)["by_db"]["EntrezGene"][0]` and raises `NotFoundError` with `"none from EntrezGene"` context if the locus has no EntrezGene cross-reference. When multiple EntrezGene xrefs exist (rare — read-through fusions, pseudogene/parent pairings), first-wins. Pure module-private — no new MCP tool, no new exported helper. The decision to keep the bridge inside `kegg.py` rather than promote to a standalone `entrez.py` is YAGNI: KEGG is the only consumer today. If v1.5+ adds another Entrez-bound consumer, refactor then.
- **Soybean locus normalizer `_normalize_locus_for_ensembl(locus, organism_canonical)`.** Soybean's community locus (`Glyma.04G220900` per SoyBase) is NOT what Ensembl Plants indexes (`GLYMA_04G220900` — uppercase + underscore). The bridge organism-aware-rewrites inside the helper so the user-facing `locus` field stays the SoyBase form. Other organisms and already-normalized inputs pass through unchanged. Scoped to the KEGG bridge — `ensembl_plants.lookup_xrefs` is exposed as its own MCP tool with other callers and is left untouched.
- **`entrez_gene_id` output field on `lookup_pathways`** for the bridge-firing case. Additive — omitted from the output when the bridge didn't fire (Arabidopsis). Schema stays loose: no `entrez_gene_id: null` placeholder.

**Changed**

- **`organisms.ORGANISMS["oryza_sativa"].kegg_org_code` flipped from `None` → `"osa"`**; same for `zea_mays` → `"zma"` and `glycine_max` → `"gmx"`. The matrix guard at `organisms.kegg_org_code_for` now accepts these 4 organisms (Arabidopsis + 3 new); the other 8 still raise `OrganismNotSupported(backend="kegg", ...)` pre-HTTP.
- **`kegg_pathways(locus, organism=...)` output schema gains `entrez_gene_id` for the 3 newly-supported organisms.** `kegg_gene_id` for the 3 newly-supported organisms is `<code>:<entrez-id>` (e.g., `osa:4326813`) rather than the `<code>:<community-locus>` form a naive port would have produced. No live consumer existed pre-v1.4.0 — the prior call path raised `OrganismNotSupported` before reaching output.
- **`kegg.lookup_pathways` dispatches on `org_code != "ath"`** to bridge; Arabidopsis continues to splice `gene_id = f"ath:{locus}"` with no bridge call.
- **Two existing kegg tests** (`test_lookup_pathways_unsupported_organism_raises`, `test_live_kegg_non_arabidopsis_raises_unsupported`) **swapped their organism from rice → wheat** (`triticum_aestivum`) so they continue to guard the deferred-organism branch post-bridge.

**Operational impact**

- Non-breaking. The 3 in-scope organisms previously raised `OrganismNotSupported` at resolution time, so no live consumer could have stable behavior to regress against.
- One additional Ensembl `/xrefs/id` call per non-Arabidopsis `kegg_pathways` invocation. Both calls (Ensembl + KEGG) share their respective `_CACHE` TTL (~24h) and pipeline across the same `httpx.AsyncClient` — cold call ≈ 1 Ensembl + 1 KEGG `/link` + N KEGG `/get` in parallel; warm call hits 0 network.
- Pre-impl probe confirmed live coverage (`scripts/verify_organisms.py` matrix re-probe ready): rice `Os01g0100100` → `EntrezGene 4326813`, maize `Zm00001eb000010` → `103644366`, soybean `GLYMA_01G001700` → `100810680`. Tomato `Solyc01g005610.3` returned only `ArrayExpress` — bridge mechanism falsified for tomato, deferred to v1.5.0 with a different mechanism (UniProt → Entrez two-hop, or NCBI Datasets).
- `batch_kegg_pathways` picks up the bridge automatically via composition — it fans out to `lookup_pathways` per locus.
- Docker tags `:1.4.0` / `:1.4` / `:latest` republish on tag-push; Diun on the demo host auto-redeploys the hosted demo. No HTTP-transport, auth, or registry-metadata change.

## v1.3.0 — 2026-05-24

**BREAKING** for `consensus_homologs` callers: the synthesis compose now passes `homology_type="all"` to `gramene.lookup_homologs` instead of relying on the module default `"ortholog"`. The semantic contract widens from "cross-species ortholog consensus" to "all-homology consensus" — within-species paralogs (Gramene `within_species_paralog` filter class) are now eligible for the Gramene set on every `consensus_homologs` call. Live test `test_consensus_homologs_live_at1g01010` (passed v1.2.0 unit suite but failed post-deploy real-execution) now returns 9 two-source picks for AT1G01010 and 2 for AT5G38420.

**Fixed (causal — mechanism removal, root cause was data-scope, not code)**

- **`consensus_homologs` now produces non-empty 2-source intersections for Arabidopsis-rooted queries.** v1.2.0's UniProt-accession pivot was the correct mechanism removal for the v0.8 defline-regex namespace bug, but post-deploy real-execution against `AT1G01010` revealed a structurally disjoint biological scope between the two sources: NCBI BLAST `blastp` vs `swissprot` ranks hits by sequence identity, so its top-N is dominated by **within-species paralogs** (e.g. `AT5G38420` → other RBCS isoforms `P10795`/`P10796`/`P10798`). Gramene `homology_type="ortholog"` — the module default at `gramene.py:64-68`, inherited at `synthesis.py:858` — explicitly excludes the `within_species_paralog` filter class. The two sources' output sets were therefore disjoint at the biological-scope layer, **before** any UniProt-acc dedup ran. Switching the compose to `"all"` aligns Gramene's filter scope with BLAST's actual ranking behavior. Validated via jobd job 801 (760s, laptop): `AT1G01010` → 9 shared accs (A4VCM0, A8MQY1, B5X570, O81913, O81914, Q5PP28, Q9FFI5, Q9M126, Q9SCK6); `AT5G38420` → 2 shared (P10795, P10796). Per `feedback_causal_vs_bandaid`: switching the filter (Option A in the recon memo) is mechanism removal — alternative options C/D (weakening the live-test assertion / xfail) were band-aids hiding the upstream scope mismatch.

**Changed (semantic contract, not signature)**

- **`synthesis.consensus_homologs` Gramene phase now includes within-species paralogs.** No tool signature or output-schema change; the same compose still emits `uniprot_accession`/`target_species`/`n_sources`/`sources`/`mean_identity`/`score`/`gramene_hit`/`blast_hit` keys per consensus row. Callers that depended on Gramene rows being strictly cross-species (one2one/one2many/many2many) will now see within-species paralog rows mixed in, with `target_species` matching the input organism. Filter downstream if you need the prior behavior.

**Operational impact**

- Docker tags `:1.3.0` / `:1.3` / `:latest` republish on tag-push; Diun on the demo host auto-redeploys the hosted demo. No HTTP-transport, auth, or registry-metadata change.
- Module-level `gramene.lookup_homologs(client, locus)` (with no `homology_type` kwarg) still defaults to `"ortholog"` — only the synthesis compose is affected. Direct callers of `gramene.lookup_homologs` see no behavior change.
- Unit tests pass unchanged: the Gramene fixture uses `ortholog_one2one`, which is in both the `"ortholog"` and `"all"` filter sets, so `homology_type` does not leak to the mocked HTTP layer.

## v1.2.0 — 2026-05-24

**BREAKING** for `consensus_homologs` callers: the per-consensus row dedup key + output schema flip from Gramene-locus-token to UniProt accession. `target_locus_normalized` (string, lowercased species-prefix-stripped locus) is removed; `uniprot_accession` (string, BLAST `.N` version suffix stripped, SWISSPROT-preferred from Gramene xref) takes its place. `target_species` semantics narrow: in v1.1.x it could be inferred from either source's locus token; in v1.2.0 it's sourced exclusively from the Gramene xref `system_name` field and is `None` for BLAST-only rows. Gramene homologs whose UniProt xref returns no accession (~half of v69 entries in fringe organisms like cucurbits + bryophytes) are now dropped from the consensus rather than emitted as 1-source rows. Live test `test_consensus_homologs_live_at1g01010` (red since v0.8 ship) now passes; root cause was an architectural namespace mismatch, not the threshold or fixture choice the prior investigation memo suggested.

**Fixed (causal — root cause was load-bearing)**

- **`consensus_homologs` cross-source dedup now actually works.** v0.8–v1.1.1 dedupped Gramene homologs against BLAST hits on a normalized locus-token namespace built by stripping Gramene's `<SPECIES>_` prefix off `target_locus` strings and parsing `OS=...GN=...` tokens from each BLAST hit's `description` field. Gramene's `fl=homology` projection returns species-prefixed locus IDs (`ORYSA_OS01G0100100`); NCBI BLAST against SwissProt returns deflines in `RecName: Full=...; Short=...` format with **no** `OS=` / `GN=` tokens (the `OS=`/`GN=` convention is EBI's, not NCBI's). The locus-token namespace and the defline-parse namespace never overlapped, so `n_sources==2` was structurally unreachable across the entire v0.8→v1.1.1 series; every consensus row was 1-source even when the same gene appeared in both backends. Fix shifts the join key to UniProt accession, which both backends carry natively: Gramene exposes it via the `fl=xrefs` projection (Uniprot/SWISSPROT preferred, Uniprot/SPTREMBL fallback) and BLAST returns it as `hit['accession']` (e.g. `sp|Q5VMS9.1|Y_ORYSJ`) after a `.N` version-suffix strip. Mechanism removal, not a tripwire fix — the stale regexes and the parser are deleted, not bypassed.

**Added**

- **`src/plant_genomics_mcp/gramene.py:fetch_homolog_enrichment_batch(client, loci, *, chunk_size=100)`** — new module helper. Enriches a list of Gramene loci with their preferred UniProt accession + `system_name` (organism slug) via the `/v69/genes?idList=...&fl=_id,xrefs,system_name` projection, batched comma-separated and chunked for URL-length safety on long homology lists. Returns a dict total over the input list: every input locus maps to `{"uniprot_acc": <SWISSPROT or SPTREMBL or None>, "system_name": <slug or None>}` so callers' joins don't need to handle `KeyError`. Same 24h cache as `lookup_homologs` (v69 is a frozen release).
- **`consensus_homologs` envelope now has 5 steps.** New `step=5, tool="gramene_homolog_enrichment"` row sits after the parallel `gramene_homologs` + `blast_sequence` gather. All 4 early-exit paths (unknown organism, phase-1 UniProt failure, phase-1.b sequence-fetch PlantGenomicsError, phase-1.b sequence-fetch HTTPError) emit a 5-row envelope with step 5 `_skipped` so envelope shape stays stable across success and failure paths.

**Removed (deleted — not deprecated)**

- **`synthesis._BLAST_DEFLINE_GN`**, **`_BLAST_DEFLINE_OS`**, **`_PLANT_LOCUS_TOKEN`**, **`_GRAMENE_SPECIES_PREFIX`**, **`_GRAMENE_PREFIX_TO_SPECIES`** — five module-level regex / prefix-map constants. None had callers outside `_parse_blast_subject_for_consensus` and `_normalize_locus_token`, both also deleted.
- **`synthesis._normalize_locus_token`**, **`synthesis._species_from_gramene_locus`**, **`synthesis._parse_blast_subject_for_consensus`** — three internal helpers that propped up the broken locus-token dedup. Their unit tests (`test_parse_blast_subject_extracts_species_and_gene_from_swissprot_defline`, `test_parse_blast_subject_falls_back_to_plant_locus_token`, `test_parse_blast_subject_returns_nones_for_unparseable`, `test_normalize_locus_token_strips_species_prefix_and_lowercases`) are removed from `tests/test_synthesis.py`. The three compose-level tests (`test_consensus_homologs_dedupe_groups_by_normalized_locus`, `test_consensus_homologs_scoring_prefers_two_source_hits`, `test_consensus_homologs_single_source_degenerates_gracefully`) are rewritten on the new compose signature.
- **Consensus row fields `target_locus_normalized` and the species-inferred-from-locus-token branch of `target_species`** — both removed from `_consensus_homologs_compose` output. Callers reading these fields will see `KeyError` / `None` respectively.

**Changed (signature)**

- **`synthesis._consensus_homologs_compose(gramene_payload, blast_payload, top_n=...)` → `_consensus_homologs_compose(gramene_payload, blast_payload, xref_map, *, top_n)`.** New required positional `xref_map` carries the per-locus UniProt-accession + system-name enrichment from `gramene.fetch_homolog_enrichment_batch`. Pass `xref_map={}` for BLAST-only callers; Gramene-bearing payloads need a real map or every Gramene homolog drops out. Output dict keys: `uniprot_accession`, `target_species`, `n_sources`, `sources`, `mean_identity`, `score`, `gramene_hit`, `blast_hit`.

**Operational impact**

- No HTTP-transport, auth, or registry-metadata change; the breaking surface is a single tool's output schema. Docker tags `:1.2.0` / `:1.2` / `:latest` republish on tag-push; Diun on the demo host auto-redeploys the hosted demo.
- Known coverage gap, **documented not papered-over**: ~half of Gramene v69 entries in fringe organisms (cucurbits, bryophytes — e.g. `Cla97C03G067000`, `Mp4g11910`) have no Swiss-Prot or TrEMBL xref. Without an accession they can't dedup with BLAST, so they're dropped from the consensus rather than diluting it with 1-source rows. Expanding the fallback to species+gene-name on those organisms is a v1.3 candidate.
- BLAST-only consensus rows now report `target_species=None` (was: best-effort parse from defline tokens, often `None` anyway against SwissProt). The NCBI SwissProt defline (`RecName: Full=...`) has no `OS=` species token, and we don't pay for a per-hit UniProt lookup to recover it; if you need species per BLAST hit, fetch the UniProt record from `uniprot_accession` yourself.

## v1.1.1 — 2026-05-24

Bug fix: STRING locus inputs failed for any organism where the locus has multiple valid UniProt accessions and STRING canonicalizes on a different one than our resolver picks. Surfaced as a 404 on rice `Os01g0100100` (live test `test_live_string_rice_locus_resolves_and_returns_partners`): our `uniprot.lookup_locus` returned the Swiss-Prot `Q0JRI1`, but STRING's species-canonical pick for that locus is the TrEMBL `A0A0P0UX28`, so the subsequent STRING call 404'd.

**Fixed**

- **`string_db.lookup_partners` now passes loci to STRING unchanged.** The v1.0.x → v1.1.0 codepath wrapped STRING in a UniProt pre-resolve step: any input that didn't match `_looks_like_accession()` was sent to `uniprot.lookup_locus` first, and the returned UniProt accession was passed to STRING's `/api/json/interaction_partners`. That step was architecturally redundant — STRING's own resolver handles loci directly — and produced wrong-accession 404s whenever a locus had multiple valid UniProt accessions and STRING canonicalized on a different one than UniProt's reviewed-first heuristic. v1.1.1 drops the pre-resolve entirely; loci and accessions both pass through, and `result["accession"]` surfaces STRING's species-canonical pick extracted from `stringId_A` (e.g. `AT1G01010.1` for arabidopsis loci, `A0A0P0UX28` for the rice case above).
- **Removed `string_db._looks_like_accession` helper + `_UNIPROT_RE` regex constant + `uniprot` module import from `string_db.py`** — all only existed to gate the now-deleted pre-resolve branch. Two unit tests covering the helper (`test_looks_like_accession_rejects_trailing_garbage`, the parametrized `test_looks_like_accession`) were removed; `test_lookup_partners_with_locus_input_resolves_first` was rewritten as `test_lookup_partners_with_locus_passes_through`, asserting the locus reaches STRING directly with no intermediate UniProt fetch.
- **`synthesis.biological_context_synth`** — the phase-2 STRING call now receives the original `locus`, not the phase-1 UniProt accession. The envelope still surfaces `uniprot_accession` from phase-1 unchanged.

**Operational impact**

- No schema change; tool signatures and registry metadata unchanged. PyPI republish + Diun-driven Docker retag on the demo host only.
- Live STRING tests against both arabidopsis (`Q0WV96`) and rice (`Os01g0100100`) pass post-fix.

## v1.1.0 — 2026-05-24

Polish bundle — two BREAKING contract tightenings on the multi-organism resolver, one HTTP-transport correctness fix, and a small bag of plan-T1–T4 cleanups. Two backends (KEGG, ATTED-II) that were Arabidopsis-only as of v1.0.4 now thread `organism=` through the same resolver chain as the other 9 backends — both raise `TypeError` if called without `organism=`, matching the rest of the multi-organism surface from v0.9 onward. KEGG resolves the organism to a per-organism KEGG `org_code` (e.g. `ath:`, `osa:`); ATTED-II resolves to a per-organism frozen release ID (e.g. `Ath-u.c4-0`, `Osa-u.c1-0`). Five of the 12 curated organisms (wheat, sorghum, barley, poplar, brachypodium) lack ATTED-II coverage and raise `OrganismNotSupported` before any HTTP fires; live coverage is observable at the `pgmcp://organisms/coverage` resource.

**Breaking — KEGG**

- **`kegg_pathways` + `batch_kegg_pathways` now require `organism=`.** v1.0.x hard-coded an `ath:` prefix on every locus and dropped the caller's organism intent on the floor. v1.1.0 makes the contract explicit: calls passing only `locus=` raise `TypeError`. To preserve prior behavior, add `organism="arabidopsis_thaliana"`. For other plants, pass any of the supported organism forms — slug (`"oryza_sativa"`), scientific name (`"Oryza sativa"`), common name (`"rice"`), or NCBI taxid (`4530`). The resolver picks the per-organism KEGG `org_code` (`osa:` for rice) and splices it onto the locus before the `/link/pathway/` call.
- Live KEGG `/link/pathway` is case-sensitive on the `<org>:<locus>` argument as of KEGG release 118.0 (2026-05-26). v1.0.x callers got lucky because every Arabidopsis locus was already upper-cased after the `ath:` prefix; v1.1.0 preserves the caller's case verbatim.
- KEGG's non-Arabidopsis organism scopes index NCBI Entrez Gene IDs, **not** RAP-DB (`Os…`), MaizeGDB (`Zm…`), or other community locus namespaces. Calling `kegg_pathways` with a RAP-DB rice locus + `organism="oryza_sativa"` will return zero pathways even though KEGG actually has rich rice coverage indexed under Entrez IDs. A locus → Entrez bridge is deferred to a follow-up — see GitHub issues.

**Breaking — ATTED-II**

- **`atted_coexpression` + `batch_atted_coexpression` now require `organism=`.** v1.0.x exposed a module-level `atted.ATTED_RELEASE = "Ath-u.c4-0"` constant and ignored organism intent entirely; v1.1.0 drops the constant and resolves the release per organism via `organisms.atted_release_for(query)`.
- ATTED-II coverage is narrower than the 12-organism matrix. The 7 covered organisms (`arabidopsis_thaliana`, `oryza_sativa`, `zea_mays`, `solanum_lycopersicum`, `glycine_max`, `vitis_vinifera`, `medicago_truncatula`) each have a frozen release ID; the remaining 5 (`triticum_aestivum`, `sorghum_bicolor`, `hordeum_vulgare`, `populus_trichocarpa`, `brachypodium_distachyon`) raise `OrganismNotSupported` before any HTTP fires, with the human-readable list surfaced on the exception.
- Coverage matrix verified by `scripts/verify_organisms.py probe_atted` against `https://atted.jp/api5/` on 2026-05-24 — every populated release ID is the live current ID, not a stale guess.

**Added**

- **`src/plant_genomics_mcp/organisms.py`** — `OrganismRecord` gains `kegg_org_code: str | None` and `atted_release: str | None` fields. Two new module accessors `organisms.kegg_org_code_for(query)` and `organisms.atted_release_for(query)` resolve through the existing alias index and raise `OrganismNotSupported(backend=..., supported=...)` when the resolved record has the slot set to `None`. The matrix is populated for all 12 curated organisms — 12 KEGG codes (every organism is in KEGG), 7 ATTED-II releases (5 unsupported).
- **`scripts/verify_organisms.py`** — extended with `probe_kegg` + `probe_atted` to ground-truth-verify every `kegg_org_code` and `atted_release` against the live upstreams before release. `probe_kegg` rejects 200+HTML error pages from KEGG's intercept HTML (T4 review nit fix); `probe_atted` parses the `Ath-u.c4-0` release identifier shape and confirms `gene/topN` returns a non-empty `result_set`.
- **`pgmcp://organisms/coverage` resource** — adds `kegg` and `atted` columns alongside the existing `ensembl_plants`, `phytozome`, `uniprot`, etc. columns. Clients can now read the full per-backend support matrix from a single resource without instantiating every backend.
- **Codecov badge + CI coverage upload.** README front-page badge + `.github/workflows/ci.yml` uploads `coverage.xml` from the `pytest --cov` step to Codecov on every push. Coverage today: 90% (2026 stmts).

**Changed**

- **`batch.batch_ensembl_plants_lookup_locus`** — now retries 429/5xx via the shared `_http.request_with_retry` helper (Retry-After capped at 60 s, Wave B2 contract). Closes the explicit "scheduled for v1.1" gap left at `batch.py:107-114` when the helper was introduced in v1.0.3. Misses (null record per ID in the upstream batch response) still surface as `[NotFoundError]` entries in the per-locus `errors` map; the whole batch only fails when the upstream call exhausts the retry budget.

**Fixed**

- **HTTP transport: `Starlette(redirect_slashes=False)`.** v1.0.x's default Starlette behavior emitted a 307 on `GET /mcp` (no trailing slash) pointing at `http:///mcp/` — a scheme-downgrade because Starlette generates the `Location` header from the inner request that the reverse proxy has already terminated as `http`. Behind Tailscale Funnel or any HTTPS-terminating reverse proxy, the resulting `Location: http://...` broke HTTPS-only clients. v1.1.0 disables the auto-redirect entirely — clients should register with the trailing-slash form (`/mcp/`); `GET /mcp` now returns a flat 404 from Starlette's route resolver.

**Operational impact**

- Docker images retag `:1.1.0` / `:1.1` / `:latest` on tag-push; Diun on the demo host auto-redeploys the hosted demo. After the redeploy, `curl -sI https://<demo-host>/mcp` returns `404` (was `307` with the broken `Location`); `curl -sI https://<demo-host>/mcp/` with the bearer token returns `200`/`406` per the streamable-HTTP handler.
- MCP registry metadata (short description, `mcp-name` token) unchanged — no `mcp-publisher publish` re-submit needed beyond the PyPI version bump.

## v1.0.4 — 2026-05-24

Registry-publish unblocker. Adds the `mcp-name: io.github.musharna/plant-genomics-mcp` ownership-verification token to the README footer so `mcp-publisher publish` can validate that the PyPI package owner controls the MCP namespace. PyPI versions are immutable, so this is a metadata-only re-release on top of v1.0.3 — no code, schema, or behavior changes. OCI image stays at `ghcr.io/musharna/plant-genomics-mcp:1.0.3` (the registry's ownership check is PyPI-specific).

- **`README.md`** — new `## MCP registry` section above License with the literal `mcp-name:` token in a fenced block.
- **`pyproject.toml`** / **`src/plant_genomics_mcp/__init__.py`** — version bump 1.0.3 → 1.0.4.
- **`server.json`** — top-level `version` and `packages[pypi].version` both → 1.0.4; OCI entry unchanged.
- **No tests affected** — pure documentation/metadata.

## v1.0.3 — 2026-05-24

Internal refactor — extracts the duplicated 429/5xx-retry + `Retry-After`-cap + progress-notification + status→typed-exception loop from 9 backend modules into a single shared helper `plant_genomics_mcp._http.request_with_retry()`. Behavior is preserved: same retry budget (3), same retryable status set (`429, 500, 502, 503, 504`), same 60s `Retry-After` cap from v1.0.0 Wave B2, same exception classes (`NotFoundError`, `RateLimitError`, `UpstreamUnavailableError`, `PlantGenomicsError`). No API changes; no tool-surface changes; no schema changes. Pure code-deduplication ahead of the v1.1 BAR + StringDB + Gramene shape evolution where divergent retry behavior would otherwise drift further.

- **New `src/plant_genomics_mcp/_http.py`** — `request_with_retry(client, method, url, *, service, params=None, data=None, headers=None, timeout, max_retries)` returns the raw `httpx.Response` so each caller retains control of JSON/text parsing and per-backend `cache.TTLCache` write-through. Optional `not_found_returns` parameter accepts a sentinel (used by KEGG, which returns empty-body 404s rather than raising).
- **Migrated callers (9 modules):** `ensembl_plants.py`, `kegg.py`, `bar.py`, `atted.py`, `europe_pmc.py`, `gramene.py`, `quickgo.py`, `string_db.py`, `phytozome.py` (POST variant), `uniprot.py` (3 inline sites — `_search`, `_fetch_by_accession`, `fetch_sequence`; the latter two wrap with `try/except NotFoundError` to preserve the canonical "UniProt has no entry/FASTA for accession=X" message that several tests assert on).
- **Test-only change:** `tests/test_ensembl_plants.py` now patches `_http.asyncio.sleep` instead of `ensembl_plants.asyncio.sleep` to intercept retry backoff (the sleep call moved into the shared helper).
- **Verification:** full suite green (350 passed, 34 skipped — same counts as v1.0.2). Live tests gated by `PLANT_GENOMICS_MCP_LIVE=1` were not re-run; the migration is a pure code move, not a wire-protocol change.
- **No operational impact.** Docker images `:1.0.3` / `:1.0` / `:latest` retag on merge; Diun on the demo host auto-redeploys. Behavior on the hosted demo at `https://<demo-host>/mcp` is unchanged.

## v1.0.2 — 2026-05-23

Hot-fix — repairs the BAR backend, which was DOA in v1.0.0 and v1.0.1. The `bar` module was missing from the `from plant_genomics_mcp import (...)` block in `server.py`, so any dispatch of `bar_gene_summary`, `bar_efp_expression`, or `bar_aiv_interactions` raised `NameError: name 'bar' is not defined` at runtime — three of the 32 tools (plus their batch variants and the silently-aliased `tair_locus_info`) were unusable over stdio/HTTP. Existing BAR unit tests passed because they call `bar.gene_summary(...)` directly and never exercise the server-level dispatcher. Also fixes the related ruff lint failure that has been red on `main` since v1.0.0 (`F821 Undefined name 'bar'` ×3 in `server.py`, `E402 Module level import not at top of file` in `tests/test_organisms.py`).

- **`src/plant_genomics_mcp/server.py`** — add `bar,` to the import block (alphabetic position between `batch,` and `blast,`), restoring the binding the dispatcher relies on.
- **`tests/test_bar.py`** — new regression test `test_dispatch_bar_gene_summary_resolves_bar_module` routes through `server._dispatch("bar_gene_summary", ...)` with mocked HTTPX so any future drop of the `bar,` import fails CI loudly. Module-level direct-call tests stayed green through the bug; this test pins the _dispatch path_ contract.
- **`tests/test_organisms.py`** — move the `from plant_genomics_mcp.errors import (...)` block above the test function defs (E402 cleanup).
- **Operational impact.** The hosted demo has been silently 500-ing on BAR tool calls for the v1.0.0 → v1.0.1 window (~few hours). The Docker pipeline retags `:1.0.2` / `:1.0` / `:latest`; Diun on the demo host auto-redeploys.

## v1.0.1 — 2026-05-23

Security patch — closes the v1.0.0 fail-open gap on the HTTP transport. **Breaking change for self-hosters:** `PLANT_GENOMICS_MCP_HTTP_TOKEN` is now REQUIRED and must be at least 32 characters; `plant-genomics-mcp-http` (and any direct `build_app()` caller) aborts at startup with `SystemExit` if the env var is absent or too short. v1.0.0 documented this as fail-closed but the code shipped fail-open-on-absent; v1.0.1 makes the code match the spec. `/healthz` remains unauthenticated for liveness probes; stdio transport is unaffected.

- **`src/plant_genomics_mcp/server_http.py:build_app()`** — reads `PLANT_GENOMICS_MCP_HTTP_TOKEN` from the env, raises `SystemExit` with an actionable message (suggests `openssl rand -hex 32`) when the value is missing or `< _MIN_TOKEN_LEN = 32` chars. The dead `if expected_token:` guard inside `handle_mcp` is removed — the auth gate now runs unconditionally on every `/mcp` request, since the env var is guaranteed non-empty by construction.
- **`tests/test_http_transport.py`** — 3 new tests pinning the contract (abort-on-absent, abort-on-short, succeed-at-32-chars); existing tests refactored onto a `_VALID_TOKEN = "x" * 32` constant and an autouse fixture that sets a valid token by default; the obsolete `test_mcp_open_when_token_unset` (which asserted the fail-open mechanism we just removed) is deleted.
- **Upgrade path.** The hosted demo deployment's `.env` already satisfies the new contract (the 64-char token written during the v1.0.0 deploy is well over 32 chars). Self-hosters who relied on the documented-but-never-shipped fail-open default must now set the env var or the container will refuse to start.

## v1.0.0 — 2026-05-23

First stable release. No new backends or tools — the 32-tool, 11-backend surface from v0.10.0 is the 1.0 contract. What this tag carries is the pre-1.0 readiness sweep across three waves (audit memo `docs/superpowers/audits/2026-05-23-pre-1.0-readiness.md`): resolver-hygiene cleanup, security-hardening for the hosted HTTP endpoint, and API-polish for long-term schema stability.

**Wave A — resolver hygiene (5 commits, A1-A5):**

- **`scripts/verify_organisms.py` repaired** — was crashing at import on the removed `phytozome.KNOWN_ORGANISMS` symbol; now reads `phytozome_int` from the v0.9 `organisms.ORGANISMS` registry.
- **Phytozome IDs backfilled for all 12 organisms** — 7 of 12 records had `phytozome_int = None`; live-probed and populated so `phytozome_lookup_locus` no longer raises `OrganismNotSupported` for most non-Arabidopsis input.
- **`string_interactions` + `batch_string_interactions` wired to `organism=`** — the two tools were silently dropping the parameter; added it to both inputSchemas and dispatch paths. `test_tool_schemas_use_organism_param` strengthened to assert presence (the original test was the root cause of the slip).
- **Live non-Arabidopsis synthesis test** — end-to-end probe of `analyze_locus_synth` against rice `Os01g0100100`, gated by `PLANT_GENOMICS_MCP_LIVE=1`.

**Wave B — security hardening for the hosted HTTP endpoint (7 commits, B1-B7):**

- **Bearer-token auth middleware on `/mcp`** — set `PLANT_GENOMICS_MCP_HTTP_TOKEN` to require `Authorization: Bearer <token>` on `/mcp`; when the env var is unset, `/mcp` remains open (operators self-hosting on the public internet MUST set it). `/healthz` is always exempt for liveness probes.
- **`Retry-After` capped at 60s** across all 9 backend modules with retry loops — eliminates the "upstream tells us to sleep for an hour" amplification vector.
- **HTTP body-size cap (1 MB default, env-tunable) + BLAST `sequence` `maxLength` (1 MB)** — closes the 500 MB BLAST sequence acceptance hole.
- **BLAST concurrency semaphore** (`PLANT_GENOMICS_MCP_BLAST_CONCURRENCY=2` default) and **real operator NCBI email** required via `PLANT_GENOMICS_MCP_NCBI_EMAIL` — NCBI ToS etiquette for `consensus_homologs` and `find_homologs_synth` auto-submit paths.
- **CORS deny-all** on the Starlette app — no browser-origin proxy abuse pre-auth.
- **Shared `_LOCUS_RE` validator** extracted to `validators.py` and applied to Ensembl / KEGG / Gramene paths that previously interpolated `locus` without regex validation.
- **HTTP integration tests** — auth × body-size matrix covering 200 / 401 / 413 paths.

**Wave C — API polish for 1.0 contract stability (10 items, C1-C10):**

- **`StepRow.elapsed_s` → `float | None`** — phase-2 synthesis steps (consensus, ranking) now return `None` instead of zero, removing the false-attribution of phase-1 backend latency to phase-2 reducers.
- **`/healthz` no longer leaks `__version__`** — returns `{"status":"ok"}` only.
- **`pgmcp://backends/status` includes BLAST** — with its concurrency cap surfaced as `concurrency_cap`.
- **`biological_context` prompt accepts `organism=`** — mirrors `analyze_locus`. Non-Arabidopsis organisms skip KEGG + ATTED (Arabidopsis-only data) with an explicit synthesis note.
- **Hosted endpoint README copy** — reframed as "personal demo, best-effort, no SLA — self-host for production."
- **Late `import re` hoisted to top of `synthesis.py`** — removes a `# noqa: E402` and the `_re` alias.
- **`batch_ensembl_plants_lookup_locus` POST-no-retry gap documented** — tool description + docstring note that the batch endpoint skips the single-locus path's 429/5xx retry, with shared retry layer scheduled for v1.1.
- **Coverage-matrix column header aligned** — `taxid` → `ncbi_taxid` to match the `OrganismRecord` field name and README description.
- **Reproducible Docker builds via `uv.lock`** — both `Dockerfile` and `Dockerfile.http` now use `ghcr.io/astral-sh/uv:0.11.16-python3.12-trixie-slim` with `uv sync --frozen --no-editable`; lockfile is committed and pinned through the project metadata.

**Known deferrals (scheduled for v1.1):**

- Shared `_http.py` retry refactor — gives the batch POST paths the same retry behavior as single-locus GETs.
- PyPI publish and registry-listing refresh (modelcontextprotocol.io, PulseMCP, Glama).
- Optional codecov.io coverage badge in the README header.

## v0.10.0 — 2026-05-23

BAR backend release — adds the Bio-Analytic Resource for Plant Biology (U Toronto, Global Core Biodata Resource 2023) as the tenth live backend. Surface grows 27 → 32 tools (3 new single-locus + 2 new batch). BAR is free, keyless, no rate limit; it mirrors TAIR's curator-annotated locus data plus eFP-Browser tissue expression and the AIV (Arabidopsis Interactions Viewer) protein-protein interaction graph, all without the Phoenix Bioinformatics paid subscription. `tair_locus_info` is **silently upgraded** to a direct alias of `bar_gene_summary` — the MCP tool name stays for client compatibility, but the body now returns real curator data instead of a `subscription_required` redirect record.

- **`src/plant_genomics_mcp/bar.py`** (new) — three live module functions wrapping the BAR REST surface:
  - `gene_summary(client, locus)` — `/api/thalemine/gene_information/{locus}` + `/api/gaia/aliases/{locus}` merged into `BarGeneSummary` (locus, symbol, ncbi_gene_id, aliases, brief_description, full_description, species).
  - `efp_expression(client, locus)` — `/api/efp/expression/{locus}` (mean ± SD per tissue across the eFP atlas).
  - `aiv_interactions(client, locus, organism)` — `/api/aiv/{ath|osa}/interactions/{locus}` with organism-dispatch (Arabidopsis + rice) over a curated PPI graph with confidence + supporting papers.
- **Three new MCP tools** with full `outputSchema` wiring: `bar_gene_summary`, `bar_efp_expression`, `bar_aiv_interactions` — all live, all keyless. EDAM tags (`operation_2422`, `topic_0780`, `topic_0114`) on `_meta` for registry indexers.
- **Two new batch tools**: `batch_bar_gene_summary`, `batch_bar_aiv_interactions` — fan-out via `asyncio.gather` over a `loci: string[]` (1–50), envelope `{tool, count, results, errors}` matches the rest of the batch family. `bar_efp_expression` has no batch variant (per-locus is the natural unit and the eFP atlas response is already large).
- **Silent upgrade: `tair_locus_info` is now an alias of `bar_gene_summary`.** The tool name is preserved so existing MCP clients keep working; the body delegates entirely to `bar.gene_summary`, and the `outputSchema` swaps from the old `SubscriptionGatedRedirect` shape to `BarGeneSummary`. Callers that pattern-matched on `status: "subscription_required"` need to switch to the new shape — see Section 7 of the README for the contract. The `[NotFoundError]` typed-prefix on invalid loci is preserved.
- **`pgmcp://backends/status`** — BAR added to the live-backend rollup with `kind: "live"`, `subscription_gated: false`. TAIR is **removed** from this resource: it's no longer a standalone backend, just a tool alias of BAR. PlantCyc remains the sole `subscription_required` stub.
- **`pgmcp://cache/stats`** — gains a `bar` rollup alongside the other 9 backends (10 live caches total).
- **TAIR module rewritten** (`src/plant_genomics_mcp/tair.py`) — was a 70-line subscription-required redirect stub returning a hardcoded `SubscriptionGatedRedirect`; now a 6-line async delegate to `bar.gene_summary`. The `TairLocusInfo` Pydantic model is removed from `models.py` (no consumers).
- **Stdio smoke test** updated for 32-tool surface; offline-stub call test pivoted from `tair_locus_info` to `plantcyc_locus_info` (which remains the deterministic-offline contract anchor). `bar_aiv_interactions` + `batch_bar_aiv_interactions` added to the canonical multi-organism set in `test_tool_schemas_use_organism_param`.

## v0.9.0 — 2026-05-23

Multi-organism resolver release. Broadens the project from Arabidopsis-default-with-ad-hoc-overrides to a curated 12-plant coverage matrix accessed through a single unified `organism=` parameter on every backend tool. Same 27 tools, same 9 live backends — what changes is that you can now pass `oryza_sativa`, `Oryza sativa`, `rice`, or `39947` and have every backend resolve to the same canonical record without the caller knowing the per-backend slug / taxid / proteome-id translation.

- **`src/plant_genomics_mcp/organisms.py`** (new) — curated registry of 12 plant `OrganismRecord` entries (frozen dataclass with `canonical`, `scientific`, `common`, `ncbi_taxid`, `ensembl_slug`, `phytozome_int`, `string_taxid`, `europe_pmc_slug`, `aliases`) keyed by canonical slug. Lookup goes through `resolve(query: str | int)` which normalizes via `_ALIAS_INDEX` + `_TAXID_INDEX` and raises `OrganismNotFound`. Per-backend accessor helpers (`ensembl_slug_for`, `phytozome_int_for`, `ncbi_taxid_for`, `string_taxid_for`, `europe_pmc_slug_for`) raise `OrganismNotSupported` when an organism is in the registry but lacks coverage on the target backend.
- **`OrganismNotFound` + `OrganismNotSupported`** added to `errors.py` as `PlantGenomicsError` subclasses — `[OrganismNotFound]` / `[OrganismNotSupported]` wire prefixes integrate cleanly with the v0.8 `SynthesisEnvelope` step-row error model.
- **Unified `organism=` parameter** across every backend that previously took `species=` or `organism_id=` — `ensembl_plants`, `uniprot`, `europe_pmc`, `phytozome`, `string_db`, `batch.*`, `synthesis.*`, `prompts.analyze_locus`, `prompts.biological_context`. Default value is `organisms.DEFAULT_ORGANISM` (`"arabidopsis_thaliana"`), so calls that never set the param continue to work. Wire-format URL params (Ensembl `species=`, STRING `species=<taxid>`) are preserved — the rename is on OUR surface, not the upstream contract.
- **Output Pydantic models renamed** to match the input contract: `EnsemblPlantsLocus.species` / `GeneXrefs.species` / `LocusLiterature.species` are now `organism` (string slug); `StringInteractions.organism_taxid` (int) is now `organism` (string slug). Clients that pattern-match on output field names need a one-time rename — see `## Migrating from v0.8 to v0.9` in the README.
- **`scripts/verify_organisms.py`** (new) — live-probe harness that hits every backend with every supported organism and prints a pass/fail matrix. Run pre-release to catch wire-format drift; results feed Phytozome `phytozome_int` cell verification.
- **`pgmcp://organisms/coverage`** new MCP resource — markdown table of all 12 organisms × 5 backend ID slots (ensembl, phytozome, string, europe_pmc, ncbi). Missing slots render as em-dash; the europe_pmc "None means no slug-strip needed" contract renders as `"None (no strip)"`. Replaces the per-organism `resolve_organism` probe loop a client would otherwise need.
- **`pgmcp://organisms/phytozome`** resource description corrected — the v0.8 blurb said "only `arabidopsis_thaliana=167` is controller-verified"; the v0.9 resource now sources its slug → integer-ID map from `organisms.ORGANISMS` (filtered to records with a non-None `phytozome_int`).
- **Live tests per backend against rice** (`tests/test_*_live_rice_*`) — gated by `PLANT_GENOMICS_MCP_LIVE=1`, real-execution check that the resolver → backend wire-format chain works for at least one non-Arabidopsis plant on each backend.
- **Breaking removals**: `phytozome.KNOWN_ORGANISMS` module-level dict (use `organisms.ORGANISMS`); `synthesis.DEFAULT_SPECIES` + `prompts.DEFAULT_SPECIES` (use `organisms.DEFAULT_ORGANISM`); `uniprot.ARABIDOPSIS_TAXID` constant.
- **Migration**: `sed -i 's/species=/organism=/g; s/organism_id=/organism=/g' your_code.py` covers the majority of downstream callers. README has the full upgrade guide with name/abbrev/taxid resolution examples.

## v0.8.1 — 2026-05-22

Hosted endpoint release — no new tools or backends. Adds a public Streamable-HTTP deployment so MCP clients and registry indexers can connect without cloning the repo. Image published to GHCR as a parallel artifact alongside the existing stdio image.

- **`GET /healthz` route** added to `server_http.build_app()` ahead of the `/mcp` mount. Returns `200 {"status":"ok","version":<__version__>}`. No new dependency, no MCP-protocol entanglement — drop-in target for Uptime Kuma, Diun, or curl-in-cron.
- **`Dockerfile.http` + `ghcr.io/musharna/plant-genomics-mcp-http`** new image (two-stage builder + slim runtime, non-root mcp uid 10001, EXPOSE 8765, ENTRYPOINT `plant-genomics-mcp-http`). The existing `plant-genomics-mcp` stdio image is unchanged.
- **`.github/workflows/docker.yml` publishes both images** from the same trigger via parallel `metadata-action` + `build-push-action` steps sharing the buildx GHA cache. Same tag policy on both — push to `main` → `:edge`; semver tag → `:vX.Y.Z` + `:vX.Y` + `:latest`.
- **Hosted instance** (Tailscale Funnel → the demo host → Docker on `127.0.0.1:8765`). Open access — no token, no IP allowlist; upstream backends self-rate-limit. Best-effort uptime, demo-grade. README has the full `claude mcp add` recipe.

## v0.8.0 — 2026-05-22

P3.5 closeout — synthesis layer. Adds 4 MCP tools that compose the v0.7 live backends in parallel and reconcile cross-source results, with per-step `SynthesisEnvelope` accounting. No new backend integrations this release; v0.9 adds multi-organism resolution and v0.10 brings sequence + structure backends. Server surface grows 23 → 27 tools.

- **`analyze_locus_synth`** (Task 2): one-call equivalent of the `analyze_locus` prompt — fans out Ensembl + xrefs + UniProt + Europe PMC + QuickGO in parallel, reconciles into `{canonical_gene_name, best_uniprot_accession, conflict_flags}`. ~2 s wall against AT1G01010 in the live capture (`examples/v0.8_synthesis_walkthrough.md`).
- **`find_homologs_synth`** (Task 3): one-call equivalent of the `find_homologs` prompt — runs `blast_sequence`, then fans out per-hit `resolve_locus_to_uniprot` for every UniProt-shaped accession and attaches the full record under `ranked_hits[*].uniprot_record`. Eliminates the N+1 client-side round trip.
- **`biological_context_synth`** (Task 4): one-call equivalent of the `biological_context` prompt — UniProt resolution then parallel Gramene + KEGG + STRING + ATTED with a cross-source `consensus_partners` ranker. Partial-failure tolerant — KEGG `NotFoundError` doesn't bring down the other three sources.
- **`consensus_homologs`** (Task 5): pure cross-source synthesis. Fetches the locus's UniProt sequence, runs BLAST + Gramene in parallel, joins by accession, scores as `n_sources × mean_identity`. Surfaces multi-source orthologs that either source alone would miss.
- **`SynthesisEnvelope` + `StepRow` Pydantic models** with `outputSchema` exposure. Per-step `status` (`ok` / `error` / `skipped`) + `elapsed_s` + structured result. Strict typing (`extra="forbid"`).
- **`uniprot.fetch_sequence(client, accession)` helper** for FASTA retrieval (used by `consensus_homologs`).
- **`examples/v0.8_synthesis_walkthrough.md`** real-execution capture against AT1G01010 + reproducible runner at **`examples/_run_synthesis_chain.py`**.
- **EDAM ontology tags** on the 4 synthesis tools: operations `0224` (Query and retrieval) + `2424` (Comparison) + `2422` (Data retrieval); topics `0780` (Plant biology) + `0085` (Functional genomics).
- **TAIR / PlantCyc reframed as informational-only redirects** (P2.20 walked back): removed the dead `_call_live_if_configured` hook, the `PLANT_GENOMICS_MCP_{TAIR,PLANTCYC}_TOKEN` env-var slots, the `auth_configured` + `note_for_subscribers` response fields, and the unused `SubscriptionGatedError` class. The two tools now have a single redirect path; `status` is always `"subscription_required"`. Live wiring against Phoenix Bioinformatics / SRI BioCyc remains out of scope for this MCP — the published per-locus REST surfaces are paid-only and don't document an auth scheme, so shipping a token slot without an upstream contract was YAGNI. `SubscriptionGatedRedirect` schema tightened to 7 fields under `extra="forbid"`; 6 test cases dropped from `tests/test_tair.py` + `tests/test_plantcyc.py`.

## v0.7.1 — 2026-05-22

Patch release rolling up four follow-up items from the v0.7.0 code-quality review. No functional surface changes — same 23 tools, 3 prompts, 9 live backends.

- **README lede fix**: the v0.7.0 quote block accidentally broke into two paragraphs, orphaning the word `TAIR` on its own line and turning `- PlantCyc are informational stubs…` into a bullet list item. Restored to a single sentence: `TAIR + PlantCyc are informational stubs that redirect to the free alternatives (both services are paid-subscription-gated, probed 2026-05-21).`
- **`biological_context` prompt — `DEFAULT_TOP_N` typed as `int`**: was `"10"` (string), now `10`. The renderer's `int()` cast still works in both cases, but the constant now matches the post-parse type. The argument parser is also now stricter: `args.get("top_n")` of empty string `""` falls through to the default the same way `None` does, instead of crashing in `int("")`.
- **`examples/_run_chain.py` step 4 hardened**: if step 3 (UniProt resolution) returns no accession, we now skip STRING with an explicit `SkippedError` row in the transcript rather than re-passing the locus to `string_db.lookup_partners` (which would only re-trigger the same UniProt resolution path internally and re-incur the identical failure). The transcript stays informative; we don't double-count an upstream error.
- **`tests/test_prompts.py` cleanup**: removed a redundant local `NotFoundError` import (already imported at the top of the module) and switched three string-literal `"biological_context"` call sites to the `prompts.BIOLOGICAL_CONTEXT` constant. Added two new tests covering the int `DEFAULT_TOP_N` default-substitution path and the typed-error path for non-integer `top_n`.

## v0.7.0 — 2026-05-21

P3 closeout — bio-breadth release. Adds four new biological-context backends (Gramene homology, KEGG pathways, STRING interactions, ATTED-II coexpression) with batch variants, a `biological_context` MCP prompt that chains them, and a third real-execution proof transcript. Server surface grows 15 → 23 tools, 2 → 3 prompts. Arabidopsis-only this release; fallback backends (OMA, Reactome, IntAct, EBI Expression Atlas) and multi-organism resolver layer defer to v0.8.

- **`gramene_homologs` + `batch_gramene_homologs`** (P3.1-P3.5): async httpx client for `data.gramene.org/v69/genes?fl=homology`. Returns ortholog / paralog / all entries with target locus + homology category (ortholog_one2one / ortholog_one2many / ortholog_many2many / within_species_paralog / between_species_paralog) + Gramene gene_tree_id; the `fl=homology` projection does not carry per-row taxon, identity, protein ID, dn/ds, or goc_score. 24h cache TTL (Gramene v69 is a frozen release). Live-gated regression test (`PLANT_GENOMICS_MCP_LIVE=1`) hits the real endpoint.
- **`kegg_pathways` + `batch_kegg_pathways`** (P3.6-P3.8): two-call sequence against `rest.kegg.jp` — `/link/pathway/ath:{locus}` then `/get/path:athNNNNN` per pathway. Parses KEGG's flat-file format. Per-pathway step-2 failures land in inline `errors[]` rather than aborting the call. 24h cache TTL.
- **`string_interactions` + `batch_string_interactions`** (P3.9-P3.11): STRING-DB `/api/json/interaction_partners` with input-shape dispatch (accepts UniProt accession or Arabidopsis locus; locus input resolves via `resolve_locus_to_uniprot` first). Returns first-neighbor partners with combined STRING score plus per-channel `escore`/`dscore`/`tscore`/`pscore`. `caller_identity=plant-genomics-mcp` etiquette parameter. 1h cache TTL.
- **`atted_coexpression` + `batch_atted_coexpression`** (P3.12-P3.14): ATTED-II `/api5/?gene={locus}&topN={n}&db=Ath-u.c4-0` against the tissue-aggregated Arabidopsis release (API v5). Returns co-expression neighbors with locus + Entrez gene ID + z-score (higher = stronger coex). Friendly User-Agent header. 24h cache TTL.
- **`biological_context` MCP prompt** (P3.15): third parameterized prompt. Args: `locus` (required), `top_n` (optional, default 10). Renders a 5-tool chain: gramene_homologs → kegg_pathways → resolve_locus_to_uniprot → string_interactions → atted_coexpression. Synthesis instructions cross-reference the three result sets to surface high-confidence functional partners (interactors that are also coexpressed).
- **Real-execution proof transcript** (P3.16): `examples/biological_context_AT1G01010.{json,md}` captures the full chain against live upstreams, in the same shape as the v0.6 `analyze_locus` and `find_homologs` transcripts. Doubles as a real-execution smoke that mocked unit tests can't replace.
- **Resources updated**: `pgmcp://cache/stats` now enumerates 9 backends (was 5); `pgmcp://backends/status` lists the 4 new backends with `kind=live`, `subscription_gated=false`. No new exception classes — existing `NotFoundError` / `RateLimitError` / `UpstreamUnavailableError` cover all 4 new backends.

## v0.6.0 — 2026-05-21

P2 closeout — adds `blast_sequence`, MCP resources + prompts primitives, subscription-token config slots, live-verified Phytozome organism IDs, and verbatim real-execution transcripts of both `prompts/get` chains (which surfaced + fixed two latent bugs in the BLAST parser and UniProt accession-input dispatch).

- **Real-execution proof transcripts** (P2.b): `examples/` directory ships verbatim captures of both `prompts/get` chains driven against the live upstream APIs — `analyze_locus_AT1G01010.{json,md}` (5-tool walkthrough of Arabidopsis NAC001, resolves to Swiss-Prot Q0WV96 / NAC1_ARATH) and `find_homologs_AT1G01010_NAC_domain.{json,md}` (BLAST NAC DNA-binding domain + per-hit UniProt enrichment, 10 plant NAC-family hits resolved to NC100_ARATH / NAC92_ARATH / NAC79_ARATH). Real-execution surfaced and fixed **two latent bugs** the synthetic-fixture unit tests had missed: (a) `_parse_hit_table` in `blast.py` assumed accession at end-of-row; live NCBI output places accession at the **start** with `(Bits)/Value/Ident` as the trailing three columns — fixture in `tests/test_blast.py` had been hand-built to match the parser's wrong assumption, so unit tests passed while live parsing emitted `accession="66%"`. (b) `resolve_locus_to_uniprot` only accepted gene-name input; the `find_homologs` prompt's documented step-2 ("call `resolve_locus_to_uniprot` with `locus=<accession>`") then NotFoundError'd on every BLAST hit. Fixed by routing UniProt-accession-shaped input (with optional `.N` version-suffix strip) to a new `_fetch_by_accession` direct `/uniprotkb/{accession}.json` path. Adds `identity` field to `BlastHit` model (e.g. `"66%"`, kept as string per NCBI's literal-`%` ship), 2 new uniprot tests + parametrized accession-regex coverage, 1 corrected blast fixture. The example transcripts double as a real-execution smoke that mocked unit tests cannot replace.
- **Subscription-token config slots for TAIR / PlantCyc** (P2.20): New env vars `PLANT_GENOMICS_MCP_TAIR_TOKEN` and `PLANT_GENOMICS_MCP_PLANTCYC_TOKEN`. When set, the corresponding `tair_locus_info` / `plantcyc_locus_info` tool's response flips `status` to `"configured_live_not_implemented"`, sets `auth_configured: true`, and surfaces a `note_for_subscribers` pointer to the `_call_live_if_configured` hook. The live HTTP wiring against Phoenix Bioinformatics / SRI BioCyc is intentionally deferred — the auth schemes are undocumented in the public surface (probes return 403/404 without revealing a documented Bearer/Cookie scheme), and shipping an unverifiable client would mislead the first subscriber. Output-schema `SubscriptionGatedRedirect` updated to allow the new fields under `extra="forbid"`. Adds `tests/test_tair.py` + `tests/test_plantcyc.py` coverage for both branches (empty-string token treated as unset).
- **`KNOWN_ORGANISMS` live verification** (P2.19): All 10 entries in `phytozome.KNOWN_ORGANISMS` controller-verified against BioMart on 2026-05-21 by resolving a canonical first-gene per genome. Two IDs corrected (registry hints were stale): `sorghum_bicolor` 313 → **454** (Sbicolor_v3.1.1), `phaseolus_vulgaris` 218 → **442** (Pvulgaris_v2.1). The old IDs are absent from BioMart's filter registry (`?type=filters&dataset=phytozome`). Eight other entries verified correct as-is. Added `tests/test_phytozome.py::test_live_known_organisms_all_resolve` (gated by `PLANT_GENOMICS_MCP_LIVE=1`) as a regression for future BioMart proteome-ID renumbering.
- **MCP prompts primitive** (P2.18): `prompts/list` + `prompts/get` exposing two parameterized workflows. `analyze_locus` (args: `locus`, optional `species`) chains the canonical gene-profile walkthrough — Ensembl annotation → xrefs → UniProt → Europe PMC literature → QuickGO. `find_homologs` (args: `sequence`, optional `program`) chains `blast_sequence` → per-hit UniProt resolution. Each prompt renders to a single user-role message; clients can populate slash-command menus from `prompts/list`. Typed `[NotFoundError]` on unknown prompt / missing required arg / unsupported BLAST program.
- **MCP resources primitive** (P2.17): `resources/list` + `resources/read` exposing three read-only JSON resources — `pgmcp://cache/stats` (per-backend `TTLCache` hits/misses/size), `pgmcp://organisms/phytozome` (slug → Phytozome `organism_id` map), and `pgmcp://backends/status` (per-backend `kind`/`subscription_gated`/`probed_at` rollup). Lets operators verify caching is doing work and clients enumerate supported organisms / backends without parsing docstrings. SDK auto-advertises the `resources` capability once the handlers are registered.
- **`blast_sequence` tool** (P2.16): NCBI BLAST URLAPI client — async Put/Get polling against `https://blast.ncbi.nlm.nih.gov/Blast.cgi`. Supports blastn / blastp / blastx / tblastn / tblastx; honors NCBI etiquette (per-RID 60s poll floor, `tool=` + `email=` identity params, `PLANT_GENOMICS_MCP_NCBI_EMAIL` env override). Emits `notifications/progress` on each poll. Returns parsed top hits + raw text report excerpt (capped at 50 KB). Long searches that exceed `max_wait` raise `[NotFoundError]` with the RID preserved so the client can re-poll.

## v0.5.0 — 2026-05-21

Publishability milestone — closes P0 readiness work.

- **Differentiated exception subclasses** (`plant_genomics_mcp.errors`): `PlantGenomicsError` base + `RateLimitError` / `NotFoundError` / `UpstreamUnavailableError` / `SubscriptionGatedError` subclasses. The base `__str__` prepends `[ClassName]` so the SDK error-result serializer preserves type info on the wire — clients can route on failure kind without parsing the message.
- **Pydantic output models** (`plant_genomics_mcp.models`): `EnsemblPlantsLocus`, `PhytozomeLocus`, `TairLocusInfo`, `PlantCycLocusInfo`. Each `Tool` entry now publishes `outputSchema = Model.model_json_schema()`. The SDK now returns both `structuredContent` (dict) and `content[]` (JSON-stringified text) and validates against the schema. `EnsemblPlantsLocus` keeps only `id` + `species` required (extra="allow") to absorb sparse/future Ensembl payloads without raising.
- **EDAM ontology tags** on every tool's `_meta`: `operation_2422` (Data retrieval); topic `topic_0780` (Plant biology) + `topic_0114` (Gene structure). Smithery / Glama / bio.tools can categorize.
- **Stdio end-to-end smoke test** (`tests/test_server_stdio.py`, opt-in via `PLANT_GENOMICS_MCP_STDIO_SMOKE=1`): spawns the server as a subprocess, drives `initialize` + `list_tools` + `call_tool` over real stdio. Anti-rot guard verifies the `[NotFoundError]` wire prefix actually surfaces. CI runs the smoke on every push/PR.
- **Dockerfile + GHCR publish workflow**: two-stage `python:3.12-slim` image (~140 MB, runs as uid 10001), multi-arch `linux/amd64,linux/arm64` via QEMU+Buildx. Tags `:edge` on `main`, `:vX.Y.Z` + `:vX.Y` + `:latest` on `v*.*.*` tag push.
- **README rewrite** to the registry-discoverable scaffold popular MCP servers use: tool-count headline, category table, transport matrix, install paths (pipx + GHCR + source), per-tool usage examples, error-prefix table, chain recipes, CI/Docker/Python/License shield badges.

## v0.4.0 — 2026-05-21

- Add `plantcyc_locus_info` tool — informational stub. BioCyc PLANT orgid returns 404 for per-locus REST (live probe 2026-05-21); SRI/Phoenix subscription required. Returns a structured redirect to `ensembl_plants_lookup_locus` and `phytozome_lookup_locus`. MetaCyc parent (`META` orgid) is publicly accessible but lacks Arabidopsis gene mappings.

## v0.3.0 — 2026-05-21

- Add `tair_locus_info` tool — informational stub. TAIR's free per-locus REST API was retired (live probe 2026-05-21: public `arabidopsis.org` is a Vue SPA shell; `/api/*` endpoints return 403, gated by Phoenix Bioinformatics subscription). Returns a structured redirect to the live Ensembl Plants and Phytozome backends, which cover the same Arabidopsis annotation.

## v0.2.0 — 2026-05-21

- Add `phytozome_lookup_locus` tool — async Phytozome BioMart XML POST client (`phytozome-next.jgi.doe.gov`). Default `organism_id=167` (Arabidopsis thaliana TAIR10, live-verified). `KNOWN_ORGANISMS` dict ships 9 additional unverified hints (Glycine max, Sorghum bicolor, Brachypodium distachyon, Manihot esculenta, Eucalyptus grandis, Populus trichocarpa, Phaseolus vulgaris, Chlamydomonas reinhardtii, Daucus carota). Detects BioMart's `Query ERROR:` and empty-results idioms.

## v0.1.0 — 2026-05-21

- Initial release. `ensembl_plants_lookup_locus` tool — async httpx client for `rest.ensembl.org/lookup/id/{locus}?species={species}` with 429/5xx retry and exponential backoff. Default species `arabidopsis_thaliana`.
