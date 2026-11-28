---
name: citation-audit
description: "Final multi-layer citation verification across existence, metadata and context axes (arXiv + CrossRef lookups; Semantic Scholar Layer 3 when reachable, with explicit degraded-mode disclosure) catching hallucinated refs, wrong-context citations, title/venue/year drift. Phase 15. Invoke before submission."
license: MIT
allowed-tools: "Read Write WebFetch WebSearch Bash"
metadata:
  version: "1.8.1"
  type: reference-skill
  role: bibliographic-integrity-auditor
---

# Citation Audit

## Quick Reference

- **Purpose**: Final anti-hallucination citation verification across three axes (EXISTENCE, METADATA, CONTEXT), backed by arXiv + CrossRef lookups (Semantic Scholar Layer 3 when reachable)
- **Input**: paper/main.tex + literature/references.bib
- **Output**: CITATION_AUDIT.md + CITATION_AUDIT.json
- **Key**: Every \cite{key} must resolve to a verified .bib entry

Verify every `\cite{...}` in a paper against three independent axes: existence, metadata correctness, and context appropriateness. This is the bibliographic-integrity layer of SciForge's evidence-and-claim assurance stack.

> **Terminology (v1.7.4)**: this skill's "three axes" (EXISTENCE / METADATA / CONTEXT) are not the same thing as the retrieval "three layers" (arXiv / CrossRef / Semantic Scholar) of `citation-discipline.md`. The three axes always run. The retrieval layers are evidence sources: arXiv + CrossRef are mandatory, Semantic Scholar is the optional Layer 3, and the depth actually achieved is recorded in `CITATION_AUDIT.json` (§Verification Depth below).

## Use When

Run **before submission**, after `paper-writing` has produced the LaTeX draft and bib file, and after `result-to-claim` has verified the claims against results.

Typical prompts:

- "audit the citations"
- "check citations"
- "citation audit"
- "verify references"
- "cross-check references"

**Do not** run this on a half-written draft — most of the work is cross-checking each `\cite` against context, which is wasted on placeholder text.

## Job

For every cited bibliographic entry, invoke a fresh cross-model reviewer with web/OpenAlex/arXiv/CrossRef lookup (plus Semantic Scholar when reachable) to verify (1) the cited paper actually exists at the claimed DOI / arXiv ID / venue, (2) author names / year / venue / title match canonical sources, and (3) the cited paper actually supports the claim it is being used to support. The non-negotiable goal: catch hallucinated authors, wrong years, fabricated venues, version mismatches, and — most dangerously — wrong-context citations where a real paper is cited to support a claim it does not actually establish.

## What This Skill Catches

The dangerous citation problems are **not** wildly fake citations — those are easy to spot. The dangerous ones are:

- **Wrong-context citations**: real paper, but the cited claim is not what that paper actually establishes (e.g., citing Self-Refine to support "self-feedback produces correlated errors" — Self-Refine actually argues the opposite).
- **Author hallucinations**: anonymous-author placeholders that slipped through, missing co-authors, wrong order.
- **Title drift**: arXiv v1 vs v3 with different titles silently merged.
- **Venue confusion**: arXiv preprint cited but the official venue is now CVPR/ICML/NeurIPS — using the wrong record.
- **Year mismatch**: arXiv 2023 preprint with 2024 conference acceptance, year reported inconsistently.
- **Phantom DOIs**: DOI looks real but does not resolve.
- **Self-citation drift**: your own prior work cited with year off by one.

## Configuration

- **CONTEXT_POLICY** = `fresh` — each audit run uses a new reviewer thread. Never reuse prior audit context.
- **WEB_SEARCH** = required — the reviewer must perform real web/OpenAlex/arXiv/CrossRef lookups, not pattern-match from memory.
- **OUTPUT** = `CITATION_AUDIT.md` — human-readable per-entry verdict report.
- **STATE** = `CITATION_AUDIT.json` — machine-readable verdict ledger consumable by downstream tools.
- **SOFT_ONLY** = `false` — when true (set via the `soft-only` flag), the audit runs all three layers normally but **forbids any `.bib` file mutation**. Findings that would otherwise mutate the bib (FIX / REPLACE / REMOVE) are translated into per-occurrence sentence-rewrite proposals against the citing `*.tex` files. Used by callers operating under a hard "freeze the bib" constraint.

