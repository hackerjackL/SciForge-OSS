---
name: paper-writing
description: "Compose the academic paper from research artifacts via the unified elsarticle template + 5-mode selector + a frontier-gap-consuming Introduction. Includes a pipeline-leakage scrub gate (14-class regex A-N plus the I-frontmatter sub-check, writes LEAKAGE_SCRUB.json), Reproducibility + Data Availability statements, figure-budget check in self-review. Phase 12. Invoke when research artifacts are ready to assemble the manuscript."
license: MIT
compatibility: "Any Agent Skills host; LaTeX elsarticle template + Python >= 3.10 stdlib leakage/quality gates."
allowed-tools: "Read Write Edit Grep Glob"
metadata:
  version: "1.8.1"
  type: support-skill
  role: paper-composer
---

# Paper Writing (SciForge-OSS — Unified `elsarticle` Template)

## Quick Reference

- **Purpose**: Assemble a submission-ready LaTeX manuscript (`paper/main.tex` + `paper/sections/*.tex`) from verified research artifacts using the single unified `elsarticle [preprint,12pt]` template (`elsarticle-num.bst`).
- **Inputs**: `refine-logs/FINAL_PROPOSAL.md`, `FRONTIER_GAP.md`, `FRONTIER_MAP.json`, `domain-signature.json`, `literature/{landscape_report.md,references.bib}`, `derivations/`, `.sciforge/audits/{CLAIMS_FROM_RESULTS.md,LOGIC_VERIFICATION.md,LEAKAGE_AUDIT.md}`, `figures/FIGURE_INDEX.md`.
- **Outputs**: `paper/PAPER_PLAN.md` (with frozen Q-id), `paper/main.tex`, `paper/math_commands.tex`, `paper/sections/*.tex` (incl. `Z_reproducibility.tex`), symlinked `paper/references.bib` + `paper/figures/`, optional `output/PAPER.md`.
- **Detailed Drafting, Adapter & 15-Point Self-Review**: see [`references/drafting-and-scrub.md`](references/drafting-and-scrub.md), [`paper-modes.md`](../../shared-references/paper-modes.md), [`discipline-writing.md`](../../shared-references/discipline-writing.md), and [`paper-voice-contract.md`](../../shared-references/paper-voice-contract.md).

## Use When & Job

Use after experiments, derivations, audits, and figures complete. Produce Title, Abstract, Introduction (`FRONTIER_GAP.md`-anchored), Related Work, Formalization, Theory/Method, Results, Discussion/Limitations, Conclusion, Reproducibility & Data Availability, and verified References with zero fabricated content and zero pipeline leakage.

## Configuration

| Parameter | Default | Options |
|---|---|---|
| `format` | `latex` | `latex` \| `markdown` \| `both` |
| `style` / `length` | `academic` / `standard` | `report` / `review`; `short` (4–6p) \| `standard` (8–12p) \| `long` (12–16p) |
| `language` | `english` | `english` \| `chinese` (equations + BibTeX keys stay standard) |
| `citation_style` | `numeric` | `numeric` (`\cite{}`) \| `author-year` (`\citep{}`/`\citet{}`) — never mix |
| `verification_type` | `auto` | Canonical tokens from `paper-modes.md`: `theory-only` \| `computational` \| `theory+experiment` |

## Workflow

