"""Experience replay with vector search (S18) — stdlib embeddings, no torch.

LESSONS.json per run (contract existing since v1.4.0) now becomes QUERYABLE:
- embed: hashing-trick bag-of-words → L2-normalized dense vector (deterministic,
  stdlib, model-agnostic; if sentence-transformers is installed the kernel uses
  it automatically for real embeddings).
- index: cross-run archive directory → JSONL of {text, vec, meta, run_id}.
- query: top-k cosine — Phase 2 ideation priors and Phase 6b `avoid` exclusions
  consume real retrievable lessons, not "remember to read LESSONS.json".
"""
from __future__ import annotations

import hashlib
import json
import math
import re
from pathlib import Path

DIM = 256
_LATIN_RE = re.compile(r"[a-z0-9_]+")
_CJK_RUN_RE = re.compile(r"[\u4e00-\u9fff]+")


def _tokenize(text: str) -> list[str]:
    """Unicode-aware tokenizer: lowercase Latin/digit words + CJK unigrams & bigrams."""
    low = (text or "").lower()
    toks = _LATIN_RE.findall(low)
    for run in _CJK_RUN_RE.findall(low):
        toks.extend(run)
        for i in range(len(run) - 1):
            toks.append(run[i:i + 2])
    return toks


def _hash_vec(text: str) -> list[float]:
    """Deterministic hashing-trick embedding (md5-based; stable across processes)."""
    v = [0.0] * DIM
    for t in _tokenize(text):
        h = int(hashlib.md5(t.encode()).hexdigest()[:4], 16) % DIM
        v[h] += 1.0
    n = math.sqrt(sum(x * x for x in v)) or 1.0
    return [x / n for x in v]


_ST_MODEL = None


def embed(text: str) -> list[float]:
    global _ST_MODEL
    if _ST_MODEL is False:
        return _hash_vec(text)
    if _ST_MODEL is None:
        try:
            from sentence_transformers import SentenceTransformer  # optional upgrade
            _ST_MODEL = SentenceTransformer("all-MiniLM-L6-v2")
        except Exception:
            _ST_MODEL = False
            return _hash_vec(text)
    emb = _ST_MODEL.encode(text).tolist()
    n = math.sqrt(sum(x * x for x in emb)) or 1.0
    return [x / n for x in emb]


def cosine(a: list[float], b: list[float]) -> float:
    return sum(x * y for x, y in zip(a, b))


def build_index(archive_dir: Path, out: Path) -> int:
    """Scan sibling runs' LESSONS.json; one entry per lesson with embedding."""
    out.parent.mkdir(parents=True, exist_ok=True)
    n = 0
    with open(out, "w") as f:
        for run in sorted(Path(archive_dir).iterdir()):
            for cand in (run / "output" / "LESSONS.json", run / ".sciforge" / "verdicts" / "LESSONS.json"):
                if not cand.exists():
                    continue
                try:
                    d = json.loads(cand.read_text())
                except Exception:
                    continue
                for bucket in ("failed_experiments", "idea_rollbacks", "code_errors", "lessons", "what_worked", "verified_proofs"):
                    for item in d.get(bucket, []):
                        if isinstance(item, str):
                            text = item
                        else:
                            # v1.7.1: index the HUMAN-READABLE fields, not the
                            # raw JSON dump — artifact paths dominate the dump
                            # and drown the semantic signal (measured: top
                            # cosine 0.16 on a topic query against JSON noise).
                            keys = ("lesson", "error", "fix", "note", "reason",
                                    "avoid", "what", "why", "description", "text",
                                    "summary", "root_cause")
                            text = " | ".join(str(item[k]) for k in keys
                                              if item.get(k)) or \
                                   json.dumps(item, ensure_ascii=False)
                        if not text.strip():
                            continue
                        f.write(json.dumps({"text": text[:800], "vec": embed(text),
                                            "bucket": bucket, "run_id": d.get("run_id", run.name)}) + "\n")
                        n += 1
    return n


