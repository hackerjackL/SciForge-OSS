---
name: citation-audit
description: "Final multi-layer citation verification across existence, metadata and context axes (arXiv + CrossRef lookups; Semantic Scholar Layer 3 when reachable, with explicit degraded-mode disclosure) catching hallucinated refs, wrong-context citations, title/venue/year drift. Phase 15. Invoke before submission."
license: MIT
compatibility: "Any Agent Skills host; arXiv + CrossRef network access (offline mode checks cached BibTeX/metadata); S2 optional."
allowed-tools: "Read Write WebFetch WebSearch Bash"
metadata:
  version: "1.8.1"
  type: reference-skill
  role: bibliographic-integrity-auditor
---

# Citation Audit

## Quick Reference

- **Purpose**: Final anti-hallucination citation verification across **three axes** (`EXISTENCE`, `METADATA`, `CONTEXT`), backed by arXiv + CrossRef lookups (and Semantic Scholar Layer 3 when reachable).
- **Inputs**: `paper/main.tex`, `paper/sections/*.tex`, `literature/references.bib`.
- **Outputs**: `CITATION_AUDIT.md`, `.sciforge/verdicts/CITATION_AUDIT.json` (plus `paper/CITATION_AUDIT.json`), `.sciforge/traces/citation-audit/`.
- **JSON Schemas, `--uncited` & `soft-only` Specs**: see [`references/audit-modes-and-output.md`](references/audit-modes-and-output.md) and [`citation-discipline.md`](../../shared-references/citation-discipline.md).

> **Terminology**: this skill's **three audit axes** (`EXISTENCE` / `METADATA` / `CONTEXT`) always execute on every cited entry. They are distinct from the retrieval layers (`arxiv` + `crossref` mandatory; `semantic_scholar` optional Layer 3).

## Use When & Job

Run before submission once the draft and bibliography exist (never on placeholder drafts). Catch hallucinated citations, wrong-context claims, author/title/venue/year drift, and phantom DOIs using live lookups in fresh, isolated reviewer contexts. Always emit `CITATION_AUDIT.json` (emitting `NOT_APPLICABLE` if there are no `.bib`/citations).

## Configuration

- `CONTEXT_POLICY=fresh`: never reuse prior audit context.
- `WEB_SEARCH=required`: verify via OpenAlex / CrossRef / arXiv / Semantic Scholar (with `SEMANTIC_SCHOLAR_API_KEY`/`S2_API_KEY` header when set), never from memory.
- `SOFT_ONLY=false` (pass `soft-only` to freeze `.bib` and emit `.tex` rewrite proposals instead) and `--uncited` (opt-in detect-only residual scan).
- Discipline-agnostic: uses universal OpenAlex/arXiv/CrossRef sources per [`discipline-context.md`](../../shared-references/discipline-context.md) (no per-discipline venue allowlists).

## Workflow

1. **Discover & Extract**: locate `references.bib` and `*.tex`, build `cited_keys` (unique `\cite{...}` keys) and `bib_keys`, and extract `(key, file, line, surrounding_sentence)` tuples. (With `--uncited`, report `bib_keys \ cited_keys` detect-only without reviewer calls.)
2. **Audit Each Cited Key (`fresh` context)**: verify the **three axes** via OpenAlex / arXiv / CrossRef (+ Semantic Scholar when reachable):
   - **EXISTENCE**: confirm real DOI / arXiv ID / publisher record (`YES` / `NO` / `UNCERTAIN` + URL). Check multiple sources before emitting `NO`.
   - **METADATA**: check authors, year, venue, title (`correct` / `wrong: ...` / `typo: ...`). Prefer published venue over preprint when both exist.
   - **CONTEXT**: check every citing sentence (`SUPPORTS` / `WEAK` / `WRONG` + reason).
   - Emit per-entry verdict: `KEEP` | `FIX` | `REPLACE` | `REMOVE`. Save traces per [`review-tracing.md`](../../shared-references/review-tracing.md).