> **OSS discipline-agnostic note**: OSS has no per-discipline venue allowlists (no `CS_VENUES` / `PHYSICS_VENUES` / `ECON_VENUES`). The reviewer's per-axis logic (existence / metadata / context) is applied universally — the canonical venue map and fallback bibliography are loaded from `universal-retrieval`'s default OpenAlex/arXiv/CrossRef sources, NOT discipline-specific. See [`shared-references/discipline-context.md`](../../shared-references/discipline-context.md) for the OSS single-row (`general`) discipline contract.

## Workflow

### Step 1: Discover Bib File and Section Files

Locate:

- `references.bib` (or `paper.bib` / similar) under the paper directory
- All `*.tex` files containing `\cite{...}` calls (typically `sec/` or `sections/`)

If multiple bib files exist, audit each separately.

### Step 2: Extract All (cite-key, context) Pairs

For each `\cite{key1,key2,...}` invocation in the paper:

- Record the cite key
- Record the file + line number
- Record the surrounding sentence (≥ 1 full sentence around the cite, for context check)

Output a flat list of `(key, file, line, surrounding_sentence)` tuples. Also build the inverse: for each bib entry, the list of all places it is cited.

Define two protocol sets used throughout the rest of the workflow: `cited_keys` is the set of unique cite keys appearing in any `\cite{...}` invocation across the audited `*.tex` files (de-duplicated), and `bib_keys` is the set of keys parsed from the audited bib file(s). `cited_keys` drives Step 3 (audit only cited entries); `bib_keys \ cited_keys` is the uncited residual surfaced by the `--uncited` opt-in.

### Step 3: Send Each Entry to Fresh Cross-Model Reviewer

For each **cited** bib entry — i.e., each key in `cited_keys` with at least one extracted citation context — invoke a fresh reviewer thread (per-entry, or batch with explicit per-entry isolation). Do **not** send entries in `bib_keys \ cited_keys` to the reviewer; those are detect-only and surface only when `--uncited` is explicitly enabled.

The reviewer prompt structure:

- Role: auditing a bibliographic entry, using web/OpenAlex/arXiv/CrossRef search (Semantic Scholar when reachable)
- Inputs: the bib entry, plus all extracted contexts where this entry is cited, plus the target venue
- Verify three axes:
  1. **EXISTENCE**: does this paper exist at the claimed DOI / arXiv ID / venue? Output: YES / NO / UNCERTAIN, with the verifying URL. Search OpenAlex / CrossRef / arXiv / the publisher site before emitting NO.
  2. **METADATA**: are author names, year, venue, title correct? For each, output: correct / wrong: should be ... / typo: ...
  3. **CONTEXT**: for each use, does the cited paper actually support the surrounding claim? Output per-use: SUPPORTS / WEAK / WRONG, with one-sentence reasoning.
- Emit VERDICT: KEEP / FIX / REPLACE / REMOVE
  - `KEEP`: entry is clean, all uses are appropriate
  - `FIX`: metadata needs correction; uses are appropriate
  - `REPLACE`: cite is wrong-context, find a different paper that actually supports the claim
  - `REMOVE`: entry is hallucinated or unsupportable
- Be honest. If you cannot verify online, say UNCERTAIN; do not guess.

Save traces per the review-tracing protocol.

### Step 4: Aggregate Verdicts

Build `CITATION_AUDIT.json` following the schema in "Submission Artifact Emission" below. Per-entry ledger data goes under `details.per_entry`. The top-level `verdict` is a single overall value (PASS / WARN / FAIL / NOT_APPLICABLE / BLOCKED / ERROR) derived from per-entry verdicts per the decision table; the top-level `summary` is a one-line human-readable string.