# ---------------------------------------------------------------------------
# Semantic layer (v1.7.2, D2): cross-run VERIFIED FACTS, not lessons.
# A lesson says "what went wrong"; a fact says "what is true about this
# world" (e.g. "on generator G the linear family ceiling is 0.645 full-split,
# measured by run X"). Facts are what make re-discovery cheap — the
# ResearchClawBench re-discovery-accuracy dimension scores exactly this.
# Source: CLAIMS_FROM_RESULTS.md polarity-positive claims + ladder fullset
# numbers, content-hashed so a fact can be traced to the run that measured it.
# ---------------------------------------------------------------------------
SEMANTIC_REL = Path("MEMORY_FACTS.jsonl")


def _fact_text(claim: dict) -> str:
    parts = [claim.get("claim", ""), claim.get("evidence", ""),
             claim.get("regime", "")]
    return " | ".join(p for p in parts if p)


def harvest_facts(ws: Path) -> list[dict]:
    """Extract verified facts from one finished run (polarity-positive claims
    + ladder fullset values), each carrying the run id and a content hash."""
    import hashlib
    ws = Path(ws)
    facts = []
    run_id = ws.name
    claims = ws / ".sciforge" / "audits" / "CLAIMS_FROM_RESULTS.md"
    if claims.exists():
        # real format: "## C1 — fidelity numerical — polarity positive (…) — to: …"
        # followed by the claim body until the next "## " header.
        text_all = claims.read_text(errors="replace")
        blocks = re.split(r"(?m)^## ", text_all)[1:]
        for blk in blocks:
            head = blk.splitlines()[0] if blk else ""
            m = re.match(r"(C\d+)", head.strip())
            if not m or "polarity positive" not in head:
                continue  # only verified positive findings become facts
            body = re.sub(r"\s+", " ", "\n".join(blk.splitlines()[1:])).strip()
            fact_text = f"{m.group(1)}: {body}"[:400]
            facts.append({"run_id": run_id, "kind": "claim",
                          "claim_id": m.group(1), "text": fact_text,
                          "hash": "sha256:" + hashlib.sha256(
                              fact_text.encode()).hexdigest()})
    ladder = ws / ".sciforge" / "audits" / "S2_LADDER.json"
    if ladder.exists():
        try:
            d = json.loads(ladder.read_text())
            fs = d.get("fullset") or {}
            text = (f"{d.get('problem_id')}: full-set baseline="
                    f"{(fs.get('baseline') or {}).get('value')} candidate="
                    f"{(fs.get('candidate') or {}).get('value')} "
                    f"gain={d.get('relative_gain_pct')}% state={d.get('critic', {}).get('state')}")
            facts.append({"run_id": run_id, "kind": "ladder", "text": text,
                          "hash": "sha256:" + hashlib.sha256(
                              text.encode()).hexdigest()})
        except Exception:
            pass
    return facts


def build_semantic_index(archive_dir: Path, out: Path) -> int:
    out.parent.mkdir(parents=True, exist_ok=True)
    n = 0
    with open(out, "w") as f:
        for run in sorted(Path(archive_dir).iterdir()):
            for fact in harvest_facts(run):
                fact["vec"] = embed(fact["text"])
                f.write(json.dumps(fact, ensure_ascii=False) + "\n")
                n += 1
    return n


def _using_dense_model() -> bool:
    """True only when SentenceTransformer is installed and usable."""
    embed("")
    return _ST_MODEL is not False and _ST_MODEL is not None


def bm25_score(
    query_tokens: list[str],
    doc_tokens: list[str],
    doc_freqs: dict[str, int],
    n_docs: int,
    avgdl: float,
    *,
    k1: float = 1.5,
    b: float = 0.75,
) -> float:
    """Pure-stdlib BM25+ similarity normalized smoothly to [0, 1)."""
    if not query_tokens or not doc_tokens or n_docs <= 0:
        return 0.0
    tf_map: dict[str, int] = {}
    for tok in doc_tokens:
        tf_map[tok] = tf_map.get(tok, 0) + 1
    dl = len(doc_tokens)
    denom_base = max(avgdl, 1.0)
    raw = 0.0
    for qt in set(query_tokens):
        tf = tf_map.get(qt, 0)
        if tf <= 0:
            continue
        df = doc_freqs.get(qt, 0)
        # Positive Lucene-style IDF works cleanly even on N=1 indexes
        idf = math.log(1.0 + (n_docs - df + 0.5) / (df + 0.5))
        norm_tf = (tf * (k1 + 1.0)) / (tf + k1 * (1.0 - b + b * (dl / denom_base)))
        raw += idf * norm_tf
    return raw / (raw + 1.0) if raw > 0 else 0.0


