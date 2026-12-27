# Research workflow

Default library `~/.local/share/openalex-literature/papers`. Set `LITERATURE_HOME` or pass the same absolute `--root` throughout. Keep profiles and secret-free evidence JSON beside the project. Use a new project for a new scientific question. Consult running and prior studies first. Do not expose environment variables or private configuration.

## Start independent directions together

Write a task-specific profile. The dates and vocabulary below are examples. Use the evidence question to choose scope. Each pair holds OpenAlex keyword syntax and Semantic Scholar plain text. Empty strings disable a route. Optional arrays align by row. Group synonymous formulations under one direction. Keep distinct mechanisms separate. Choose filters deliberately and specify a compatible `semantic_filter` when combining OpenAlex filters with semantic search.

```json
{
  "project":"sensor-evidence","start":2010,"end":2026,
  "directions":["alignment","failure"],
  "queries":[["\"irregular sampling\" AND sensors","asynchronous sensor alignment"],["\"sensor fusion\" AND (failure OR degradation)","multimodal fusion under missing modalities"]],
  "semantic":["How can observations with different sampling rates be synchronized?","When does combining sensors harm prediction compared with a single sensor?"],
  "s2_bulk":["","\"sensor fusion\" + (failure | degradation)"],
  "crossref":false
}
```

```sh
"$OA" research review --config /absolute/profile.json --run study --scenario explore --mode quick --brief
"$OA" research read --run study --unread
"$OA" research decide --run study
```

Start the first command as a running tool session. Once a successful page prints, issue read commands in parallel while it continues. For a foreground batch add `--preview`. Display batches control context only. The working queue can change with new pages, so track PIDs. Raw responses, identifiers, native scores and versions stay in the library. `--brief` defers reports. The previous results directory can be stale until export.

- [OpenAlex](https://help.openalex.org/api/searching/) supplies relevance and optional reranking. Check the returned reranked flag. [Semantic search](https://help.openalex.org/api/semantic-search/) takes natural language and returns a bounded window. Use [Semantic Scholar](https://api.semanticscholar.org/api-docs/graph) relevance search, Boolean bulk for coverage, graph links and [recommendations](https://api.semanticscholar.org/api-docs/recommendations). For OpenAlex-only set s2_limit to 0, crossref false and leave UNPAYWALL_EMAIL unset.
- Default auto keeps single-list order. Within a direction multiple ranked lists use reciprocal rank fusion, summing 1/(60 + rank). Bulk has no vote. Independent directions alternate. Use fusion native for best source rank or rrf to force fusion. Order guides discovery. Verify author, version and source identity before pooling studies.
- [OpenAlex limits](https://help.openalex.org/api/authentication/) and [Semantic Scholar limits](https://www.semanticscholar.org/product/api) apply across endpoints. Check calls.jsonl for HTTP status, retry_after_s from the recorded time and actual costs. Per-page network and wait times overlap. timings.jsonl records wall time, retrieval including concurrent ingestion, ingestion time and local work outside retrieval.
- A limited, quota-exhausted, partial, failed, blocked or untried stream is a coverage gap. Read other evidence first. After cooldown use `continue --retry`; it skips successful streams. Do not poll or evade quotas. If coverage is essential, report incomplete. A successful empty page describes that query only.

## Adapt and preserve evidence

Use `"$OA" research ACTION --run study` with these options. Keep `--mode quick --brief` on continuations to defer PDF and export work.

- `read --stream Q01-oa`, `read --tail --unread`, `read --missing`, `read --direction failure`, `read --level abstract --pids 12 19`. Inspect original lists, alternative disciplines, disagreements and low ranks. Tail samples are reproducible per run and drawn across source lists. Use --offset or --batch for display.
- `continue --more Q01-oa Q02-s2` advances named pages. `continue --config /absolute/add.json` appends new query rows under the existing filters, years and source settings. For a changed scope create a new run. `continue --pids 19` traces selected seeds, including counterexamples. Inspect graph pages with e.g. `--more 19-citing-oa`. Crossref checks seed DOIs if enabled.
- `download --pids 19 --brief` then `read --level fulltext --pids 19 --page 4`. Use --sha to disambiguate versions, --char-offset for continuation. Seek publisher records or legitimate alternatives for missing text.
- `decide --input /absolute/decision.json` records the judgment. Alternatively pass --input directly with the matching continue command. Use PIDs actually reviewed from read output. A minimal example follows.

```json
{"reviewed":[19],"coverage":{"failure":[19]},"new_information":{"19":"The baseline excluded missing sensors."},"decision":"reformulate","reason":"Check deployment-time sensor dropout independently.","risk":"Most experiments may only study training-time masking."}
```

Consider new information including contradictions, repeated candidates, remaining directions, methodological gaps and tail findings. Choose read, continue, reformulate, expand, pause_incomplete or stop_with_risk. For a stop document counterevidence and synthesis. Exploration can end when the answer is adequately bounded and remaining work is unlikely to change it. Systematic work requires documented resolution of the search and screening protocol (checks.resolved), all intended directions, eligibility and sources. For novelty check prior_art, citations and alternative_terms in checks, compare nearest claims and dates and state limits of any negative result. Theory, baseline and citation tasks require evidence suited to their specific claim. Never infer absence from unavailable sources.

Finish with `export --xlsx` for a spreadsheet or `export` for JSON, screening notes, BibTeX and RIS. Normal calls without --brief still export. Update using `research update --config /absolute/profile.json --days 90 --mode quick --brief` with a suitable window. Use read --new-only and periodically broaden for late indexing. Research uses seven-day exact-response caching, quick lookup five minutes. --refresh bypasses response reuse and still honors cooldowns.
