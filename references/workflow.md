# Operational guide

On Linux use the shared venv with requests, Poppler pdftotext and openpyxl for Excel when the optional Node artifact runtime is absent. Set OA="$HOME/.agents/skills/openalex-literature/run". For examples in any reference, replace python -X utf8 R with "$OA" research and search.py with "$OA" search. Replace CONFIG with a user-project copy of the profile. Use "$OA" research --help. OPENALEX_API_KEY is required for searches, SEMANTIC_SCHOLAR_API_KEY is optional. No keys in profiles. Unpaywall is disabled until UNPAYWALL_EMAIL is deliberately configured. Metadata APIs are rate limited and downloads consume OpenAlex budget. Anonymous Semantic Scholar may throttle, leave failures in the log. Do not bypass access controls.

Use an absolute --root, LITERATURE_HOME or the paper library in SKILL.md. Use one persistent local path across projects. If blocked by workspace restrictions, ask for this library as a writable project or use an explicitly requested independent root. Back up the entire directory for recovery. The backup command snapshots only the SQLite index. Do not move a live database or overwrite existing profiles.

## Runs
- "$OA" research status
- "$OA" research lookup --text "frequency response" --limit 20
- "$OA" research review --config CONFIG --rounds 1 --mode topic --xlsx
- "$OA" research continue --run RUN --rounds 1 --limit 0
- "$OA" research download --run RUN --mode deep
- "$OA" research notes --run RUN --input NOTES --xlsx
- "$OA" research export --run RUN --xlsx
- "$OA" research export --run RUN --scenario citation --mode deep --xlsx
- "$OA" research publication --run RUN --input PUBLICATIONS
- "$OA" research assess --run RUN --input APPRAISALS --scenario systematic --xlsx
- "$OA" research update --config CONFIG --days 90 --rounds 0 --limit 0
- "$OA" research check
- "$OA" research backup

Use a new run for changed criteria. Each run snapshots its profile, logs and compressed responses. Continue expands from as yet unexpanded seeds. To retry incomplete calls use a fresh review with the same project, cached successes are reused for seven days unless --refresh. Update bypasses cache. An optional days window restricts OpenAlex publication dates. Use periodic broader rescans to catch late indexing and changed citations. Set end to the current year as needed. Nonzero rounds perform a bounded sample of edges, up to 100 per direction per seed. Zero rounds suppress expansion. With no explicit limit, quick mode skips downloads and topic/deep try all selected candidates. In update mode only newly selected works are downloaded. The old profile pdf_limit is ignored. Zero limit suppresses downloads. Limit sets new downloads, not the number of candidates. For full coverage check raw match counts and use year or venue shards. The script caps keyword counts per query and never promises exhaustive recall. Record all exceptions in the final report.

## Profiles and screening
Copy vibration.json as a schema. Use a distinct stable project slug for each question. Provide paired OpenAlex Boolean and Semantic Scholar free-text queries, plus year bounds, per-source limits, number of seeds, edges, top and pdf_limit. Use seed_dois for explicitly chosen indexed seeds (lower case, no URL prefix). Use an empty list when not needed. Define ordered groups of normalized English stems or phrases, matching lowercase prefixes at word starts, and weights summing to 100. Use group names in transfer, conflict and required. Optional focus, negative, exclude and preferred are title bonuses, penalties, exclusions by strong penalty and preferred venue substrings. An optional filter applies only to initial OpenAlex queries. Check venue and year manually for other sources. Distinguish search yield from screened count.

Discovery keeps the original admission rules so an existing cohort remains comparable. A title hit contributes 1, an abstract hit alone .76 and a missing hit 0. Weighted relevance adds 17 for a focus title and deducts 26 for a negative title, 32 for a missing required group and 80 for exclusion terms, bounded to [0,100]. The discovery score uses .80 relevance + .12 method + .08 overlap + 3 for preferred venues. Legacy review scores affect discovery only, with .35 automatic and .65 legacy weights. An abstract is required for automatic admission. Check review.json and possible versions without merging different DOIs. IDs are library-specific.

For the R/Q/V reading order, quality assessment, grade safeguards, field-specific profiles and evidence imports read appraisal.md. The ranking in shortlist.json reflects the selected purpose. Each item retains discovery and all six purposes. Citation counts are descriptive. Check the current set and older runs before claiming a new subset.

NOTES is a UTF-8 JSON array, e.g. [{"pid":12,"basis":"fulltext","pages":"5, 9","decision":"include","review_score":85,"finding":"Verified method and target","comparison":"What the experiment does not resolve","experiment":{"data":"...","baselines":"...","metrics":"..."}}]. Use basis abstract and empty pages if no full text. Allowed decisions include, exclude and review. Use the physical file page count, check notes against the source and record caveats. Existing notes are retained. Limit manual includes to the profile top. Check passages.json only as a page finder. Verify against the text or original file.

## Persistence and export
Catalog tables store projects, publication metadata with author lists, aliases, source observations, related and citing edges, possible versions, scoring by run, notes with optional experiment fields, checks and files. Raw data live under raw, verified PDFs and matching text under pdf. results contains the ranked shortlist, current project catalog, new records, access queue, version flags, relations, passages, query profile, screening report, summary and bibliographies. Metadata-only Zotero interchange via Zotero.ris or Literature.bib. Re-exporting an older run re-evaluates the current project using that run's profile. Archive finished reviews separately before changing notes. Never infer that a missing open link proves a paywall. If pdftotext is unavailable use --limit 0.