def bm25_rank(
    rows: list[dict],
    query_text: str,
    *,
    top_k: int = 8,
    min_sim: float = 0.12,
    k1: float = 1.5,
    b: float = 0.75,
) -> list[dict]:
    """Rank JSONL index rows with pure-stdlib Unicode BM25 (returns copies with ``sim``)."""
    q_toks = _tokenize(query_text)
    if not q_toks or not rows:
        return []
    docs_tokens = [_tokenize(str(r.get("text") or "")) for r in rows]
    n_docs = len(docs_tokens)
    avgdl = sum(len(dt) for dt in docs_tokens) / max(n_docs, 1)
    df: dict[str, int] = {}
    for dt in docs_tokens:
        for tok in set(dt):
            df[tok] = df.get(tok, 0) + 1

    scored: list[dict] = []
    for row, d_toks in zip(rows, docs_tokens):
        s = bm25_score(q_toks, d_toks, df, n_docs, avgdl, k1=k1, b=b)
        if s >= min_sim:
            item = {k2: v for k2, v in row.items() if k2 != "vec"}
            item["sim"] = round(s, 3)
            scored.append(item)
    scored.sort(key=lambda x: (-x["sim"], str(x.get("run_id", ""))))
    return scored[:top_k]


def _load_jsonl_rows(index: Path) -> list[dict]:
    rows: list[dict] = []
    for line in Path(index).read_text(encoding="utf-8", errors="replace").splitlines():
        if not line.strip():
            continue
        try:
            e = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(e, dict):
            rows.append(e)
    return rows


def query_facts(index: Path, text: str, k: int = 6,
                min_sim: float = 0.12) -> list[dict]:
    if not Path(index).exists():
        return []
    rows = _load_jsonl_rows(Path(index))
    if not rows:
        return []
    if not _using_dense_model() and all("text" in r for r in rows):
        return bm25_rank(rows, text, top_k=k, min_sim=min_sim)
    q = embed(text)
    scored = []
    for e in rows:
        s = cosine(q, e.get("vec", []))
        if s >= min_sim:
            scored.append({k2: v for k2, v in e.items() if k2 != "vec"}
                           | {"sim": round(s, 3)})
    scored.sort(key=lambda x: -x["sim"])
    return scored[:k]


def default_index_path() -> Path:
    """Cross-run lesson index location (v1.7.1 wiring): the runs archive root
    holds LESSONS.json per run; the index is built once per archive and
    consumed by phase-2 ideation priors and the sota hill-climb driver."""
    from pathlib import Path as _P
    import os as _os
    root = _P(_os.environ.get("SCIFORGE_RUNS_ARCHIVE",
                              str(_P(__file__).resolve().parents[2] / "runs")))
    return root / "LESSONS_INDEX.jsonl"


def query(index: Path, text: str, k: int = 8, min_sim: float = 0.12) -> list[dict]:
    """Top-k hit retrieval: Unicode BM25 in stdlib mode, cosine when dense encoder present."""
    if not Path(index).exists():
        return []
    rows = _load_jsonl_rows(Path(index))
    if not rows:
        return []
    if not _using_dense_model() and all("text" in r for r in rows):
        hits = bm25_rank(rows, text, top_k=k, min_sim=min_sim)
        for h in hits:
            h["vec"] = None
        return hits
    q = embed(text)
    scored = []
    for e in rows:
        s = cosine(q, e.get("vec", []))
        if s >= min_sim:
            scored.append({**e, "sim": round(s, 3), "vec": None})
    scored.sort(key=lambda x: -x["sim"])
    return scored[:k]