1. **Step 0 — Domain Signature & Unified Template**: read `refine-logs/domain-signature.json` for writing style/citation format; copy `skills/support/paper-writing/templates/default/{main.tex,math_commands.tex}` into `paper/` (preamble stays frozen); symlink `paper/references.bib` and `paper/figures/`.
2. **Step 1 — Plan Structure (`paper/PAPER_PLAN.md`)**: select layout mode via [`paper-modes.md`](../../shared-references/paper-modes.md) §2–3 and discipline Adapter (STEM / Med-Bio / Humanities-SS per [`references/drafting-and-scrub.md`](references/drafting-and-scrub.md)); allocate figures per `/unified-plotting`'s figure budget (body ≥7 figures including mandatory Methods architecture diagram); keep Q-id in `PAPER_PLAN.md` only (`PAPER_PLAN.md` is NEVER `\input`'d into `main.tex`).
3. **Step 2 — Draft Sections**: follow [`discipline-writing.md`](../../shared-references/discipline-writing.md) and [`paper-voice-contract.md`](../../shared-references/paper-voice-contract.md).
   - Consume `FRONTIER_GAP.md` + `FRONTIER_MAP.json` verbatim in Introduction (emit `[needs-frontier-positioning]` + `WARN` if absent; never improvise).
   - **Negative-result discipline**: `polarity: positive` findings only in Abstract/contributions; `boundary`/`negative` claims route to Limitations/Discussion; use neutral reproducibility prose (never live internal paths).
   - Trace every Abstract/Conclusion result sentence to a `PASS` claim in `CLAIMS_FROM_RESULTS.md`; open Abstract with method/finding as protagonist; quantify inline.
4. **Step 3 — Cross-Reference Check**: verify 100% citation↔`.bib` coverage, `\cref{fig:...}`, `\cref{eq:...}`, and `\claimref{C1}`/`(C1)` anchors matching `CLAIM_ANCHORS.json`.
5. **Step 3.5 — Pipeline-Leakage Scrub Gate (MANDATORY before compile)**:
   Run `python3 scripts/leakage_scan.py <workspace> --write-verdict` (scanner version `v3.6-mech`). Any hit fails compile (`LEAKAGE_SCRUB.json`). Rewrite or delete every hit across all 14 classes (`A`–`N`) plus `I-frontmatter`:

| Class | What it catches | Required rewrite |
|-------|-----------------|------------------|
| **A** | Internal artifact paths in `\path`/`\texttt`/`\verb` (`derivations/`, `experiments/`, `methods/`, `refine-logs`, `.sciforge`, `literature/`, `src/`, `.py`, `RESULT.json`, `STATUS.json`, `DISPATCH.json`, `METHOD_REGISTRY`, `REGISTRY_HASH`, `APPROVAL_LOG`, `FRONTIER_MAP`, `BLINDSPOT_CHECK`, `SMOKE.json`, `PIPELINE_STATUS`) | Neutral reproducibility statement referencing `supplementary/` only |
| **B** | Phase / pipeline jargon (`Phase N`, `toy_stage`, `toy_gate`, `background dispatch`, `nohup`, `MCTS`, `DAG`, `evidence_type`, `verification_type`, `test_mode`, `effort:`, role switch, adversarial falsification) | Standard scientific prose ("symbolic verification", "numerical experiment") |
| **C** | Audit-skill verdicts (`Type I (LEAKY\|CLEAN\|WEAK)`, `Type IV (ESCAPE\|...)`, `INV-G#`, `0 FATAL`, `6 dimensions ... 20-category`, fidelity tokens, `assurance_contract`) | Neutral verification phrasing ("All symbolic and numerical checks pass") |
| **D** | Pipeline identifiers (`Q-XXX-###`, `problem_anchor`, `Q-id`, `domain_signature`) | Remove entirely |
| **E** | Rendering pipeline in captions (`Morandi`, `dopamine`, `viridis`, `magma colormap`, `16:9`, `render.py`, `input_data.json`, `color_palette`, `chroma`) | Scientific description only |
| **F** | Internal config / debug (`hbox_warnings`, `overfull ... pt`, `font_embedding`, `microtypesetup`, `COMPILE_REPORT`, `PAPER_PLAN`) | Remove from body; keep in sidecars |
| **G** | Draft comments carrying `Q-`, `Phase`, `verification_type`, `evidence_type`, `mode:`, `INV-` | Neutral `% section title` comments only |
| **H** | Frontmatter comments with internal tokens in `main.tex` | Neutral paper title comment only |
| **I** | Tool/brand leak (`SciForge`, `sci-forge`, `AutoFigure`, `render_figure`, `AtomCode`, `AgentRxiv`) | Remove/rewrite |
| **I-frontmatter** | Non-placeholder `\affiliation{...}` paired with `\author{...}` | Human-supplied names or explicit submission placeholders only |
| **J** | AIGC filler phrases (`delve`, `tapestry`, `It is worth noting`, `navigate the complexities`, `unlock the power`, etc.) | Concrete academic prose |
| **K** | Apology / defensive register (`apologize`, `unfortunately`, `regrettably`, `we must acknowledge`, `hopefully`, `our work suffers from limitations`) | State bounded regime facts neutrally |
| **L** | Internal machinery jargon (`RUNSTATE`, `kernel-enforced`, `promotion gate`, `engineer rounds`, `three-state critic`, `regime ledger`, `integrity monitor`, `rebuttal loop`, `calibrated panel`, `s2 ladder/ablation/audit`, `verdict file/json`) | Standard scientific methods terminology |
| **M** | Unfilled numeric template slots (`$1.1637_SD$` — decimal + uppercase subscript) | Populate from artifact or delete; verify via `pdftotext` |
| **N** | Engineering-report register & leftover notes (`in this technical report`, `experimental log`, `TODO`/`TBD`/`FIXME`, `step 1: we`, `executed the script`, `sanity check passed`) | Claim-first academic narrative prose |

