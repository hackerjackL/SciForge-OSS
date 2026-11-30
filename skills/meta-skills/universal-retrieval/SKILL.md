---
name: universal-retrieval
description: "Literature search + multi-layer anti-hallucination citation verification (arXiv + CrossRef mandatory; Semantic Scholar Layer 3 when reachable, 2-layer degraded mode explicitly disclosed) + filter-chain integrity audit + a broad wave that mines GAP_REPORT.md then targeted waves per surviving idea. Phase 4 (MANDATORY, never skipped). Invoke for any literature/citation work."
license: MIT
allowed-tools: "Read Write WebFetch WebSearch Bash"
metadata:
  version: "1.8.1"
  type: reference-skill
  role: academic-retriever
---

# Meta-Skill: Universal Academic Retrieval

## Quick Reference

- **Purpose**: Multi-source academic search + multi-layer anti-hallucination citation verification (arXiv + CrossRef required; Semantic Scholar Layer 3 when reachable)
- **Input**: Search query (+ wave mode: broad | targeted)
- **Output**: references.bib + landscape_report.md + VERIFICATION_LOG.md + **GAP_REPORT.md (broad wave)** + **TARGETED_WAVE_LOG.md (targeted waves)**
- **Key**: 6 sources (arXiv→S2→CrossRef→PubMed→Web→OpenAlex); every citation must pass the two mandatory layers (arXiv existence + CrossRef DOI/metadata); Layer 3 (Semantic Scholar fuzzy match) runs whenever reachable and its absence is disclosed, never silently skipped; v6.0 gap chain: literature is the upstream of ideas, not their filter

## Use When

Use this skill whenever the AI scientist needs to find, verify, or retrieve real academic references for any scientific question — regardless of discipline.

Typical prompts:
- "Find references on this topic"
- "search for papers on quantum entanglement"
- "find recent work on this topic"
- "verify if this paper exists"
- "get the DOI for this reference"

This is the **anti-hallucination** meta-skill: every citation in the final output must have a real, verifiable academic source. No paper is ever fabricated from memory.

## Job

Provide a unified multi-source academic search interface that routes queries to the most suitable databases, verifies every candidate paper via real APIs, and returns structured, citable results.

**The skill does not interpret paper content — it only retrieves, verifies, and formats metadata.**

Non-negotiable goals:
1. **Every paper in the output carries a real-existence verification tag** — no paper is included on faith
2. **No paper is silently dropped** — every candidate paper is either verified or explicitly marked unverifiable
3. **The anti-hallucination protocol is mandatory** — arXiv batch check → CrossRef DOI are the two required layers; Semantic Scholar fuzzy match is Layer 3 and runs whenever reachable. When Layer 3 is unavailable the audit degrades to two layers and MUST record the disclosure (§Verification Depth and Degraded Mode), never a silent or fabricated 3-layer claim
4. **Every citation carries a verifiable DOI or arXiv ID** — no "forthcoming"/"submitted" entries without verification

## Wave Protocol (v6.0 gap chain — literature first, ideas second)

