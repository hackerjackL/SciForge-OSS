---
name: universal-retrieval
description: "Literature search + multi-layer anti-hallucination citation verification (arXiv + CrossRef mandatory; Semantic Scholar Layer 3 when reachable, 2-layer degraded mode explicitly disclosed) + filter-chain integrity audit + a broad wave that mines GAP_REPORT.md then targeted waves per surviving idea. Phase 4 (MANDATORY, never skipped). Invoke for any literature/citation work."
license: MIT
compatibility: "Any Agent Skills host; requires network/search access for arXiv and CrossRef (Semantic Scholar optional)."
allowed-tools: "Read Write WebFetch WebSearch Bash"
metadata:
  version: "1.8.1"
  type: reference-skill
  role: academic-retriever
---

# Meta-Skill: Universal Academic Retrieval

## Quick Reference

- **Purpose**: multi-source academic retrieval + multi-layer anti-hallucination verification (`arXiv` + `CrossRef` required; Semantic Scholar Layer 3 when reachable) + literature-first gap chain (`GAP_REPORT.md` broad wave, `TARGETED_WAVE_LOG.md` targeted waves).
- **Inputs**: search query + `wave` mode (`broad` | `targeted`).
- **Outputs**: `literature/{references.bib,landscape_report.md,verified_papers.json,unverified_papers.json,VERIFICATION_LOG.md,GAP_REPORT.md,TARGETED_WAVE_LOG.md,FILTER_CHAIN_AUDIT.json}`.
- **Proxy Auto-Detection & Full Audit Schemas**: see [`references/proxy-and-filter-audit.md`](references/proxy-and-filter-audit.md) and [`citation-discipline.md`](../../shared-references/citation-discipline.md).

## Use When & Job

Use at Phase 4broad (before idea scoring), Phase 4targeted (per surviving idea), or whenever real references/DOIs must be verified. Retrieve, verify, and format verified BibTeX metadata — never fabricate a paper from memory or silently drop candidates. Runs in BOTH theory-only and experimental runs (**never skipped**).

## Wave Protocol & Unified Data Sources

1. **Broad Wave (`4broad`)**: multi-source survey producing `references.bib`, `landscape_report.md`, and `literature/GAP_REPORT.md` (every gap anchored by ≥ 1 verified cite key; `gap_type ∈ {contradiction, unsolved_node, method_blank, data_blank, generalization_blank}`). Ideas cannot be finally scored until `GAP_REPORT.md` exists.
2. **Targeted Waves (`4targeted`)**: per surviving idea seeded by its anchored gap + idea keywords; verified additions append cumulatively to `references.bib` / `verified_papers.json` and log to `literature/TARGETED_WAVE_LOG.md`.
3. **Unified Sources & Defaults**: search in fixed priority `arXiv → Semantic Scholar → CrossRef → PubMed → Web → OpenAlex` (`max_papers=30`, `min_year=2020`, `verification_level=full`, **recency hard gate ≥ 40%** within last 2 years unless classical domain justified). Disclose any unreachable source in `unavailable_sources`. Never branch priorities by discipline (`general` row only).
4. **Proxy Auto-Detection**: auto-mount `http_proxy`/`https_proxy` (`8099 → 7890 → 7892 → 1080 → 8080`) or fall back to direct / `nohup` background retries into `literature/.pending/`; network issues may yield `WARN`, never `SKIP`/`BLOCKED`. See [`references/proxy-and-filter-audit.md`](references/proxy-and-filter-audit.md).

## Anti-Hallucination Verification Protocol

