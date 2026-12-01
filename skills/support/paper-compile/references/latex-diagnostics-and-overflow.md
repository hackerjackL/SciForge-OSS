# Paper Compile — Error Diagnostics, Float/Overflow Checks & Escalation

> Progressive-disclosure reference for [`../SKILL.md`](../SKILL.md).

## 1. LaTeX Error Diagnosis & Auto-Fix Table

Run `latexmk -C && latexmk -pdf -interaction=nonstopmode -halt-on-error main.tex` (log → `compile.log`). Fix every error and warning:

| Failure / Warning | Cause & Mandatory Fix |
|---|---|
| Missing `.sty` | Install via `tlmgr` or drop unused `\usepackage` |
| Undefined ref / duplicate label | Ensure unique `\label{fig:...}` / `\label{tab:...}` |
| Missing figure / `[VERIFY]` | Embed `.pdf` path (`\includegraphics`) and resolve all `[VERIFY]` markers |
| Citation undefined | Add verified `.bib` entry (arXiv+CrossRef mandatory; S2 disclosed) or fix key |
| Overfull `\hbox` | Rephrase, split equation, wrap long tokens, or shrink figure to `\dimexpr\linewidth-5pt` (NEVER suppress) |
| Underfull `\hbox` | Rephrase or scope `\raggedright` locally |
| BibTeX syntax | Fix missing comma, unmatched braces, or unescaped `&`/`%` |
| `Token not allowed in a PDF string (math shift)` | Wrap math inside headings/captions with `\texorpdfstring{$L=10$}{L=10}` — NEVER alter preamble hyperref macros |
| `\crefname` undefined | Place `\crefname{assumption}{Assumption}{Assumptions}` after `\newtheorem{assumption}` |

If stuck after 2 attempts, consult an independent reviewer context on `main.tex` + `compile.log`.

## 2. Post-Compilation, Overflow, Float & Embedding Checks

1. **Sanity**: `paper/main.pdf` > 100 KB, zero warnings in `compile.log`, zero `??`/`[?]` in PDF text, all fonts embedded (`pdffonts main.pdf`), appendix strictly after `\newpage\appendix`, no orphan `.tex` files in `sections/`.
2. **Table & Figure Overflow**:
   - Tables (`tabular`/`tabularx`/`longtable`) must fit `\textwidth` (or use `\resizebox`); figures must declare width ≤ `\textwidth` (`WARN` if missing, `FAIL` if > `\textwidth`).
   - All `fig:*` and `tab:*` labels must be referenced via `\ref`/`\cref`.
3. **Float Placement & Blank-Space Check**:
   - `\usepackage[section]{placeins}` + `\usepackage{float}` + `floatpagefraction` must exist (`FAIL` `float_control_missing` if absent).
   - `compile.log` must have no `float too large`/`too many floats` (`FAIL` — split/shrink tall figures).
   - Check `pdftotext -layout` page alignment (`WARN` if figure drifts > 1 page from first `\cref` or a body page is float-only).
4. **Mechanical Figure-Embedding Gate**:
   ```bash
   python3 scripts/check_figure_embedding.py paper/ --min-figures <budget> --require-renderer
   ```
   Exit 2 → `FAIL` (`figures_not_embedded` or `figures_not_renderer_produced`); embed via `\input{figures/<id>/latex_include.tex}`.
5. **Hard Body Page-Limit Check**: count main body from page 1 through end of Conclusion (excluding References & Appendix). Exceeding `length` tier cap (`short` ≤ 6 / `standard` ≤ 12 / `long` ≤ 16; default max `15`) is a **hard `FAIL`** (`reason_code: page_limit_exceeded`) requiring real cuts via `/paper-writing`.

## 3. Anti-Deadloop 3-Attempt Escalation Ladder (Per Warning Type)

- **Attempt 1**: standard fix for that warning class.
- **Attempt 2**: escalated alternative fix (local `\sloppy`, figure resize, section split, re-fetch BibTeX).
- **Attempt 3 (`BLOCKED`)**: write `COMPILE_REPORT.json` (`verdict: BLOCKED`, `reason_code: unresolved_warning_<type>`, `attempts: 3`) and surface to the human user. Never retry round 4 silently; the 3-attempt cap applies per distinct warning class.