6. **Step 4 & 4.5 — Emit Source + Back-Matter Statements**: write `paper/sections/*.tex` and `paper/sections/Z_reproducibility.tex` (`\section*{Reproducibility}` + `\section*{Data Availability}`, symlink `paper/supplementary/` neutrally), `\input` before `\bibliography{}`.
7. **Step 5 — Self-Review**: execute the full 15-point checklist in [`references/drafting-and-scrub.md`](references/drafting-and-scrub.md), run figure embedding/style gates + anti-AIGC scan (`PAPER_CLAIM_AUDIT.json`), and run the self-check below.

## Output Protocols

Follow [`output-protocol.md`](../../shared-references/output-protocol.md) (verdicts live in `.sciforge/verdicts/`).

## Closed-Loop Self-Check

A skill is only done when its output passes the mechanical check — not when the prose looks finished. Before reporting completion, run:

```bash
python3 scripts/gate_all.py <workspace> --only fantasy_gate,idea_viability,metric_unity,claim_witness,leakage_scan
python3 scripts/validate_verdicts.py <workspace>/.sciforge/verdicts/
```

- Verdict artifact(s) this skill must leave schema-valid: `PAPER_CLAIM_AUDIT.json`, `LEAKAGE_SCRUB.json`.
- `PASS`/`SKIP` → proceed. `FAIL`/`BLOCKED`/`ERROR` → fix the cause and re-run; do not hand-edit verdicts or weaken gates; disclose `UNPROTECTED` honestly.

## Boundaries

- Use ONLY the unified `elsarticle` template (never `revtex`/`IEEEtran`/`neurips`/`iclr`); never mix citation styles; use ONLY verified citations (`references.bib`, multi-layer verified with arXiv + CrossRef mandatory and Semantic Scholar Layer 3 disclosed per [`citation-discipline.md`](../../shared-references/citation-discipline.md)); do NOT compile PDFs here (`/paper-compile`'s job).

## See Also

- [`references/drafting-and-scrub.md`](references/drafting-and-scrub.md) — template layout, discipline adapters, section-by-section rules & 15-point checklist
- [`../../shared-references/paper-voice-contract.md`](../../shared-references/paper-voice-contract.md) — submission-grade prose & S2 corpus voice rules
- [`../paper-compile/SKILL.md`](../paper-compile/SKILL.md) — compiles LaTeX to zero-warning PDF