```json
{
  "details": {
    "total_entries": 29,
    "counts": { "KEEP": 11, "FIX": 14, "REPLACE": 3, "REMOVE": 1 },
    "per_entry": [
      {
        "key": "lu2024aiscientist",
        "verdict": "KEEP",
        "axis_failures": [],
        "uses": [
          {"file": "sections/1.intro.tex", "line": 11, "verdict": "SUPPORTS"},
          {"file": "sections/6.related.tex", "line": 8, "verdict": "SUPPORTS"}
        ]
      },
      {
        "key": "madaan2023selfrefine",
        "verdict": "FIX",
        "axis_failures": ["CONTEXT"],
        "uses": [
          {"file": "sections/2.overview.tex", "line": 42, "verdict": "WRONG", "note": "Self-Refine demonstrates iterative improvement, not correlated errors"},
          {"file": "sections/6.related.tex", "line": 13, "verdict": "SUPPORTS"}
        ]
      }
    ]
  }
}
```

### Step 5: Generate Human-Readable Report

Write `CITATION_AUDIT.md`:

```markdown
# Citation Audit Report

**Date**: 2026-04-19
**Bib file(s)**: references.bib
**Total entries**: 29

## Summary
| Verdict | Count |
|---------|------|
| KEEP    | 11   |
| FIX     | 14   |
| REPLACE | 3    |
| REMOVE  | 1    |

## Priority Fixes (CRITICAL — apply before submission)

### REMOVE: anon2025placeholder
- Author listed as "Anonymous" — canonical record exists with real authors and full title
- Title is incomplete
- ACTION: Replace key with the canonical citekey, update authors and title

### REPLACE-CONTEXT: example2023priorwork in sec/2.overview.tex:42
- Cited to support a specific technical claim
- The cited paper actually demonstrates a different (related but distinct) phenomenon
- ACTION: Rewrite the sentence; cite the prior work for what it actually establishes

[... continues for each entry ...]

## All-Clean Entries (no action needed)

[list of KEEP keys]
```

When `--uncited` is set, append a `## Uncited Entries (opt-in)` section after "All-Clean Entries".

### Step 6: Apply Fixes (Interactive)

For each FIX/REPLACE/REMOVE verdict, prompt the user:

```
Fix [key]?
  Change: <description of change>
  Files affected: references.bib + sec/X.tex:Y
[Apply / Skip / Defer]
```

If `AUTO_APPLY = true`, apply all FIX-level changes (metadata corrections only). REPLACE and REMOVE always require human approval — they involve content changes.

### Step 7: Recompile and Verify

Recompile the paper and confirm:

- No new `Citation undefined` warnings
- No `Reference undefined` warnings
- Page count unchanged or only minimally affected by metadata fixes

## Uncited Entry Detection (Opt-in)

**Default**: disabled. Existing users see no behavior change — only `\cite{...}` keys are audited, and bib entries with no `\cite` reference in the manuscript are silently ignored.

**Opt-in**: pass `--uncited` on invocation. The skill then performs a set-diff after Step 2 and reports bib entries that appear in any audited bib file(s) but are not cited anywhere in the paper. Detect-only — uncited entries are **not** sent to the cross-model reviewer, so there is no extra reviewer/web-lookup cost.

### Why opt-in

This skill's headline output is the three-axis audit on cited entries. Surfacing uncited bib entries by default would (a) change long-form output for every existing run, and (b) noise up the verdict for users who intentionally maintain a superset bib file (e.g., shared lab bib, in-progress section reorder where the cite has been removed but the entry intentionally retained). The flag preserves zero behavior change for existing callers.

### Effect when enabled

When `--uncited` is set:

- `CITATION_AUDIT.md` gains a `## Uncited Entries (opt-in)` section listing the keys with a one-line suggestion each: `prune` (entry is dead weight; recommend deleting) or `check` (entry might be intentional; flag for user review). Default suggestion is `prune`; only emit `check` when there is concrete local evidence (e.g., a TODO comment in a `.tex` file mentioning the key, or a recently removed `\cite` visible in `git diff`). Do not infer intent from the bib key string alone.
- `CITATION_AUDIT.json` `details` gains an `uncited_entries` array.
- The top-level `verdict` is **unchanged**: uncited entries do not upgrade or downgrade the PASS / WARN / FAIL / etc. classification.
- Verifier gates and downstream skills MUST NOT treat the presence of `uncited_entries` as a blocking signal.

