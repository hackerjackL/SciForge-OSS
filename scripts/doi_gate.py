#!/usr/bin/env python3
"""Strict-DOI gate (v1.7.1, user mandate): every reference must carry a DOI
that resolves to a retrievable BibTeX record.

Why strict: the three-layer citation check (arXiv/CrossRef/S2) tolerates
"at least one layer", which let preprint-only and DOI-less entries survive
into manuscripts. The user's bar is higher and simpler: **if a work has a
DOI, the paper must cite the DOI and the DOI must resolve**; entries whose
DOI does not resolve are DROPPED (with disclosure in VERIFICATION_LOG), never
kept on the author's word. Classical books/chapters without any DOI are the
single documented exception (recorded as `no_doi_classical`), because forcing
a fake DOI would be fabrication.

Checks (against <ws>/literature/references.bib):
  1. every @entry has a `doi` field (exception: classical books/chapters may
     declare `no_doi_classical = {yes}` — anything else missing a DOI = FAIL)
  2. every DOI resolves via CrossRef content negotiation
     (https://doi.org/<doi> with Accept: application/x-bibtex) and returns a
     non-empty BibTeX record; network failures are RETRIED once then
     recorded as `unverifiable` (FAIL only when the entry is used in-text)
  3. the resolved record's title agrees with the bib title (normalized
     token-overlap >= 0.8) — a resolving DOI for the WRONG paper is the
     classic citation-hallucination surface

Usage: python3 scripts/doi_gate.py <workspace> [--offline]
Exit 0 = PASS/SKIP (no bib yet), 2 = FAIL.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import time
import urllib.request
from pathlib import Path

ENTRY_RE = re.compile(r"@(\w+)\s*\{\s*([^,]+),", re.I)
FIELD_NAME_RE = re.compile(r"([A-Za-z][A-Za-z0-9_-]*)\s*=\s*")
DOI_SYNTAX_RE = re.compile(r"^10\.\d{4,9}/\S+$")
SKIP_ENTRY_KINDS = {"comment", "string", "preamble"}
CLASSICAL_TYPES = {"book", "inbook", "incollection", "phdthesis", "techreport"}
# Venues that mint no DOI but publish retrievable BibTeX (the user mandate is
# "DOI that resolves to bibtex"; where no DOI exists by venue policy, the
# official bibtex source URL + an explicit declaration is the honest path —
# inventing a DOI would be fabrication). arXiv is NOT exempt: it mints
# 10.48550/arXiv.* DOIs, so an arXiv entry without a DOI is a defect.
NO_DOI_VENUE_RE = re.compile(r"(jmlr\.org|proceedings\.mlr\.press|/pmlr/|mlr\.press)", re.I)


def _parse_bib_fields(body: str) -> dict[str, str]:
    """Brace-depth aware BibTeX field parser (handles nested braces like {{BCa}})."""
    fields: dict[str, str] = {}
    pos, n = 0, len(body)
    while pos < n:
        m = FIELD_NAME_RE.search(body, pos)
        if not m:
            break
        key = m.group(1).lower()
        i = m.end()
        if i >= n:
            break
        ch = body[i]
        if ch == "{":
            depth, i = 1, i + 1
            start = i
            while i < n and depth > 0:
                if body[i] == "{":
                    depth += 1
                elif body[i] == "}":
                    depth -= 1
                i += 1
            val = body[start:i - 1 if depth == 0 else i]
        elif ch == '"':
            i += 1
            start = i
            depth = 0
            while i < n:
                if body[i] == "{":
                    depth += 1
                elif body[i] == "}" and depth > 0:
                    depth -= 1
                elif body[i] == '"' and depth == 0 and (i == start or body[i - 1] != "\\"):
                    break
                i += 1
            val = body[start:i]
            if i < n and body[i] == '"':
                i += 1
        else:
            start = i
            while i < n and body[i] not in ",}\r\n":
                i += 1
            val = body[start:i].strip()
        fields[key] = val.strip()
        pos = i
    return fields


def parse_bib(text: str) -> list[dict]:
    entries = []
    for m in ENTRY_RE.finditer(text):
        kind, key = m.group(1).lower(), m.group(2).strip()
        if kind in SKIP_ENTRY_KINDS:
            continue
        start = m.end()
        depth, i = 1, start
        while i < len(text) and depth:
            if text[i] == "{":
                depth += 1
            elif text[i] == "}":
                depth -= 1
            i += 1
        body = text[start:i - 1 if depth == 0 else i]
        fields = _parse_bib_fields(body)
        entries.append({"kind": kind, "key": key, **fields})
    return entries


def _norm_title(t: str) -> set[str]:
    return {w for w in re.sub(r"[^a-z0-9 ]", " ", t.lower()).split() if len(w) > 2}


USE_CACHE = True


def _litcache_mod():
    kernel_dir = str(Path(__file__).resolve().parent.parent / "kernel")
    if kernel_dir not in sys.path:
        sys.path.insert(0, kernel_dir)
    from sciforge import litcache  # noqa: PLC0415
    return litcache


def resolve_doi(doi: str, timeout: int = 20) -> str | None:
    """CrossRef content negotiation -> BibTeX text (with local SQLite litcache), or None."""
    if USE_CACHE:
        try:
            lc = _litcache_mod()
            hit = lc.lookup(doi, kind="doi")
            if hit and hit.get("status") == "verified":
                bib = (hit.get("payload") or {}).get("bibtex")
                if isinstance(bib, str) and "@" in bib:
                    return bib
        except Exception:
            pass
    url = f"https://doi.org/{doi}"
    for attempt in (0, 1):
        try:
            req = urllib.request.Request(url, headers={"Accept": "application/x-bibtex",
                                                       "User-Agent": "sciforge-doi-gate/1.7"})
            with urllib.request.urlopen(req, timeout=timeout) as r:
                text = r.read().decode("utf-8", "replace")
            if USE_CACHE and "@" in text:
                try:
                    _litcache_mod().put(doi, True, {"bibtex": text}, kind="doi")
                except Exception:
                    pass
            return text
        except Exception:
            if attempt:
                return None
            time.sleep(2)
    return None


def check(ws: Path, offline: bool = False) -> tuple[list[str], dict]:
    bib = Path(ws) / "literature" / "references.bib"
    if not bib.exists():
        return [], {"status": "SKIP", "note": "no references.bib yet"}
    entries = parse_bib(bib.read_text(errors="replace"))
    if not entries:
        return [], {"status": "SKIP", "note": "empty bibliography"}
    problems, stats = [], {"entries": len(entries), "with_doi": 0,
                           "resolved": 0, "title_mismatch": 0,
                           "classical_no_doi": 0, "unverifiable": 0}
    for e in entries:
        doi = (e.get("doi") or "").strip()
        if not doi:
            if e["kind"] in CLASSICAL_TYPES and e.get("no_doi_classical", "").lower() in ("yes", "true"):
                stats["classical_no_doi"] += 1
                continue
            url = (e.get("url") or "").strip()
            if url and NO_DOI_VENUE_RE.search(url):
                # venue mints no DOI (JMLR/PMLR): official bibtex-source URL
                # + explicit declaration is the honest substitute
                stats["classical_no_doi"] += 1
                continue
            problems.append(f"{e['key']}: missing DOI (add it; declare "
                            f"no_doi_classical=yes for a DOI-less classical book, "
                            f"or keep the official jmlr/pmlr url for DOI-free venues)")
            continue
        doi_clean = re.sub(r"^https?://(?:dx\.)?doi\.org/", "", doi, flags=re.I)
        if not DOI_SYNTAX_RE.match(doi_clean):
            problems.append(f"{e['key']}: invalid DOI syntax {doi!r} (must match 10.<registrant>/<suffix>)")
            continue
        stats["with_doi"] += 1
        if offline:
            continue
        rec = resolve_doi(doi_clean)
        if rec is None or "@" not in rec:
            stats["unverifiable"] += 1
            problems.append(f"{e['key']}: DOI {doi} does not resolve to a BibTeX "
                            f"record (drop the entry or fix the DOI — a DOI that "
                            f"cannot be retrieved is not a citation)")
            continue
        parsed_rec = parse_bib(rec)
        rec_title = (parsed_rec[0].get("title") if parsed_rec else None)
        if not rec_title:
            m = re.search(r"title\s*=\s*[\{\"]([^\}\"]+)", rec, re.I)
            rec_title = m.group(1) if m else None
        if not parsed_rec and not rec_title:
            stats["unverifiable"] += 1
            problems.append(f"{e['key']}: DOI {doi} returned non-BibTeX content")
            continue
        stats["resolved"] += 1
        if rec_title and e.get("title"):
            a, b = _norm_title(rec_title), _norm_title(e["title"])
            if a and b:
                overlap = len(a & b) / max(1, min(len(a), len(b)))
                if overlap < 0.8:
                    stats["title_mismatch"] += 1
                    problems.append(f"{e['key']}: DOI resolves but title disagrees "
                                    f"(overlap {overlap:.2f}) — wrong paper?")
    return problems, {"status": "FAIL" if problems else "PASS", **stats}


def self_test() -> int:
    """Offline negative-control self-test: 1 valid PASS + 2 distinct FAIL cases."""
    import tempfile
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        ws_ok = root / "ok"
        (ws_ok / "literature").mkdir(parents=True)
        (ws_ok / "literature" / "references.bib").write_text(
            "@article{a2024, title={Valid}, doi={10.1000/xyz123}}\n"
        )
        probs_ok, st_ok = check(ws_ok, offline=True)

        ws_missing = root / "missing_doi"
        (ws_missing / "literature").mkdir(parents=True)
        (ws_missing / "literature" / "references.bib").write_text(
            "@article{b2024, title={Missing DOI}}\n"
        )
        probs_m, st_m = check(ws_missing, offline=True)

        ws_bad = root / "bad_doi"
        (ws_bad / "literature").mkdir(parents=True)
        (ws_bad / "literature" / "references.bib").write_text(
            "@article{c2024, title={Bad Syntax}, doi={not-a-doi}}\n"
        )
        probs_b, st_b = check(ws_bad, offline=True)

    ok = (st_ok["status"] == "PASS" and not probs_ok
          and st_m["status"] == "FAIL" and len(probs_m) >= 1
          and st_b["status"] == "FAIL" and len(probs_b) >= 1)
    print(json.dumps({"ok": ok, "pass": st_ok["status"],
                      "fail_missing": st_m["status"], "fail_syntax": st_b["status"]}))
    return 0 if ok else 1


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("workspace", nargs="?", type=Path)
    ap.add_argument("--offline", action="store_true",
                    help="structure-only (DOI presence), no network resolution")
    ap.add_argument("--no-cache", action="store_true",
                    help="bypass local SQLite verified-reference cache")
    ap.add_argument("--write-verdict", action="store_true")
    ap.add_argument("--self-test", action="store_true")
    args = ap.parse_args()
    if args.self_test:
        return self_test()
    if args.workspace is None:
        ap.error("workspace is required unless --self-test is set")
    global USE_CACHE
    prev_cache = USE_CACHE
    if args.no_cache:
        USE_CACHE = False
    try:
        problems, stats = check(args.workspace, offline=args.offline)
    finally:
        USE_CACHE = prev_cache
    if args.write_verdict:
        vd = Path(args.workspace) / ".sciforge" / "verdicts"
        vd.mkdir(parents=True, exist_ok=True)
        (vd / "DOI_GATE.json").write_text(json.dumps(
            {"schema_version": "1.0", "status": stats["status"],
             "problems": problems[:20], **{k: v for k, v in stats.items()
                                           if k != "status"}}, indent=2))
    if stats["status"] == "SKIP":
        print(f"doi_gate SKIP: {stats.get('note')}")
        return 0
    if problems:
        print(f"doi_gate FAIL ({len(problems)}):")
        for p in problems[:15]:
            print(f"  - {p}")
        return 2
    print(f"doi_gate PASS: {stats['with_doi']}/{stats['entries']} DOIs, "
          f"{stats['resolved']} resolved, {stats['classical_no_doi']} classical no-DOI")
    return 0


if __name__ == "__main__":
    sys.exit(main())
