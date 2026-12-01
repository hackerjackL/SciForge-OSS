---
name: paper-compile
description: "Compile LaTeX (elsarticle) to submission-ready PDF with zero-warnings policy + anti-deadloop escalation + table/figure overflow checks. a pipeline-leakage scrub gate consumer (refuses to compile if LEAKAGE_SCRUB.json is missing or FAIL, as a defence-in-depth re-scan). Phase 13. Invoke after paper-writing to produce main.pdf."
license: MIT
compatibility: "Any Agent Skills host; TeXLive (pdflatex, bibtex, latexmk) and Python >= 3.10 stdlib gates."
allowed-tools: "Read Write Edit Bash Grep Glob"
metadata:
  version: "1.8.1"
  type: reference-skill
  role: latex-compiler
---

# Paper Compile: LaTeX to Submission-Ready PDF (SciForge-OSS)

## Quick Reference

- **Purpose**: compile `paper/main.tex` via the unified `elsarticle [preprint,12pt]` template (`elsarticle-num.bst`) to `paper/main.pdf` with **zero errors and zero warnings**.
- **Inputs**: `paper/main.tex`, `paper/sections/*.tex`, `literature/references.bib`, `paper/figures/`, `.sciforge/verdicts/LEAKAGE_SCRUB.json`.
- **Outputs**: `paper/main.pdf`, `paper/compile.log`, `paper/LEAKAGE_SCRUB_VERIFIED.json`, `.sciforge/verdicts/PAPER_COMPILE.json`, `COMPILE_REPORT.json`.
- **Error Diagnostics, Overflow & Float Rules**: see [`references/latex-diagnostics-and-overflow.md`](references/latex-diagnostics-and-overflow.md).

## Use When & Job

Use at Phase 13 (after `/paper-writing`). Enforce the pipeline-leakage scrub wall, compile cleanly (`latexmk -pdf -interaction=nonstopmode -halt-on-error main.tex`), fix all LaTeX warnings/overflows, verify figure embedding and page limits, and emit compile reports. No discipline/venue target switching (`short` = 4–6p, `standard` = 8–12p, `long` = 12–16p; default max 15 body pages).

## Configuration

| Knob | Default | Notes |
|---|---|---|
| `compiler` / `engine` | `latexmk` / `pdflatex` | Multi-pass (`pdflatex` + `bibtex` × 2); `xelatex` optional for CJK |
| `max_attempts` | `3` | Anti-deadloop cap per distinct warning class (Attempt 1 standard → 2 escalated → 3 `BLOCKED`) |
| `zero_warnings` | `true` | Overfull/underfull hbox, undefined refs/cites, font & float warnings are ALL non-waivable |

## Workflow

1. **Step 1 — Verify Prerequisites**: verify `pdflatex`/`latexmk`/`bibtex` (provide platform install instructions if missing) and required `paper/` files.
2. **Step 1.5 — Mandatory Pipeline-Leakage Scrub Wall (Hard Gate)**:
   - Read `.sciforge/verdicts/LEAKAGE_SCRUB.json` (or `paper/LEAKAGE_SCRUB.json`): missing → `BLOCKED` (`leakage_scrub_gate_not_run`); `status != "PASS"` → `BLOCKED` (`pipeline_leakage_not_scrubbed`).
   - Run defense-in-depth re-scan (`python3 scripts/leakage_scan.py <workspace> --write-verdict`) over `paper/main.tex`, `paper/sections/*.tex`, and `paper/math_commands.tex`; any hit blocks compile and updates `.sciforge/verdicts/LEAKAGE_SCRUB.json`.
   - When clean, write `paper/LEAKAGE_SCRUB_VERIFIED.json` (`{"verified_at":"<ISO>","re_scan_hits":0,"compile_allowed":true}`).
3. **Steps 2–4 — Compile & Anti-Deadloop Fix Loop**: run `latexmk -C && latexmk -pdf -interaction=nonstopmode -halt-on-error main.tex` → parse `compile.log` → fix errors/warnings cleanly (never disable `\pdfstringdefDisableCommands`; use `\texorpdfstring{$...$}{...}` in headings/captions) → recompile up to 3 attempts per warning class before emitting `COMPILE_REPORT.json` (`verdict: BLOCKED`).
4. **Steps 5–6.5 — Post-Compile, Overflow, Float, Embedding & Page-Limit Audits**:
   - Confirm `main.pdf > 100 KB`, zero warnings, zero `??`/`[?]`, embedded fonts (`pdffonts main.pdf`), no orphan `.tex` files, and appendix strictly after `\newpage\appendix`.
   - Check table/figure width overflow, cross-reference integrity (`fig:*`/`tab:*`), `placeins`/`float` control, no float-only or drifted pages (`pdftotext -layout`), and run:
     ```bash
     python3 scripts/check_figure_embedding.py paper/ --min-figures <budget> --require-renderer
     ```
   - Verify main-body pages (page 1 through Conclusion) ≤ chosen `length` tier cap; overrun is a **hard `FAIL`** (`page_limit_exceeded`) requiring cuts via `/paper-writing`. See [`references/latex-diagnostics-and-overflow.md`](references/latex-diagnostics-and-overflow.md).
5. **Steps 7–8 — Readiness & Output Summary**: confirm zero `[VERIFY]` markers, file size, and emit `.sciforge/verdicts/PAPER_COMPILE.json` + compilation report.

## Output Protocols

Follow [`output-protocol.md`](../../shared-references/output-protocol.md) — machine-readable verdicts live in `.sciforge/verdicts/`.

## Closed-Loop Self-Check

A skill is only done when its output passes the mechanical check — not when the prose looks finished. Before reporting completion, run:

```bash
python3 scripts/gate_all.py <workspace> --only compile_audit
python3 scripts/validate_verdicts.py <workspace>/.sciforge/verdicts/
```

- Verdict artifact(s) this skill must leave schema-valid: `PAPER_COMPILE.json`.
- `PASS`/`SKIP` (phase not reached or route N/A) → proceed. `FAIL`/`BLOCKED`/`ERROR` → fix the cause and re-run; consume the printed `reason`, do not edit the verdict by hand or weaken the gate.
- `UNPROTECTED` means the gate cannot assure this workspace (kernel-only artifact); say so in the report rather than claiming a pass.
- Run `python3 scripts/gate_all.py --list` for the full gate catalogue; `sciforge gate verdicts --workspace <ws>` is the kernel-side equivalent.

## Boundaries

- Never delete source files, suppress warnings instead of fixing them, bypass `LEAKAGE_SCRUB`, embed raster figures instead of vector PDFs, or retry past attempt 3 on the same warning class.

## See Also

- [`references/latex-diagnostics-and-overflow.md`](references/latex-diagnostics-and-overflow.md) — full diagnostic fixes, float/overflow rules & escalation ladder
- [`../../shared-references/color-themes.md`](../../shared-references/color-themes.md) & [`../../shared-references/venue-profiles.md`](../../shared-references/venue-profiles.md)