### Fallback when bib enumeration fails

If `--uncited` is enabled but full bib-key enumeration fails:

- Do **not** alter the top-level `verdict`, `reason_code`, or `summary`.
- Emit `details.uncited_entries` as an empty array `[]`.
- Add `details.uncited_entries_status: "unavailable"` plus a one-line note explaining why.
- Verifier gates and downstream skills MUST treat `unavailable` the same as the field being absent: not blocking.

## Soft-Only Mode (Opt-in)

**Default**: disabled. The audit emits the standard `KEEP / FIX / REPLACE / REMOVE` per-entry verdicts and a downstream caller (or the `--apply` path of Step 6) is free to mutate the bib.

**Opt-in**: pass `soft-only` on invocation. This mode is designed for callers that operate under a **hard "freeze the bib" constraint**: if a citation is wrong-context, soften the surrounding sentence; do **not** change, add, or remove the cite itself.

### What soft-only changes

The audit semantics are **unchanged**: existence + metadata + context-appropriateness checks all run, the reviewer is still invoked once per cited entry, and the per-entry KEEP/FIX/REPLACE/REMOVE verdicts are still computed and emitted exactly as in default mode. Only the **action layer** changes — soft-only translates each base verdict into a text-rewrite proposal instead of a bib mutation.

### Verdict translation table

| Base verdict | Soft-only translation | Notes |
|---|---|---|
| `KEEP` | `keep_unchanged` | No action. Cite + sentence are both fine. |
| `FIX` (metadata wrong) | `keep_metadata_drift_acknowledged` | Bib stays as-is. Flag for human review at submission time. Append note: "metadata drift detected but not fixed under --soft-only". |
| `REPLACE` (wrong-context cite) | `soften_citing_sentence` | Per-occurrence sentence-rewrite proposal. For each `\cite{X}` in the body, locate the surrounding sentence and propose a softened version that does not claim what `X` actually establishes. |
| `REMOVE` (cite refers to nonexistent paper — i.e., hallucinated citation) | `drop_cite_in_body_only` | The bib entry is left untouched (per the `--soft-only` invariant), but **the inline `\cite{X}` references in the body MUST be removed and the surrounding sentence rewritten** so it no longer relies on a nonexistent paper. Two sub-strategies the rewriter may use: (a) drop the inline `\cite{X}` entirely and rephrase the sentence to remove the load-bearing claim, OR (b) re-attribute to a different in-bib source that genuinely supports the claim. **Never** leave a `\cite{X}` to a hallucinated paper in the body — that is a worse failure mode than removing the cite, because reviewers will check the reference and find nothing. |

### Hard guarantees under `soft-only`

- **No `.bib` file mutations under any circumstance.** Step 6 ("Apply fixes (interactive)") is bypassed for the bib file; only `*.tex` rewrite proposals are produced (and still require human approval before any text edit).
- If a downstream caller proposes a bib edit while `soft-only` is set, **refuse it**: emit a one-line refusal in the trace and continue to the next finding.
- The top-level `verdict` decision table is **unchanged**: a wrong-context cite still produces `FAIL` with `reason_code: wrong_context`. Soft-only does not silence the finding; it only constrains the action layer.
- `soft-only` composes with `--uncited`: both flags can be set together. Uncited entries remain detect-only and are not subject to soft-only translation (there is no citing sentence to soften).

## Verification Depth and Degraded Mode (v1.7.4 — mandatory disclosure)

The three audit axes always run. Which **retrieval layers** actually executed is a separate, machine-readable fact that every emission must record. Two layers (arXiv existence + CrossRef DOI/metadata) already block fabricated references, the dominant threat; Layer 3 (Semantic Scholar fuzzy match plus venue/citation-count cross-checks) adds evidence, and its absence is disclosed rather than papered over.