3. **Aggregate & Disclose Depth**: compute top-level `verdict` (`NOT_APPLICABLE` if no cites; `BLOCKED` if `.bib` unreadable; `PASS` if all `KEEP`; `WARN` if `FIX`-only; `FAIL` if any `REPLACE`/`REMOVE`; `ERROR` if lookups failed) and write `CITATION_AUDIT.md` + `CITATION_AUDIT.json`.
4. **Apply Fixes & Recompile**: auto-apply metadata `FIX` only when `AUTO_APPLY=true`; `REPLACE`/`REMOVE` require human approval (or `.tex` sentence rewrites under `soft-only`). All `FIX` items must be resolved or marked `unfixable` before closure. Recompile and confirm zero undefined citation/reference warnings.

## Verification Depth and Degraded Mode (Mandatory Disclosure)

`CITATION_AUDIT.json` MUST record these top-level schema fields ([`CITATION_AUDIT.schema.json`](../../shared-references/schemas/CITATION_AUDIT.schema.json)):

| Field | Allowed values | Meaning |
|---|---|---|
| `verification_depth` | `3-layer` / `2-layer-degraded` / `not_attempted` | Retrieval depth actually executed |
| `layers_verified` | subset of `["arxiv", "crossref", "semantic_scholar"]` | Executed layers |
| `layer3_status` | `verified` / `not_required` / `unavailable_rate_limited` / `unavailable_network` / `unavailable_no_credentials` / `unavailable_error` / `not_attempted` | Layer 3 outcome (`unavailable_*` marks degraded audit) |
| `layer3_detail` | string | Raw cause when `layer3_status` starts with `unavailable_` |

- **Degraded ≠ unverified**: `2-layer-degraded` still enforces all three audit axes using arXiv + CrossRef and keeps normal entry verdicts.
- **Never fabricate depth**: claiming `3-layer` or `verified` when Layer 3 did not run is a hard contract violation (`FAIL`). `NOT_APPLICABLE`/`BLOCKED`/`ERROR` emit `not_attempted`. Recover to `3-layer` once S2 is reachable.

## Output Protocols

Follow [`output-protocol.md`](../../shared-references/output-protocol.md) — machine-readable verdicts live in `.sciforge/verdicts/`.

## Closed-Loop Self-Check

A skill is only done when its output passes the mechanical check — not when the prose looks finished. Before reporting completion, run:

```bash
python3 scripts/gate_all.py <workspace> --only citation_audit,citation_support,doi_gate
python3 scripts/validate_verdicts.py <workspace>/.sciforge/verdicts/
```

- Verdict artifact(s) this skill must leave schema-valid: `CITATION_AUDIT.json`.
- `PASS`/`SKIP` (phase not reached or route N/A) → proceed. `FAIL`/`BLOCKED`/`ERROR` → fix the cause and re-run; consume the printed `reason`, do not edit the verdict by hand or weaken the gate.
- `UNPROTECTED` means the gate cannot assure this workspace (kernel-only artifact); say so in the report rather than claiming a pass.
- Run `python3 scripts/gate_all.py --list` for the full gate catalogue; `sciforge gate verdicts --workspace <ws>` is the kernel-side equivalent.

## Boundaries

- Never reuse audit threads, verify from memory, auto-apply `REPLACE`/`REMOVE`, mutate `.bib` under `soft-only`, skip `CITATION_AUDIT.json`, or claim unrun layers.
- Always distinguish wrong-context (fatal) from metadata typos (warn), preserve relative keys in `audited_input_hashes` (no `paper/` prefix), and check OpenAlex/arXiv/CrossRef fallbacks before flagging hallucination.

## See Also

- [`references/audit-modes-and-output.md`](references/audit-modes-and-output.md) — JSON/MD templates, `--uncited`, `soft-only` table & verified-ref cache
- [`../../shared-references/citation-discipline.md`](../../shared-references/citation-discipline.md) — anti-hallucination & DataCite/arXiv DOI protocol
- [`../result-to-claim/SKILL.md`](../result-to-claim/SKILL.md) & [`../experiment-execution/SKILL.md`](../experiment-execution/SKILL.md)