def _collect_flywheel_records(run: Path, seen_hashes: set[str]) -> list[dict]:
    """Collect deduplicated lesson + verified-fact flywheel records from one run."""
    records: list[dict] = []
    run_id = run.name
    for cand in (run / "output" / "LESSONS.json", run / ".sciforge" / "verdicts" / "LESSONS.json"):
        if not cand.exists():
            continue
        try:
            d = json.loads(cand.read_text())
        except Exception:
            continue
        for bucket in ("what_worked", "verified_proofs", "failed_experiments",
                       "idea_rollbacks", "code_errors", "lessons"):
            polarity = "positive" if bucket in ("what_worked", "verified_proofs") else "negative"
            for item in d.get(bucket, []):
                if isinstance(item, str):
                    summary = item.strip()
                    raw = {"text": summary}
                elif isinstance(item, dict):
                    summary = " | ".join(
                        str(item[k]) for k in ("lesson", "avoid", "fix", "error", "note", "reason", "summary")
                        if item.get(k)
                    ).strip() or json.dumps(item, ensure_ascii=False)
                    raw = item
                else:
                    continue
                if not summary:
                    continue
                h = hashlib.sha256(f"{run_id}:{bucket}:{summary}".encode()).hexdigest()
                if h in seen_hashes:
                    continue
                seen_hashes.add(h)
                records.append({
                    "schema_version": "1.0",
                    "kind": "lesson",
                    "polarity": polarity,
                    "bucket": bucket,
                    "run_id": d.get("run_id", run_id),
                    "text": summary[:800],
                    "payload": raw,
                    "hash": f"sha256:{h}",
                })
    for fact in harvest_facts(run):
        h_val = fact.get("hash", "")
        if h_val and h_val in seen_hashes:
            continue
        if h_val:
            seen_hashes.add(h_val)
        records.append({
            "schema_version": "1.0",
            "kind": fact.get("kind", "claim"),
            "polarity": "positive",
            "bucket": "verified_facts",
            "run_id": fact.get("run_id", run_id),
            "text": fact.get("text", ""),
            "payload": fact,
            "hash": h_val,
        })
    return records


def _write_flywheel_jsonl(records: list[dict], out: Path, *, runs_scanned: int) -> dict:
    out.parent.mkdir(parents=True, exist_ok=True)
    with open(out, "w", encoding="utf-8") as fh:
        for rec in records:
            fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
    pos = sum(1 for r in records if r["polarity"] == "positive")
    return {
        "runs_scanned": runs_scanned,
        "records": len(records),
        "positive": pos,
        "negative": len(records) - pos,
        "out": str(out),
    }


def export_run_flywheel(ws: Path, out: Path) -> dict:
    """Export curated flywheel records from a single run workspace."""
    ws = Path(ws)
    seen: set[str] = set()
    records = _collect_flywheel_records(ws, seen) if ws.is_dir() else []
    return _write_flywheel_jsonl(records, Path(out), runs_scanned=1 if ws.is_dir() else 0)


def export_flywheel_cases(archive_dir: Path, out: Path) -> dict:
    """Export curated flywheel preference/anti-pattern pairs from completed runs.

    Scans runs under ``archive_dir`` for ``LESSONS.json`` (`what_worked`,
    `failed_experiments`, `idea_rollbacks`, `code_errors`) plus polarity-positive
    facts from :func:`harvest_facts`, writing a deterministic JSONL dataset to
    ``out`` for offline evaluation or SFT/DPO data curation.
    """
    archive_dir = Path(archive_dir)
    records: list[dict] = []
    seen_hashes: set[str] = set()
    runs_scanned = 0
    if archive_dir.is_dir():
        for run in sorted(archive_dir.iterdir()):
            if not run.is_dir():
                continue
            runs_scanned += 1
            records.extend(_collect_flywheel_records(run, seen_hashes))
    return _write_flywheel_jsonl(records, Path(out), runs_scanned=runs_scanned)