- **Layer 1 — arXiv Batch Verification (required)**: batch-query `http://export.arxiv.org/api/query` (40 IDs) and verify title, authors, abstract, categories.
- **Layer 2 — CrossRef DOI Verification (required)**: query `https://api.crossref.org/works/{doi}` for publisher DOIs. For **arXiv DOIs (`10.48550/arXiv.*`)**, verify via arXiv API (Layer 1) + **DataCite** (`https://api.datacite.org/dois/{doi}` or `https://doi.org/{doi}`), never flagging a CrossRef 404 on `10.48550/*` as fabricated.
- **Layer 3 — Semantic Scholar Fuzzy Match (when reachable)**: query by title (`threshold ≥ 0.6`, ≥ 2 fields match); send `SEMANTIC_SCHOLAR_API_KEY`/`S2_API_KEY` as `x-api-key` when configured; retry 3× before recording `unavailable_rate_limited` or `unavailable_network`.

### Verification Depth and Degraded Mode (Mandatory Disclosure)

Record these fields in `literature/VERIFICATION_LOG.md` and `literature/FILTER_CHAIN_AUDIT.json` (`verification`):

| Field | Allowed values | Meaning |
|---|---|---|
| `verification_depth` | `3-layer` / `2-layer-degraded` / `not_attempted` | Retrieval depth actually achieved |
| `layers_verified` | subset of `["arxiv", "crossref", "semantic_scholar"]` | Executed layers |
| `layer3_status` | `verified` / `not_required` / `unavailable_rate_limited` / `unavailable_network` / `unavailable_no_credentials` / `unavailable_error` / `not_attempted` | Layer 3 outcome |
| `layer3_detail` | string | Raw error/429 detail when unavailable |

- `2-layer-degraded` still verifies via arXiv + CrossRef; entries needing Layer 3 stay in `unverified_papers.json` rather than being promoted unverified.
- Never claim `3-layer` / `verified` when Layer 3 did not run (contract violation → `FAIL`). Re-run Layer 3 to upgrade when S2 recovers.
- Verdicts: `PASS` (≥2 available layers), `WARN` (1/partial layer), `BLOCKED` (0 layers), `ERROR` (API failure → `not_attempted`).

## Workflow & Filter-Chain Integrity Audit

1. **Steps 1–5**: parse query/sub-topics → multi-source search & deduplicate by arXiv ID/DOI → run Layers 1–3 (+ special ISBN/report checks) → synthesize `landscape_report.md` + `GAP_REPORT.md` → write cumulative `references.bib`, `verified_papers.json`, `VERIFICATION_LOG.md`, or `TARGETED_WAVE_LOG.md`.
2. **Filter-Chain Integrity Audit (`literature/FILTER_CHAIN_AUDIT.json`)**: verify authenticity (zero `\cite{TODO}`/`forthcoming`, verified layers) and completeness (core claims covered, zero orphan refs/citations, `N-1` of `N` sub-directions covered, multi-year distribution). `FAIL` loops back within 3 rounds. See [`references/proxy-and-filter-audit.md`](references/proxy-and-filter-audit.md).

## Closed-Loop Self-Check

A skill is only done when its output passes the mechanical check — not when the prose looks finished. Before reporting completion, run:

```bash
python3 scripts/gate_all.py <workspace> --only gap_gate,citation_relevance,doi_gate
```

- `PASS`/`SKIP` (phase not reached or route N/A) → proceed. `FAIL`/`BLOCKED`/`ERROR` → fix the cause and re-run; consume the printed `reason`, do not edit the verdict by hand or weaken the gate.
- `UNPROTECTED` means the gate cannot assure this workspace (kernel-only artifact); say so in the report rather than claiming a pass.
- Run `python3 scripts/gate_all.py --list` for the full gate catalogue; `sciforge gate verdicts --workspace <ws>` is the kernel-side equivalent.

## See Also

- [`references/proxy-and-filter-audit.md`](references/proxy-and-filter-audit.md) — `GAP_REPORT` template, proxy auto-probe & `FILTER_CHAIN_AUDIT.json` schema
- [`../../shared-references/citation-discipline.md`](../../shared-references/citation-discipline.md), [`../../shared-references/discipline-context.md`](../../shared-references/discipline-context.md), [`../../shared-references/output-manifest.md`](../../shared-references/output-manifest.md)
