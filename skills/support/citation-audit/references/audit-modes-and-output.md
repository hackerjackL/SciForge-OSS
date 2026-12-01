# Citation Audit — Output Schemas, Opt-In Modes & Soft-Only Rules

> Progressive-disclosure reference for [`../SKILL.md`](../SKILL.md).

## 1. JSON & Markdown Report Templates

Write `.sciforge/verdicts/CITATION_AUDIT.json` (and `paper/CITATION_AUDIT.json`) on every run (even if no `.bib` / `\cite` exists → `NOT_APPLICABLE`):

```json
{
  "audit_skill": "citation-audit",
  "verdict": "PASS | WARN | FAIL | NOT_APPLICABLE | BLOCKED | ERROR",
  "reason_code": "all_entries_keep | metadata_drift | wrong_context | hallucinated | ...",
  "summary": "One-line human-readable verdict summary.",
  "audited_input_hashes": {
    "references.bib": "sha256:...",
    "main.tex": "sha256:...",
    "sections/1_intro.tex": "sha256:..."
  },
  "trace_path": ".sciforge/traces/citation-audit/<date>_runNN/",
  "thread_id": "<reviewer thread id>",
  "reviewer_model": "<model>",
  "reviewer_reasoning": "xhigh",
  "generated_at": "<UTC ISO-8601>",
  "verification_depth": "3-layer | 2-layer-degraded | not_attempted",
  "layers_verified": ["arxiv", "crossref"],
  "layer3_status": "verified | not_required | unavailable_rate_limited | unavailable_network | unavailable_no_credentials | unavailable_error | not_attempted",
  "layer3_detail": "<raw cause; only when layer3_status starts with unavailable_>",
  "details": {
    "total_entries": 29,
    "counts": {"KEEP": 11, "FIX": 14, "REPLACE": 3, "REMOVE": 1},
    "per_entry": [
      {
        "key": "example2024",
        "verdict": "KEEP | FIX | REPLACE | REMOVE",
        "axis_failures": [],
        "uses": [{"file": "sections/1_intro.tex", "line": 11, "verdict": "SUPPORTS"}]
      }
    ]
  }
}
```
Note: `audited_input_hashes` keys MUST be relative to `paper/` (never prefix with `paper/`).

### `CITATION_AUDIT.md` Sections
Include Summary table (`KEEP | FIX | REPLACE | REMOVE` counts), `## Priority Fixes (CRITICAL — apply before submission)` (`REMOVE` / `REPLACE-CONTEXT` / `FIX` with exact `file:line`), `## All-Clean Entries (no action needed)`, and optional `## Uncited Entries (opt-in)` when `--uncited` is passed.

## 2. Opt-In Modes: `--uncited` and `soft-only`

- **`--uncited` (detect-only)**: compares `bib_keys \ cited_keys`, lists uncited keys with `prune` (default) or `check` (only with concrete local evidence), populates `details.uncited_entries` without invoking external reviewers or altering the top-level `verdict`. If enumeration fails, emit `"uncited_entries": []` and `"uncited_entries_status": "unavailable"`.
- **`soft-only` (freeze `.bib`)**: runs the exact same three audit axes and top-level verdict table, then translates actions without mutating `.bib`:
  - `KEEP` → `keep_unchanged`
  - `FIX` → `keep_metadata_drift_acknowledged` (flag for human submission fix)
  - `REPLACE` → `soften_citing_sentence` (per-occurrence `.tex` rewrite proposal)
  - `REMOVE` → `drop_cite_in_body_only` (MUST remove inline `\cite{X}` and rephrase/re-attribute in `.tex`; never leave a hallucinated `\cite` in the manuscript body).

## 3. Verified-Ref Cache & Comparison With Sibling Audit Skills

- **Cross-run cache (`verified_papers.json`)**: keys DOI/arXiv-id with TTL (e.g., 90 days) to skip re-running EXISTENCE/METADATA checks while still checking CONTEXT against the current draft and still obeying Layer-3 depth disclosure rules.
- **Closure discipline**: unresolved `FIX` items must be repaired and re-verified or marked `unfixable` with explicit justification; never carry silent `FIX` items into submission.
- **Role split**: `/experiment-execution` audits code; `/result-to-claim` audits result→claim mapping; `/citation-audit` audits bibliographic existence, metadata, and citation context.