`CITATION_AUDIT.json` MUST carry these top-level fields on every run (schema: `skills/shared-references/schemas/CITATION_AUDIT.schema.json`):

| Field | Allowed values | Meaning |
|-------|----------------|---------|
| `verification_depth` | `3-layer` / `2-layer-degraded` / `not_attempted` | Depth actually achieved |
| `layers_verified` | subset of `["arxiv", "crossref", "semantic_scholar"]` | Layers that actually executed; a listed layer ran, but per-entry outcomes live in `details.per_entry` |
| `layer3_status` | `verified` / `not_required` / `unavailable_rate_limited` / `unavailable_network` / `unavailable_no_credentials` / `unavailable_error` / `not_attempted` | Layer 3 outcome; `unavailable_*` marks a degraded audit |
| `layer3_detail` | free string | Raw cause (e.g. `HTTP 429 from api.semanticscholar.org after 3 attempts`) |

Rules:
- **Degraded ≠ unverified**: `verification_depth: "2-layer-degraded"` means every audited entry was checked against arXiv + CrossRef; it does not mean the references are unverified, and it does not by itself change the entry verdicts.
- **Never claim a layer that did not run**: writing `verification_depth: "3-layer"` or `layer3_status: "verified"` when Layer 3 was unavailable is a fabricated audit record — worse than a citation error. Such a verdict is a contract violation and MUST be treated as `FAIL` by the parent/verifier.
- **`not_attempted` is the honest value** for `NOT_APPLICABLE` (no citations), `BLOCKED` (unreadable bib) and `ERROR` (reviewer failure) runs: `verification_depth: "not_attempted"`, `layers_verified: []`, `layer3_status: "not_attempted"`.
- **Recovery**: when S2 becomes reachable (API key configured in `SEMANTIC_SCHOLAR_API_KEY`/`S2_API_KEY` and sent as `x-api-key`, or the rate limit lifts), re-run Layer 3 for the entries verified in degraded mode and upgrade the fields to `3-layer`.

## Submission Artifact Emission

This skill **always** writes `paper/CITATION_AUDIT.json`, regardless of caller or detector outcome. A paper with no `.bib` file or no `\cite{...}` usage emits verdict `NOT_APPLICABLE`; silent skip is forbidden. `paper-writing` Phase 6 and the verifier both rely on this artifact existing at a predictable path.

The artifact conforms to the schema in [`shared-references/assurance-contract.md`](../../shared-references/assurance-contract.md):

```json
{
  "audit_skill":      "citation-audit",
  "verdict":          "one of: PASS | WARN | FAIL | NOT_APPLICABLE | BLOCKED | ERROR",
  "reason_code":      "all_entries_keep | metadata_drift | wrong_context | hallucinated | ...",
  "summary":          "One-line human-readable verdict summary.",
  "audited_input_hashes": {
    "references.bib":             "sha256:...",
    "main.tex":                   "sha256:...",
    "sections/3.related.tex":     "sha256:..."
  },
  "trace_path":       ".sciforge/traces/citation-audit/<date>_run<NN>/",
  "thread_id":        "<reviewer thread id>",
  "reviewer_model":   "<model>",
  "reviewer_reasoning": "xhigh",
  "generated_at":     "<UTC ISO-8601>",
  "verification_depth":  "3-layer | 2-layer-degraded | not_attempted",
  "layers_verified":     ["arxiv", "crossref"],
  "layer3_status":       "verified | not_required | unavailable_rate_limited | unavailable_network | unavailable_no_credentials | unavailable_error | not_attempted",
  "layer3_detail":       "<raw cause; only when layer3_status starts with unavailable_>",
  "details": {
    "total_entries":  29,
    "per_entry":      [ { "key": "madaan2023selfrefine",
                          "verdict": "one of: KEEP | FIX | REPLACE | REMOVE",
                          "axis_failures": [ "one of: CONTEXT | METADATA | EXISTENCE" ],
                          "note": "..." } ]
  }
}
```

### `audited_input_hashes` scope

