# Paper Writing — Detailed Drafting Rules, Back-Matter & Self-Review Checklist

> Progressive-disclosure reference for [`../SKILL.md`](../SKILL.md).

## 1. Template Layout & Discipline Adapter Dispatcher

On first run, copy `skills/support/paper-writing/templates/default/main.tex` and `math_commands.tex` to `paper/`. Keep the `main.tex` preamble frozen (`elsarticle [preprint,12pt]`, `elsarticle-num.bst`, theorem environments, `\input{math_commands}`, `\begin{frontmatter}`, `\input{sections/...}`, `\appendix`). Symlink `paper/references.bib` ← `literature/references.bib` and `paper/figures/` ← `figures/` (never duplicate).

### Mode & Adapter Selection
- **Section layout mode**: strictly follow [`paper-modes.md`](../../../shared-references/paper-modes.md) §2–3 using canonical `verification_type` (`theory-only` / `computational` / `theory+experiment`; ambiguous defaults to `hybrid`).
- **Discipline writing Adapter**: score `domain-signature.json` + problem text to enforce style and mandatory slots before writing each section:

| Adapter | Tone | Mandatory slots |
|---|---|---|
| **STEM** | Passive/objective, quantitatively precise (units, CIs) | `derivation_log`, `verification_evidence` |
| **Med/Bio** | Controlled-experiment framing, translational clarity | `statistical_significance`, `ethics_statement`, `data_compliance`, `limitations` |
| **Humanities/SS** | Concept-evolution & source-chain argumentation | `source_chain`, `concept_definition`, `interpretive_scope_boundary` |

## 2. Section-by-Section Authoring Rules

Follow [`discipline-writing.md`](../../../shared-references/discipline-writing.md) and [`paper-voice-contract.md`](../../../shared-references/paper-voice-contract.md):
- **Title**: descriptive, contains core technical term, ≤ 20 words.
- **Abstract**: Context → Problem → Approach → Result → Implication; self-contained (no citations, avoid unnecessary equations); opens with the method/finding as protagonist ("We introduce/present…"), targets dense quantification (corpus median 15 numbers), closes positively.
- **Introduction**: broad context → narrow problem → gap & contributions sourced verbatim from `refine-logs/FRONTIER_GAP.md` + `FRONTIER_MAP.json` (emit `[needs-frontier-positioning]` and `WARN` if absent; never improvise) → roadmap. **Negative-result discipline**: `polarity: positive` claims only in contributions/Abstract; boundaries/limits route strictly to Limitations/Discussion (primary failures belong to upstream KILL-or-PIVOT).
- **Related Work**: thematic grouping, verified `references.bib` keys only, explicit delta vs prior work.
- **Problem Formalization**: definitions, constraints, assumptions; zero pipeline IDs (`Q-id`, `INV-G1`).
- **Theory / Derivation**: equations + prose; express checks neutrally ("verified with SymPy; fixed random seed"), never via `\path{derivations/...}`.
- **Results**: neutral scientific framing (no audit jargon like `0 FATAL`, `Type I LEAKY`), error bands/CIs defined, captions describe the science (never palette/renderer/aspect) and match rendered pixels.
- **Discussion**: interpretation, regime boundaries (`WARN` items from upstream audits), comparisons, future directions.
- **Conclusion**: restate positive contributions, summarize findings, forward look.
- **References**: `\cite{}` (numeric) OR `\citep{}`/`\citet{}` (author-year) consistently; every `.bib` entry cited; auto-generated via `\bibliography{references}`.

## 3. Reproducibility & Data Availability (`paper/sections/Z_reproducibility.tex`)

Place after Conclusion and before `\bibliography{}` via `\input{sections/Z_reproducibility}`:
- **`\section*{Reproducibility}`**: software stack & versions, fixed seed, neutral verification counts, and pointer `"provided as supplementary material (see supplementary/)"` where `paper/supplementary/` holds neutral symlinks (no live `derivations/`/`experiments/`/`refine-logs/` paths or artifact JSON names).
- **`\section*{Data Availability}`**: tailored to `evidence_type` (`theory-only` / synthetic data with generator+seed / named real dataset + citation / IRB/human note slot `[data-availability-needs-human]`). Must pass `leakage_scan.py` cleanly.

## 4. Cross-Reference, Anti-Contradiction & 15-Point Self-Review

1. **Cross-Ref**: every `\cite{}` in `references.bib`, every `.bib` key cited, figures via `\cref{fig:...}`, labeled equations via `\cref{eq:...}`, zero `TODO`/`forthcoming`.
2. **S2 & Anti-Contradiction Voice**:
   - Every Abstract/Conclusion result sentence must trace to a `PASS` claim in `.sciforge/audits/CLAIMS_FROM_RESULTS.md`.
   - Failed/subset claims must be framed as regime limits, with limitation stated before qualified result; discarded iterations framed as design-space evidence beaten by the final method; established nulls framed as regime facts (`polarity: positive`).
   - Author block: use explicit submission placeholders (`\author{[Author list to be completed at submission]}`) unless human-supplied.
3. **15-Point Self-Review**:
   1. Structure matches `PAPER_PLAN.md` (`PAPER_PLAN.md` is NEVER `\input`'d into `main.tex`).
   2. Clarity and precision.
   3. Completeness of sections.
   4. Claim support integrity.
   5. Citation reality and formatting consistency.
   6. Frozen `elsarticle` template compliance.
   7. Unmixed citation style.
   8. Figure budget + embedding (`scripts/check_figure_embedding.py paper/ --min-figures <budget> --require-renderer` and `scripts/figure_style_gate.py <ws>`).
   9. Reproducibility + Data Availability present and `\input`'d before `\bibliography`.
   10. Anti-AIGC human-voice scan ([`writing-principles.md`](../../../shared-references/writing-principles.md) §0.5) recorded in `PAPER_CLAIM_AUDIT.json["aigc_scan"]`.
   11. Evaluation-fairness passthrough (`parity_check`, `all_seeds_reported`, `full_grid_reported`; `protocol_violation` excluded from main table).
   12. Negative-contribution scan clean.
   13. S2 voice audit (protagonist, quantification density, process framing, positive close) + grammar/burstiness pass.
   14. Main-text vs Appendix placement (`appendix_dump` / `overlong_manuscript` guard; body 6–9 pages target, abstract ≤250 words).
   15. Claim anchors (`\claimref{C1}` / `(C1)`) resolved in `CLAIM_ANCHORS.json`.
