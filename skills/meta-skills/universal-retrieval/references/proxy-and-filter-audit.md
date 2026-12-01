# Universal Retrieval — Proxy Auto-Detection, Filter-Chain Audit & Gap Specs

> Progressive-disclosure reference for [`../SKILL.md`](../SKILL.md).

## 1. Broad Wave `literature/GAP_REPORT.md` Template

```markdown
## GAP_REPORT — {problem domain} (broad wave, {date})
| gap-id | gap_type | statement | evidence (cite keys) | priority |
|--------|----------|-----------|----------------------|----------|
| GAP-01 | contradiction | <one sentence: incompatible findings> | @a2024, @b2025 | high |
| GAP-02 | unsolved_node | <open problem named by frontier papers> | @c2025 | high |
| GAP-03 | method_blank | <missing capability in setting X> | @d2023, @e2024 | medium |
| GAP-04 | data_blank | <no public benchmark for Y> | @f2024 | medium |
| GAP-05 | generalization_blank | <shown only for Z; extension unknown> | @g2025 | low |
```
Every gap requires ≥ 1 verified cite key in `references.bib` (`gap_type ∈ {contradiction, unsolved_node, method_blank, data_blank, generalization_blank}`), matching `landscape_report.md` §Gap identification. Targeted waves append entries (`idea-id → gap-id → queries → papers added → collision pre-check`) to `literature/TARGETED_WAVE_LOG.md`.

## 2. Network Proxy Contract & Timeout Recovery

- **Hard rule**: external academic APIs (`arxiv`, `S2`, `crossref`, `pubmed`, `openalex`) route via proxy (`http_proxy`/`https_proxy` or explicit `proxies`) unless already reachable directly.
- **Auto-detection order**: check env (`http_proxy`/`https_proxy`/`ALL_PROXY`) or `<1h`-old `literature/.proxy-resolved.json` → probe TCP + `GET http://export.arxiv.org/` (3s) across `8099 → 7890 → 7892 → 1080 → 8080` → write `literature/.proxy-resolved.json`.
- **Resilience**: if all proxy candidates fail, try direct once (`10s`); if direct fails, dispatch failing batch queries in background via `nohup` into `literature/.pending/`, mark `source_status: proxy_unavailable` in `VERIFICATION_LOG.md`, and degrade verdict to `WARN` — **never** skip Phase 4 or emit `BLOCKED` for network issues. Delete `.proxy-resolved.json` and re-probe after 2 consecutive timeouts.

## 3. Filter-Chain Integrity Audit (`literature/FILTER_CHAIN_AUDIT.json`)

Verify **Authenticity** (every entry in `references.bib` passed ≥1 available layer; no `\cite{TODO}`/`forthcoming`; `VERIFICATION_LOG.md` updated) and **Completeness** (core claims covered or marked `[needs-citation]`, zero orphan refs/citations, `N-1` of `N` sub-directions covered, multi-year span):

```json
{
  "audit_verdict": "PASS | WARN | FAIL",
  "authenticity": {"verified_count": 0, "unverified_count": 0, "details": []},
  "coverage": {
    "core_claims_covered": 0, "core_claims_uncovered": 0,
    "orphan_citations": 0, "orphan_refs": 0,
    "subdirections_covered": 0, "subdirections_total": 0,
    "time_span": {"min_year": 2020, "max_year": 2026, "concentration_warn": false}
  },
  "unavailable_sources": [],
  "verification": {
    "depth": "3-layer | 2-layer-degraded | not_attempted",
    "layers_verified": ["arxiv", "crossref"],
    "layer3_status": "verified | not_required | unavailable_rate_limited | unavailable_network | unavailable_no_credentials | unavailable_error | not_attempted",
    "layer3_detail": ""
  },
  "recommendation": "PROCEED | NEEDS_HUMAN_LIT_supplement | BLOCKED"
}
```
`PASS` / `WARN` (`NEEDS_HUMAN_LIT_supplement`) advance to Phase 5; `FAIL` (0 core claims covered or 0 verified citations) loops back within 3 rounds.