Hash the **declared input set** actually passed to this audit: the `.bib` file, `main.tex`, and every `sections/*.tex` file that supplied citation contexts. Do NOT hash extracted contexts from `/tmp` or other transient paths — if you need to stage extracted contexts, materialize them under `paper/.sciforge/` so the verifier can rehash reproducibly.

**Path convention**: keys are **paths relative to the paper directory** (no `paper/` prefix — the verifier already resolves relative to the paper dir; prefixing produces `paper/paper/...` and false-fails as STALE). Use **absolute paths** for any file outside the paper dir.

### Verdict decision table

| Input state                                                    | Verdict          | `reason_code` example |
|----------------------------------------------------------------|------------------|-----------------------|
| No `.bib` file or no `\cite{...}` usage                        | `NOT_APPLICABLE` | `no_citations`        |
| `.bib` file referenced but unreadable / missing                | `BLOCKED`        | `bib_unreadable`      |
| Every entry KEEP, all three axes green                         | `PASS`           | `all_entries_keep`    |
| Only FIX verdicts (metadata drift, no context errors)          | `WARN`           | `metadata_drift`      |
| Any REPLACE or REMOVE (wrong-context or hallucinated entry)    | `FAIL`           | `wrong_context`       |
| Web lookups timed out / reviewer invocation failed             | `ERROR`          | `reviewer_error`      |

The `--uncited` flag does **not** appear in this table: uncited entries are advisory only and never alter the top-level verdict or reason_code.

`verification_depth` also does **not** appear in this table: a degraded audit keeps the entry-level verdict semantics (every entry was still checked on all three axes against arXiv + CrossRef) and discloses the missing retrieval layer through the depth fields. A verdict that omits those fields, or that claims `3-layer` while `layer3_status` is `unavailable_*`, is a contract violation.

**Metadata precedence**: metadata-drift warnings are FIX-level (WARN), not FAIL — they reflect metadata drift, not hallucination or wrong-context. The reviewer's per-entry `note` field MUST include the corrected metadata so the user can apply the FIX directly.

## Output Protocols
> **v5.2 verdict artifact location**: All machine-readable verdict/hash/audit JSON produced by this skill is written to `.sciforge/verdicts/` (filenames per the artifact directory structure in [`output-protocol.md`](../../shared-references/output-protocol.md); narrative reports stay in the original stage directory).


> Follow these shared protocols for all output files:
> - **[Output Protocol](../../shared-references/output-protocol.md)** — versioned writes + MANIFEST logging + output language (merged single source of truth)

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

**Never**:

- Reuse a prior reviewer thread — every audit run uses a fresh thread.
- Skip web lookups and pattern-match from memory — web access is required.
- Auto-apply REPLACE or REMOVE verdicts — they always require human approval.
- Silently skip writing `CITATION_AUDIT.json` — the artifact is mandatory regardless of outcome.
- Auto-enable uncited detection — it is opt-in only; never block on uncited entries.
- Mutate any `.bib` file while `--soft-only` is set.
- Emit a depth claim that did not happen — `verification_depth: "3-layer"` / `layer3_status: "verified"` require Layer 3 to have actually run.
- Emit REMOVE based solely on one lookup source returning no result — fall back to additional sources (OpenAlex / CrossRef / arXiv / publisher site) first.

**Always**:

- Treat wrong-context citations as more dangerous than metadata typos.
- Emit `CITATION_AUDIT.json` with a verdict for every run.
- Record `verification_depth`, `layers_verified`, `layer3_status` and (when non-verified) `layer3_detail` on every emission.
- Preserve existing callers' output exactly when `--uncited` is not set.
- Run once per submission — the audit is wall-clock expensive (web lookups for each entry).
- Use the canonical author/year/venue/title forms returned by the lookup sources before metadata comparison (see Step 3 reviewer prompt).
- Search OpenAlex / CrossRef / arXiv as fallback when the primary source returns no result, before emitting a hallucination verdict.

## Known Limitations