**Why** (CRUX arXiv:2607.27191 failure mode #1): an agent that generates ideas before reading the literature cannot tell which questions are worth asking — it packages thin results as findings and never identifies the gaps its work should fill. The pipeline therefore runs retrieval in **waves**, and idea-scoring waits on the first one:

1. **Broad wave** (Phase 4 entry, before idea scoring settles): full multi-source survey per the steps below. Besides `references.bib` / `landscape_report.md`, the broad wave MUST mine and write `literature/GAP_REPORT.md` — the structured gap list:

   ```markdown
   ## GAP_REPORT — {problem domain} (broad wave, {date})
   | gap-id | gap_type | statement | evidence (cite keys) | priority |
   |--------|----------|-----------|----------------------|----------|
   | GAP-01 | contradiction | <one sentence: two camps report incompatible findings> | @a2024, @b2025 | high |
   | GAP-02 | unsolved_node | <an open problem the frontier papers explicitly name> | @c2025 | high |
   | GAP-03 | method_blank | <no existing method handles setting X> | @d2023, @e2024 | medium |
   | GAP-04 | data_blank | <no public dataset/benchmark covers Y> | @f2024 | medium |
   | GAP-05 | generalization_blank | <results shown only for Z; extension unknown> | @g2025 | low |
   ```

   Rules: every gap carries ≥1 verified cite key from `references.bib` (no gap may rest on an unverified or absent paper — the verification protocol and its degraded-mode disclosure apply to gap evidence too); `gap_type` ∈ {contradiction, unsolved_node, method_blank, data_blank, generalization_blank}; `landscape_report.md` §Gap identification and GAP_REPORT.md must agree (the report is the narrative, GAP_REPORT.md the machine-anchored list).
2. **Gap anchoring hand-off**: `/idea-discovery` consumes GAP_REPORT.md — every promoted idea must cite a gap-id (or a capped `exploratory` slot); idea-scoring before GAP_REPORT.md is readable is forbidden (`pending-literature`, see auto-pipeline Group A).
3. **Targeted waves** (after MCTS selection, before Phase 3 novelty collision): one retrieval wave per surviving idea, seeded by its anchored gap + idea-specific keywords; new papers pass the same verification protocol (and inherit/refresh the run's `verification_depth` disclosure) and are appended to `references.bib` / `verified_papers.json`; each wave is logged as one append-only entry in `literature/TARGETED_WAVE_LOG.md` (idea-id → gap-id → queries → papers added → collision pre-check note). Targeted waves that find a direct duplicate of the idea must say so in the log — `/novelty-check` reads it.

## Data Sources

Search in priority order. Search sources are optional — if one is unavailable, continue to the next, but **record it in `unavailable_sources`** (VERIFICATION_LOG.md + FILTER_CHAIN_AUDIT.json). A missing source is disclosed, never silently dropped; for Semantic Scholar specifically the Layer 3 rules in §Verification Depth and Degraded Mode apply.

| Priority | Source | Provides | Coverage |
|--------|----|---------|---------|
| 1 | **arXiv API** | Preprint metadata (title, abstract, authors, categories, PDF URL) | All STEM fields, fastest updates |
| 2 | **Semantic Scholar API** | Published papers, citation counts, venue, TLDR | Broad CS + science, best for impact |
| 3 | **CrossRef API** | DOI resolution, journal metadata, author names | All published journals |
| 4 | **PubMed API** | Biomedical literature | Biology, medicine, neuroscience |
| 5 | **Web Search** | General web + Google Scholar | Anything not covered by the APIs above |
| 6 | **OpenAlex API** | Open scholarly graph, author disambiguation | All disciplines, best for citation networks |

## Anti-Hallucination Verification Protocol (3 layers when available)

Every candidate paper **must** pass the layers below before entering the final report:

### Layer 1: arXiv Batch Verification (required)
- Collect the arXiv IDs of all candidate papers
- Query `http://export.arxiv.org/api/query` in batches of 40 IDs
- Verify: title, authors, abstract, categories are consistent
- Status: `verified` / `unverified` / `error`

### Layer 2: CrossRef DOI Verification (required)
- For papers with a DOI, query `https://api.crossref.org/works/{doi}`
- Verify: DOI resolves, title matches, at least one author matches
- **arXiv DOIs (`10.48550/arXiv.*`)**: registered at **DataCite**, not CrossRef — verify via arXiv API (Layer 1) + `https://api.datacite.org/dois/{doi}` (or `https://doi.org/{doi}` with `Accept: application/x-bibtex`); never treat a CrossRef 404 on `10.48550/*` as a fabricated DOI
- Status: `verified` / `unverified` / `error`

### Layer 3: Semantic Scholar Fuzzy Match (when reachable)
- For papers not verified by Layers 1-2, query the Semantic Scholar API by title
- Use fuzzy matching (threshold ≥ 0.6)
- Verify: at least 2 metadata fields match (authors, year, venue, title)
- Status: `verified` / `unverified` / `error`
- **Credentials**: if `SEMANTIC_SCHOLAR_API_KEY` or `S2_API_KEY` is set in the environment, send it as the `x-api-key` header (an authenticated quota is the documented cure for 429s). No code in this repo reads the key for you — the host agent must attach the header on every S2 request
- **Retry budget**: 3 attempts with backoff; a persistent 429 is `unavailable_rate_limited`, a timeout/DNS/5xx is `unavailable_network`

### Verification Depth and Degraded Mode (v1.7.4 — disclosure is mandatory)

Two layers (arXiv existence + CrossRef DOI/metadata) already block fabricated references, which is the dominant threat. Layer 3 adds fuzzy title matching plus venue/citation-count cross-checks. When Layer 3 cannot run, the audit **degrades to two layers and records exactly that** — the audit is not "unverified", and it is never reported as 3-layer.

Every run MUST write this telemetry to `literature/VERIFICATION_LOG.md` and to the `verification` object of `literature/FILTER_CHAIN_AUDIT.json` (and downstream to `CITATION_AUDIT.json` at Phase 15):

| Field | Allowed values | Meaning |
|-------|----------------|---------|
| `verification_depth` | `3-layer` / `2-layer-degraded` / `not_attempted` | Depth actually achieved this run |
| `layers_verified` | subset of `["arxiv", "crossref", "semantic_scholar"]` | Layers that actually executed (a listed layer ran; it does not assert every entry passed it) |
| `layer3_status` | `verified` / `not_required` / `unavailable_rate_limited` / `unavailable_network` / `unavailable_no_credentials` / `unavailable_error` / `not_attempted` | Layer 3 outcome and, when unavailable, why |
| `layer3_detail` | free string | Raw cause (e.g. `HTTP 429 from api.semanticscholar.org after 3 attempts`) so the disclosure itself is auditable |

Rules:
- **Degraded ≠ unverified.** A `2-layer-degraded` PASS means every entry passed at least one **available** layer (arXiv or CrossRef). Entries that would have needed Layer 3 stay `unverified` in `unverified_papers.json`; they are never promoted on the author's word.
- **Never fabricate the audit record.** Writing `verification_depth: "3-layer"` (or `layer3_status: "verified"`) when Layer 3 did not run is worse than a citation error — it is a falsified audit. Treat any such mismatch as `FAIL`.
- **Disclosure, not a verdict change.** Degraded depth does not by itself change `audit_verdict`; the telemetry above is the machine record, and `unavailable_sources` lists `semantic_scholar`. A PASS is only ever "every entry passed at least one available layer".
- **Recovery is mandatory.** When S2 becomes reachable again (API key configured, rate limit lifted), re-run Layer 3 for the entries verified in degraded mode, upgrade `verification_depth` to `3-layer`, and clear the disclosure.

### Final Verdict
- `PASS` — passes at least 2 of the available layers (in degraded mode: arXiv + CrossRef)
- `WARN` — passes 1 layer, or partial match in 2 layers
- `BLOCKED` — passes 0 layers, or fatal mismatch
- `ERROR` — API failure, cannot determine (record `verification_depth: "not_attempted"`)

## OSS Single-Activity-Bar Strategy (upgrade supplement)

OSS is discipline-agnostic and real research problems span 10+ fields, so **source priorities must not be hard-switched by discipline** (the main repo SciForge has different source priorities + citation windows for 4 disciplines; OSS does not). OSS uses **unified priority** (arXiv → S2 → CrossRef → PubMed → Web → OpenAlex, see table above) and applies the same parameter set to all problems:

- **Unified citation window** `min_year=2020` (the main repo uses 6/12/18-month windows varying by discipline; OSS uses a unified absolute year)
- **Recency hard gate (v5.0 — prevents "stale literature")**: **papers from the last 2 years must be ≥ 40%** of retrieved results (`recency_ratio` written to `landscape_report.md` and to verification output `time_span.recency_ratio`). If below → WARN + **automatically trigger one re-retrieval with a narrower window** (`min_year = current year - 2`, merged and deduplicated with original results); if still <40% after re-retrieval and the direction is active → mark `recency_gap` and report to the caller (this signal is consumed by the `/novelty-check` collision audit). Exception: classical/foundational fields (e.g., classical-theorem textual research in pure mathematics) may tolerate low recency, but the reason must be stated in the report
- **Unified source priority** (priority 1-6 in the table above, no discipline switching)
- **Unified retrieval count** `max_papers=30` (the main repo varies by discipline; OSS is unified)
- **Unified verification level** `verification_level=full` (the anti-hallucination protocol is mandatory; no discipline downgrade path. `full` means arXiv + CrossRef always, Layer 3 whenever reachable, with the degraded-mode disclosure of §Verification Depth when it is not)

**OSS has no `discipline-context` source-priority override** — see the OSS one-line contract in [`discipline-context.md`](../../shared-references/discipline-context.md): all problems uniformly use the `general` row, i.e., the unified priority above. If you encounter legacy code migrated from the main repo that references `DISCIPLINE_CONTEXT.source_priorities`, **delete that branch** — OSS has no such discipline-switching logic.

## Network Proxy Contract (v2.2 — mihomo mandatory)

**Literature search is never skipped** (see [`auto-pipeline/SKILL.md`](../../orchestrator/auto-pipeline/SKILL.md) Phase 4 v2.2: it must run even for theory-only, to avoid duplicate proofs). To reach arxiv/S2/crossref/pubmed/openalex, this skill goes through the **mihomo proxy**:

| Setting | Value | Notes |
|------|-----|------|
| Proxy address | `http://127.0.0.1:8099` (default; auto-probed at startup, see "Proxy Auto-Detection" below) | mihomo mixed port (HTTP + SOCKS5); fall back through the candidate sequence if probing fails |
| Mode | `rule` (rule mode) | Default rule mode; CN domains go direct, external traffic goes through the proxy |
| How to enable | Set `http_proxy`/`https_proxy` environment variables on all HTTP requests OR pass `proxies={"http": "...", "https": "..."}` explicitly in the request library | Supported by both Python `urllib`/`requests` |
| Failure fallback | If the proxy times out, retry the single query in the background via `nohup` (long tasks run in background, foreground continues with other sources) | Follow [`background-dispatch-protocol.md`](../../shared-references/background-dispatch-protocol.md) |

**Hard rule**: all external API calls (arxiv export, S2 graph, crossref works, pubmed eutils, openalex) **must go through the proxy**. No direct external connections (direct arxiv/s2/crossref connections time out in CN environments). The proxy routes automatically via mihomo rule mode — academic API domains go through the proxy, CN domains go direct.

### Proxy Auto-Detection (auto-mount — user hard requirement: detect and mount autonomously, never skip due to network)

This skill **does not assume a fixed proxy port**; at startup it autonomously probes and mounts the proxy per the protocol below (even though mihomo defaults to `8099`, reachability must be tested live — never assumed from config):

1. **Explicit config first**: if the environment variables `http_proxy`/`https_proxy`/`ALL_PROXY` are already set, or `literature/.proxy-resolved.json` exists with `detected_at` < 1h old, use it directly and skip probing.
2. **Candidate port probing** (in priority order, try one by one until the first reachable): `8099` (mihomo mixed-port default) → `7890` (Clash legacy HTTP) → `7892` (Clash SOCKS) → `1080` → `8080`.
3. **Probing method**: for each candidate `http://127.0.0.1:<port>`, issue a TCP connection probe with `python3` (`socket.connect_ex(('127.0.0.1',<port>)`, `timeout=2s`, return 0 means reachable); after TCP succeeds, send one GET to `http://export.arxiv.org/` via that proxy (`timeout=3s`, expect 2xx/3xx) to confirm the proxy really forwards external traffic. The first candidate passing both checks is selected.
4. **Mount**: once selected, write `literature/.proxy-resolved.json`:
   ```json
   {"proxy":"http://127.0.0.1:<port>","port":<port>,"detected_at":"<ISO8601>","probed":["8099","7890","7892","1080","8080"],"method":"tcp+http","tcp_ok":true,"http_forward_ok":true}
   ```
   and set `http_proxy`/`https_proxy` to that address for all subsequent requests (`requests`: pass `proxies={"http":...,"https":...}`; `urllib`: use `ProxyHandler`).
5. **All candidates unreachable** → **never give up, never skip Phase 4**: (a) first try direct connection once (`timeout=10s`); (b) if direct also fails → enable `nohup` background retries for that source (see "Network Timeout Handling"), record `source_status: proxy_unavailable` in `VERIFICATION_LOG.md`, downgrade the overall Phase 4 verdict to `WARN` (degrade to searching available sources) — **Phase 4 itself is never downgraded to `SKIP`/`NOT_APPLICABLE`/`BLOCKED`-by-network**.
6. **Re-probing**: if a mounted proxy times out 2 consecutive times during requests, delete `.proxy-resolved.json` and return to step 2 to re-probe (mihomo may have restarted on a different port).

**Strictly forbidden**: skipping any of literature search, filter-chain integrity audit, or dataset downloads due to network problems. Network issues may only downgrade the verdict from `PASS` to `WARN` — never to `SKIP`/`NOT_APPLICABLE`/`BLOCKED` for network reasons.

**Network timeout handling** (user requirement: if timeouts persist even with the VPN up, download in the background via nohup first and work on other things in parallel):
1. Set `timeout=30s` on each API request; on timeout, retry once (a different endpoint).
2. If a whole batch (e.g., the arxiv 40-ID batch) times out, run that batch query in the background via `nohup`, writing results to `literature/.pending/`, and continue with other sources (S2/crossref/pubmed) in the foreground.
3. Collect the background query results at Phase 10 (result-to-claim) or Phase 15 (citation-audit).
4. If a source is unavailable throughout (even via proxy), record `source_status: unavailable` in `VERIFICATION_LOG.md` and **do not skip Phase 4** — degrade to searching available sources + WARN.

## Filter-Chain Integrity Audit (v2.2 — real + complete)

After literature search completes and before entering Phase 5, the **filter-chain integrity audit** must pass — verifying that the filtered citations are both "real" and "complete":

### Authenticity check (every citation is real)
- Every `references.bib` entry passes at least 1 of the **available** verification layers — in normal mode arXiv/CrossRef/S2, in degraded mode arXiv/CrossRef only. An entry that could only have been verified by Layer 3 stays `unverified`
- No `\cite{TODO}`, `\cite{forthcoming}`, or hand-written BibTeX (except special handling for books/technical reports)
- `VERIFICATION_LOG.md` records the verification status + layers passed for each entry, plus the run-level `verification` telemetry of §Verification Depth and Degraded Mode

### Completeness check (coverage is complete)
- **Core claim coverage**: every core claim of the idea in `FINAL_PROPOSAL.md` is supported by at least 1 citation OR marked `[needs-citation]` for human follow-up
- **No orphan citations**: every key in `references.bib` appears in the body text `\cite{}` at least once (and vice versa — no `\cite` points to a nonexistent key)
- **Sub-direction coverage**: if `landscape_report.md` identifies N research sub-directions, at least N-1 must have citation coverage (one "gap" is allowed as this work's contribution)
- **Time coverage**: citations must not all concentrate in a single year (if all fall in one year, WARN — classic literature may be missing)

### Verification output
The filter-chain integrity audit writes to `literature/FILTER_CHAIN_AUDIT.json`:
```json
{
  "audit_verdict": "PASS | WARN | FAIL",
  "authenticity": {"verified_count": N, "unverified_count": M, "details": [...]},
  "coverage": {
    "core_claims_covered": X,
    "core_claims_uncovered": Y,
    "orphan_citations": Z,
    "orphan_refs": W,
    "subdirections_covered": K,
    "subdirections_total": T,
    "time_span": {"min_year": ..., "max_year": ..., "concentration_warn": bool}
  },
  "unavailable_sources": ["arxiv" | "s2" | ...],
  "verification": {
    "depth": "3-layer | 2-layer-degraded | not_attempted",
    "layers_verified": ["arxiv", "crossref"],
    "layer3_status": "verified | not_required | unavailable_rate_limited | unavailable_network | unavailable_no_credentials | unavailable_error | not_attempted",
    "layer3_detail": "raw cause when Layer 3 is unavailable"
  },
  "recommendation": "PROCEED | NEEDS_HUMAN_LIT_supplement | BLOCKED"
}
```

- Degraded depth is disclosed by `verification` + `unavailable_sources`; it does not by itself change `audit_verdict`. A PASS always means every entry passed at least one available layer.

- `PASS` → Phase 5 proceeds
- `WARN` → Phase 5 proceeds, but the `NEEDS_HUMAN_LIT_supplement` flag is recorded in `.sciforge/logs/pipeline.log` and the `.sciforge/PIPELINE_STATUS.md` execution report (human supplements the literature later)
- `FAIL` (no core claim covered OR all citations unverified) → fall back to Phase 4 re-search (up to 3 rounds)

## Configuration

| Parameter | Type | Default | Description |
|------|------|------|------|
| `sources` | list | `["arxiv", "semantic_scholar", "crossref", "pubmed", "web", "openalex"]` | Which sources to search — OSS defaults to all 6 sources (the main repo defaults to 4; OpenAlex was added in a main-repo upgrade; OSS already includes it) |
| `max_papers` | int | `30` | Maximum papers in the final output (OSS unified, does not vary by discipline) |
| `min_year` | int | `2020` | Earliest publication year considered (OSS unified absolute year, not discipline-specific citation windows) |
| `verification_level` | enum | `full` | `full` (arXiv + CrossRef required, Layer 3 when reachable — OSS mandatory default), `quick` (arXiv only), `none` (no verification, **not recommended in OSS** — breaks the downstream `/citation-audit` evidence contract) |

## Steps

### Step 1: Parse the Search Query

Extract from the request:
1. **Research topic** — the core scientific question or field
2. **Sub-topics** — specific aspects to explore
3. **Time range** — how recent the papers should be
4. **Type** — survey, original research, methodology, dataset
5. **Constraints** — specific authors, venues, or methods to include/exclude

### Step 2: Multi-Source Search

Execute searches in priority order:
1. arXiv API — structured query with category filters
2. Semantic Scholar — filtered by research field (when reachable; otherwise record `unavailable_sources`)
3. CrossRef — DOI-based metadata query
4. Web Search — topics not covered by the academic APIs

Deduplicate by arXiv ID or DOI.

### Step 3: Multi-Layer Verification

Run the verification protocol on every candidate paper:
1. If it has an arXiv ID → Layer 1 (arXiv)
2. If it has a DOI → Layer 2 (CrossRef)
3. If still unverified → Layer 3 (Semantic Scholar), **when reachable**; if S2 is down, record the §Verification Depth disclosure and leave the entry `unverified` rather than promoting it
4. Compute the final verdict and write the `verification` telemetry

**Special handling:**
- Books: verify via CrossRef ISBN query
- Technical reports: verify via web search + institutional repositories
- Conference papers: verify via Semantic Scholar venue filters when reachable; otherwise use the publisher site / CrossRef DOI record

### Step 4: Synthesize the Survey Report

Organize verified papers into a structured survey:
1. **Sub-direction clustering** — group by research sub-field
2. **Methodology families** — group by method (theory, experiment, simulation)
3. **Timeline map** — how the field evolved over time
4. **Gap identification** — which questions remain unanswered; in the broad wave this step MUST emit `literature/GAP_REPORT.md` (gap-id anchored table per §Wave Protocol) — gap statements without ≥1 verified cite key are rejected

### Step 5: Generate Citation Artifacts

For each verified paper:
1. Generate the BibTeX entry → `literature/references.bib` (cumulative across waves — targeted waves append, never fork a second bib)
2. Generate structured JSON → `literature/verified_papers.json`
3. Write the verification status → `literature/VERIFICATION_LOG.md`
4. Broad wave only: write `literature/GAP_REPORT.md` (Step 4.4); targeted waves only: append the wave entry to `literature/TARGETED_WAVE_LOG.md`

## Output Artifacts

- `literature/landscape_report.md` — structured survey report
- `literature/references.bib` — BibTeX for all verified papers (cumulative across waves)
- `literature/verified_papers.json` — structured metadata
- `literature/VERIFICATION_LOG.md` — verification status per paper
- `literature/unverified_papers.json` — papers that failed verification (with reasons)
- `literature/GAP_REPORT.md` — gap-mining report of the broad wave (gap-id + type + cited evidence; v6.0 gap chain; consumed by /idea-discovery + /novelty-check + /paper-writing Introduction)
- `literature/TARGETED_WAVE_LOG.md` — append-only log of per-idea targeted waves (idea-id → gap-id → papers added → collision pre-check; v6.0 gap chain; consumed by /novelty-check)

## Downstream Skill Invocation

- `/theory-derivation` — after the literature survey, guide derivations with the citations found
- `/paper-writing` — literature artifacts feed directly into paper writing

## Shared Contract References

- [citation-discipline](../../shared-references/citation-discipline.md) — anti-hallucination verification protocol (3 layers when available; 2-layer degraded mode disclosed per §Verification Depth)
- [discipline-context](../../shared-references/discipline-context.md) — discipline-aware search routing
- [output-manifest](../../shared-references/output-manifest.md) — artifact structure contract

## Closed-Loop Self-Check

A skill is only done when its output passes the mechanical check — not when the prose looks finished. Before reporting completion, run:

```bash
python3 scripts/gate_all.py <workspace> --only gap_gate,citation_relevance,doi_gate
```

- `PASS`/`SKIP` (phase not reached or route N/A) → proceed. `FAIL`/`BLOCKED`/`ERROR` → fix the cause and re-run; consume the printed `reason`, do not edit the verdict by hand or weaken the gate.
- `UNPROTECTED` means the gate cannot assure this workspace (kernel-only artifact); say so in the report rather than claiming a pass.
- Run `python3 scripts/gate_all.py --list` for the full gate catalogue; `sciforge gate verdicts --workspace <ws>` is the kernel-side equivalent.

