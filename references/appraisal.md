# Evidence and appraisal

For each material claim compare matched controls, measurement definitions, datasets, uncertainty and plausible alternatives. Look for null results and contradictory findings using independent terms and citation paths. Different versions or reanalyses of one dataset need not be independent. Inspect relevant passages when an abstract cannot resolve the claim. State what remains unknown.

Use `research notes --run RUN --input /absolute/notes.json --brief` with an array. Example structure only, replace every claim and reference with verified evidence.

```json
[{"pid":19,"basis":"abstract","source":"https://example.org/record","finding":"The reported effect was limited to an internal split.","limitations":"External validation is unclear in the abstract.","decision":"review","judgment":{"R":"Matches the outcome but omits the deployment setting.","Q":"The control is described. Group separation remains unknown.","V":"Suggests a falsifiable cross-site baseline."}}]
```

- R concerns the specific question, comparator, population, outcomes and conditions.
- Q concerns the credibility of the evidence for that claim. Check assumptions, confounding, leakage, statistical precision, independent validation, reproducibility and version status.
- V concerns the new insight, challenge to a hypothesis, prior-art conflict, method or practical consequence. A well-supported negative result can be highly valuable.

Use include, review or exclude with reasons. An unavailable abstract is no exclusion reason. Distinguish title, abstract, publisher evidence and verified PDF passages. Use basis fulltext with physical pages and the exact sha for multiple versions. Record preliminary judgments in judgments.json via notes. Never use keyword counts, retrieval rank, citations, venue reputation, access or an aggregate score as academic evaluation.

For formal publication checks and complete reviews, export first. Fill only verified entries from publication-template.json and assessment-template.json. Use publication or assess with --input. Verify publication type, review status, corrections and retractions at original sources. Complete appraisal requires the matching PDF hash, pages, a full read and supporting evidence. Legacy numeric dimensions remain readable but optional and never drive ranking. The example vibration profile supplies optional domain checks. No project name selects a hidden rubric.