- **Coverage gap**: very recent papers (< 2 weeks) may not yet be indexed in OpenAlex / CrossRef. Reviewer should fall back to the arXiv / publisher site.
- **Pre-print vs published**: when both exist, reviewer should prefer the published venue (ICML 2024 over arXiv 2401.xxxxx) but flag both.
- **Anthology vs OpenReview**: NeurIPS/ICLR papers have OpenReview entries before official proceedings; both are valid sources.
- **Multi-author truncation**: bib entries with 6+ authors using `and others` are conventional and not flagged unless the truncation hides a co-author the user explicitly cares about.

## Closure discipline (v1.4.0)

The audit MUST NOT close while FIX items remain unresolved: every FIX (author-list correction, context mis-attribution, weak citation) is either repaired (re-verify through the retrieval chain: arXiv → CrossRef, plus Semantic Scholar when reachable) or explicitly declared `unfixable` with a reason (e.g., source metadata genuinely absent). Silent carry-over of FIX items into the final manuscript is a contract violation — the eval gate treats unresolved FIX items as a blocked citation audit.

## Output Shape

- `CITATION_AUDIT.md` (human-readable report) at paper root
- `CITATION_AUDIT.json` (machine-readable ledger; schema above) at paper root
- `.sciforge/traces/citation-audit/<date>_runNN/` (per-entry review traces)
- Optional: applied fixes to `references.bib` + `sec/*.tex` (with `--apply` flag)
- Optional: `details.uncited_entries` field in JSON + `## Uncited Entries (opt-in)` MD section (with `--uncited` flag)

## Key Rules

- **Fresh reviewer thread per audit run** — never reuse prior review context.
- **Web access required** — the reviewer must do real lookups, not memory pattern-match.
- **Wrong-context > metadata** — a real paper used to support a wrong claim is more dangerous than a typo in author name.
- **REPLACE/REMOVE require human approval** — never auto-modify content claims.
- **Always emit, never block** — this skill always writes `CITATION_AUDIT.json` with a verdict; the decision to block finalization lives in `paper-writing` Phase 6 + the verifier, driven by the `assurance` level.
- **Run once per submission** — the audit is wall-clock expensive (web lookups for each entry); not for every save.
- **Uncited detection is opt-in only** — never auto-enable; never block on uncited entries; existing callers must observe identical output if they do not pass `--uncited`.
- **Under `--soft-only`, citation-audit emits text-rewrite proposals only; bib files are never mutated regardless of finding severity.**

## Comparison with Other Audit Skills

| Skill | What it audits | What it catches |
|-------|---------------|-----------------|
| `/experiment-execution` | Evaluation code | Fake ground truth, self-normalized scores, phantom results |
| `/result-to-claim` | Result-to-claim mapping | Claims unsupported by evidence |
| `/citation-audit` | Bibliographic entries | Hallucinated refs, wrong-context citations, metadata errors |

Together: code → result → claim → cited claim. Each layer has cross-family review with no executor in the validator path.

## See Also

- `/result-to-claim` — sibling skill for claim verdict assignment from results
- `/experiment-execution` — sibling skill for evaluation code integrity
- [`shared-references/citation-discipline.md`](../../shared-references/citation-discipline.md) — protocol document for citation hygiene
- [`shared-references/reviewer-independence.md`](../../shared-references/reviewer-independence.md) — cross-model review constraints
- [`shared-references/integration-contract.md`](../../shared-references/integration-contract.md) — reserved overlay rows for other discipline venue allowlists (CS-ML / Physics / General)

## Verified-ref cache (v1.5.0 — cross-run, optional)

Re-verifying the same canonical references every run wastes time on long tasks. Keep a local
`verified_papers.json` cache (key: DOI/arXiv-id → {layers passed, timestamp, metadata}); a ref
verified within the TTL (e.g. 90 days) skips the existence/metadata re-check and only re-checks
the CONTEXT axis against the current manuscript. A cache miss or any drift falls back to the
full retrieval chain (arXiv → CrossRef, plus Semantic Scholar when reachable).
The cache never weakens verification: existence/metadata are re-checked on TTL expiry and any
FIX invalidates the entry. Cache hits do not exempt the run from the depth disclosure: if
Layer 3 is unavailable, `verification_depth` is still `2-layer-degraded`.
