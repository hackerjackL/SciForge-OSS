"""PRODUCTION_LEDGER — the cross-run record of what this installation produced.

Why this exists: the pipeline can run end to end, but "we produce papers
steadily" was unverifiable — runs/ is gitignored, so every run's evidence
evaporated and nothing accumulated. A ledger makes throughput, gate
interception and failure modes countable, which is also the macro-level
selection signal the RSI layer needs (a skill patch that raises the FAIL rate
across runs is visible here, not just inside one run).

Design rules, all learned from defects this project already paid for:

* **Rebuildable from disk, never self-reported.** Every field is derived from
  artifacts on disk (RUNSTATE, verdicts, events, the PDF bytes). A run cannot
  inflate its own record by writing a nicer summary — the same reason
  fairness_gate stopped trusting the agent's ledger.
* **Absence is recorded, not hidden.** A Mode A run driven by a host agent has
  no kernel event log; a run stopped early has no PDF. Those are recorded as
  `unverified` / missing with a reason, never as zero-cost success. The
  UNPROTECTED lesson from gate_all applies: a guarantee that did not run must
  not read as a guarantee that passed.
* **Append-only history, idempotent rebuild.** One JSON object per run per
  line in PRODUCTION_LEDGER.jsonl. Rebuilding replaces a run's row rather than
  duplicating it, so the ledger can be regenerated at any time without
  double-counting.

The RSI half of that promise is `evolution_gains` / `build_evolution_gains`
below: they read the `evolve_*.ndjson` round trails plus
`skill-extensions/*/meta.json` and emit per-round capability-gain facts
(best_score, held_out, pre-flight probe verdict, merged-vs-rolled-back
disposition), each differenced against the previous round under the repo's
own strict rule — a tie is NOT an improvement (`s2.ladder.is_improvement`).
Without them the macro-selection sentence above was aspiration: nothing in
the repository aggregated evolution runs at all.

Three anti-Goodhart counters complete the picture, because "the machinery
blocked it" is not attestable until it is counted: blocked self-approval
attempts (approvals.BLOCKED_ATTEMPTS.jsonl), the per-gate cross-run ledger
(`events.gates_by_name` -> `summarize`), and human-checkpoint turnaround
(`approvals.wait_breakdown` -> `summarize.human_wait`). All three are
absence-aware: NOT MEASURED (no kernel event log / no approvals directory)
is never reported as a measured zero.
"""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

SCHEMA_VERSION = "1.0"
LEDGER_NAME = "PRODUCTION_LEDGER.jsonl"

# RSI evolution-round aggregation (the macro selection signal).
EVOLVE_GLOB = "evolve_*.ndjson"
GAINS_NAME = "EVOLUTION_GAINS.json"
GAINS_SCHEMA_VERSION = "1.0"

# Lifecycle states a run can be in, derived from RUNSTATE plus disk evidence.
STATUS_COMPLETED = "completed"
STATUS_RUNNING = "running"
STATUS_BLOCKED = "blocked"
STATUS_UNKNOWN = "unknown"


def _read_json(p: Path):
    try:
        return json.loads(p.read_text())
    except (OSError, ValueError):
        return None


def _runstate(ws: Path) -> dict:
    d = _read_json(ws / ".sciforge" / "RUNSTATE.json")
    if not isinstance(d, dict):
        return {}
    return d.get("data") if isinstance(d.get("data"), dict) else d


def _pdf_facts(ws: Path) -> dict:
    """PDF presence, page count and content hash — the paper's physical proof."""
    pdf = ws / "paper" / "main.pdf"
    if not pdf.is_file():
        return {"present": False}
    try:
        blob = pdf.read_bytes()
    except OSError:
        return {"present": False}
    if not blob.startswith(b"%PDF"):
        # completion_gate's lesson: a file named .pdf that is not a PDF must
        # not count as a produced paper.
        return {"present": False, "reason": "not_a_pdf"}
    pages = None
    import re
    counts = re.findall(rb"/Count\s+(\d+)", blob)
    if counts:
        pages = max(int(c) for c in counts)
    return {"present": True, "bytes": len(blob), "pages": pages,
            "sha256": hashlib.sha256(blob).hexdigest()}


def _verdict_summary(ws: Path) -> dict:
    """Counts over registered verdicts, plus the readiness tier if present.

    Not every registered artifact carries a verdict: EXPERIMENT_MATRIX,
    EVALUATION_PROTOCOL, VERIFICATION_ROUTING, RUN_BUDGET, FIGURE_AUDITS and
    BLINDSPOT_CHECK are declarations/measurements. Counting them as UNKNOWN
    would make the failure statistics lie, so they are tallied separately as
    `declarative`. INVARIANT_CHECK spells its field `overall_verdict`.
    """
    vd = ws / ".sciforge" / "verdicts"
    counts: dict[str, int] = {}
    names: list[str] = []
    declarative: list[str] = []
    if vd.is_dir():
        for p in sorted(vd.glob("*.json")):
            d = _read_json(p)
            if not isinstance(d, dict):
                continue
            names.append(p.stem)
            raw = (d.get("verdict") or d.get("overall_verdict")
                   or d.get("status"))
            if raw is None:
                declarative.append(p.stem)
                continue
            v = str(raw).upper()
            counts[v] = counts.get(v, 0) + 1
    tier = None
    for cand in (vd / "SUBMISSION_READY.json",
                 ws / ".sciforge" / "audits" / "SUBMISSION_READY.json"):
        d = _read_json(cand)
        if isinstance(d, dict) and d.get("tier"):
            tier = d["tier"]
            break
    return {"counts": counts, "n": len(names), "submission_tier": tier,
            "declarative": declarative}


def _approval_attempt_facts(ws: Path) -> dict:
    """Blocked self-approval attempts (anti-Goodhart): the machinery refuses
    forgeries, this counts the refusals. Absence is not zero — see
    approvals.blocked_attempts; `present: False` means NOT MEASURED."""
    try:
        from .approvals import blocked_attempts
    except ImportError:
        try:
            from approvals import blocked_attempts  # standalone import
        except ImportError:
            return {"present": False, "reason": "approvals_module_unavailable",
                    "blocked": 0, "by_kind": {}, "last_ts": None}
    d = blocked_attempts(ws)
    return {"present": bool(d.get("present")), "reason": d.get("reason"),
            "blocked": int(d.get("blocked") or 0),
            "unverifiable": int(d.get("unverifiable") or 0),
            "backed": int(d.get("backed") or 0),
            "total_rows": int(d.get("total_rows") or 0),
            "chain": d.get("chain"),
            "by_kind": d.get("by_kind") or {},
            "last_ts": max((a.get("ts") or 0.0) for a in d.get("attempts") or [])
                       if d.get("attempts") else None}


def _wait_facts(ws: Path, events: dict | None = None) -> dict:
    """Human-checkpoint turnaround — the autonomy-boundary input (how long
    humans kept the run waiting). Absence is not zero: no kernel event log
    => `measured: False`, `human_seconds: None`.

    Open spans are frozen at the run's evidence horizon (its last event ts),
    NOT at wall-clock now: a ledger row must be a pure function of disk state
    so rebuilding the ledger tomorrow reproduces today's numbers — an
    archived run must not accumulate phantom human-wait seconds. Wall-clock
    semantics stay available via approvals.wait_breakdown for live reads.

    A broken (or unverifiable) hash chain makes the wait spans untrustworthy
    — a forged checkpoint_cleared could shorten a human's apparent
    turnaround — so the metric is NOT MEASURED there, same fail-closed rule
    as the per-gate tally, and with the SAME three-state reason word
    (`_event_trust_reason`): "no key in this process" must never be reported
    as "the chain was broken". Unkeyed logs are trusted (keyed=false is a
    level, not a break); legacy chainless logs verify ok and stay trusted.

    Every return carries `reason` (None when measured), so downstream
    indexing never depends on which branch produced the dict.
    """
    try:
        from .approvals import wait_breakdown
    except ImportError:
        try:
            from approvals import wait_breakdown  # standalone import
        except ImportError:
            return {"measured": False, "reason": "approvals_module_unavailable",
                    "human_seconds": None, "host_agent_seconds": None,
                    "checkpoints": {}, "open_human_spans": 0,
                    "open_checkpoints": {}}
    if not (events or {}).get("present"):
        return {"measured": False, "reason": "no_kernel_event_log",
                "human_seconds": None, "host_agent_seconds": None,
                "checkpoints": {}, "open_human_spans": 0, "open_checkpoints": {}}
    chain = events.get("chain")
    if not (chain and (chain.get("ok") or chain.get("legacy"))):
        return {"measured": False, "reason": _event_trust_reason(chain),
                "human_seconds": None, "host_agent_seconds": None,
                "checkpoints": {}, "open_human_spans": 0, "open_checkpoints": {}}
    horizon = events.get("last_ts")
    return wait_breakdown(ws, now=horizon)


def _event_facts(ws: Path) -> dict:
    """Kernel event-log evidence. A Mode A run legitimately has none."""
    p = ws / ".sciforge" / "events.ndjson"
    if not p.is_file():
        return {"present": False, "reason": "no_kernel_event_log"}
    kinds: dict[str, int] = {}
    gates_by_name: dict[str, dict[str, int]] = {}
    run_started: dict | None = None
    total = 0
    first_ts = last_ts = None
    try:
        with open(p, encoding="utf-8", errors="replace") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    ev = json.loads(line)
                except ValueError:
                    continue
                total += 1
                k = str(ev.get("kind") or "?")
                kinds[k] = kinds.get(k, 0) + 1
                ts = ev.get("ts")
                if isinstance(ts, (int, float)):
                    first_ts = ts if first_ts is None else min(first_ts, ts)
                    last_ts = ts if last_ts is None else max(last_ts, ts)
                if k == "run_started" and run_started is None:
                    # the FIRST run_started is the authoritative copy of the
                    # run's host/flags (same rule pipeline._run_flags uses: a
                    # later forged duplicate cannot override it)
                    pl = ev.get("payload")
                    run_started = pl if isinstance(pl, dict) else {}
                # per-gate cross-run ledger: the `gates` event carries every
                # gate result at a boundary, so "which gate is stopping what"
                # is tallied by name instead of folded into one rate. The
                # kernel nests the list under `payload` (pipeline.commit_boundary
                # emits {"results": [...]}); the top-level fallback tolerates
                # logs written by other emitters — harmless, because a log the
                # chain cannot vouch for never reaches this tally at all.
                if k == "gates":
                    pl = ev.get("payload") if isinstance(ev.get("payload"), dict) else {}
                    results = pl.get("results")
                    if results is None:
                        results = ev.get("results")
                    for r in results or []:
                        if not isinstance(r, dict):
                            continue
                        gname = str(r.get("gate") or "?")
                        st = str(r.get("status") or "?").upper()
                        bucket = gates_by_name.setdefault(gname, {})
                        bucket[st] = bucket.get(st, 0) + 1
    except OSError:
        return {"present": False, "reason": "unreadable"}
    chain = None
    try:
        import sys
        kernel = Path(__file__).resolve().parents[1]
        if str(kernel) not in sys.path:
            sys.path.insert(0, str(kernel))
        from sciforge.state import EventLog
        v = EventLog(ws).verify_chain()
        # The three keys the ledger has always carried, PLUS a passthrough of
        # any additional scalar verdict keys (e.g. an HMAC integrity level:
        # keyed / key_level / key_id) so a run's integrity level is visible in
        # this row without this code depending on those keys existing — the
        # absence of a key is never assumed, and no key is ever required.
        chain = {"ok": bool(v.get("ok")), "legacy": bool(v.get("legacy")),
                 "broken_seq": v.get("broken_seq")}
        for k, val in v.items():
            if k not in chain and isinstance(val, (bool, int, float, str)):
                chain[k] = val
    except Exception:
        chain = None
    # The per-gate tally is EVIDENCE, so it inherits the event log's trust:
    # a broken hash chain means the gate results in it are untrustworthy (the
    # same fail-closed rule approvals applies to clears), and an unverifiable
    # chain means trust was never established. Either way the tally is NOT
    # MEASURED — never "measured from data we cannot stand behind", because a
    # forged gate PASS counted as a real one is exactly the Goodhart attack
    # this ledger exists to make visible. An UNKEYED log is trusted exactly
    # like a keyed one (keyed=false is an integrity LEVEL, not a break);
    # legacy chainless logs keep verifying ok and stay trusted. The level
    # itself rides along in `chain` for the reader.
    chain_ok = bool(chain and (chain.get("ok") or chain.get("legacy")))
    out = {"present": True, "events": total,
           "boundaries_committed": kinds.get("boundary_committed", 0),
           "gates_rejected": kinds.get("gate_rejected", 0),
           "loopbacks": kinds.get("loopback", 0),
           "first_ts": first_ts, "last_ts": last_ts, "chain": chain}
    if run_started is not None:
        out["run_started"] = run_started
    if chain_ok:
        out["gates_by_name"] = gates_by_name
    else:
        out["gates_by_name_reason"] = _event_trust_reason(chain)
    return out


def _event_trust_reason(chain: dict | None) -> str:
    """Why evidence from an event log is NOT MEASURED — the causes must not
    share one word: a broken/tampered chain ("the evidence was forged or
    broken"), a keyed log this process holds no key for ("we could not read
    the evidence at all"), or a verdict that never ran. Fail-closed either
    way; only the wording changes. Loose reads throughout: the key fields
    belong to the HMAC integrity level and their absence is never assumed.
    Shared by the per-gate tally and the human-wait metric so the two can
    never disagree about the same run (they did: one said
    event_key_unavailable while the other said event_chain_broken)."""
    if chain is None:
        return "chain_unverified"
    if chain.get("log_keyed") and not chain.get("keyed"):
        return "event_key_unavailable"
    return "event_chain_broken"


def _budget_facts(ws: Path) -> dict:
    d = _read_json(ws / ".sciforge" / "verdicts" / "RUN_BUDGET.json")
    if not isinstance(d, dict):
        return {"present": False}
    return {"present": True,
            "api_cost_usd": d.get("api_cost_usd"),
            "wall_clock_seconds": d.get("wall_clock_seconds"),
            "external_wait_seconds": d.get("external_wait_seconds"),
            "pivot_count": d.get("pivot_count")}


def _derived_status(rs: dict, pdf: dict, events: dict) -> str:
    raw = str(rs.get("status") or "").lower()
    if raw == "completed":
        return STATUS_COMPLETED
    if raw in ("paused_blocked", "killed"):
        return STATUS_BLOCKED
    if raw in ("running", "paused_checkpoint", "created"):
        return STATUS_RUNNING
    # No trustworthy RUNSTATE: fall back to what the disk proves, and say so.
    if pdf.get("present") and events.get("boundaries_committed"):
        return STATUS_COMPLETED
    return STATUS_UNKNOWN


def _run_host_facts(rs: dict, events: dict) -> dict:
    """Which host drove the run, and whether that was recorded AT ALL.

    `run_started`'s payload is the authoritative copy (the same append-only
    discipline the run flags follow); the RUNSTATE snapshot is the fallback
    for runs written before the payload carried `host`. A row that records
    NEITHER reports `host: null` + `host_source: "unrecorded"` — never a
    default "manual", because "not recorded" and "recorded as manual" are
    different facts (the absence-is-not-a-value rule the metrics follow).

    Flags are deliberately event-only: the v1.7.4 self-approval defect was
    exactly a forged RUNSTATE flags snapshot, so this reader will not fall
    back to the mutable copy for them. `mode` needs no field of its own —
    `events.present` already separates a kernel-driven run (Mode B) from a
    host-driven one with no kernel event log (Mode A).
    """
    started = events.get("run_started") or {}
    host = started.get("host") or rs.get("host")
    if started.get("host"):
        host_source = "run_started_event"
    elif rs.get("host"):
        host_source = "runstate_snapshot"
    else:
        host_source = "unrecorded"
    flags = started.get("flags")
    return {"host": host, "host_source": host_source,
            "run_flags": flags if isinstance(flags, dict) else None,
            "run_flags_source": "run_started_event" if isinstance(flags, dict)
                                else "unrecorded"}


def run_record(ws: Path) -> dict:
    """One ledger row for one run, entirely derived from disk."""
    ws = Path(ws)
    rs = _runstate(ws)
    pdf = _pdf_facts(ws)
    events = _event_facts(ws)
    verdicts = _verdict_summary(ws)
    budget = _budget_facts(ws)
    approval_attempts = _approval_attempt_facts(ws)
    human_wait = _wait_facts(ws, events)
    host_facts = _run_host_facts(rs, events)
    status = _derived_status(rs, pdf, events)
    # `produced` is deliberately strict: a completed run WITH a real PDF. A
    # completed RUNSTATE alone is exactly the false-completion class that
    # completion_gate was built to catch.
    produced = status == STATUS_COMPLETED and bool(pdf.get("present"))
    unverified: list[str] = []
    if not events.get("present"):
        unverified.append("no_kernel_event_log")
    if events.get("chain") and not events["chain"]["ok"]:
        unverified.append(_event_trust_reason(events["chain"]))
    if not budget.get("present"):
        unverified.append("no_budget_record")
    if not verdicts["n"]:
        unverified.append("no_registered_verdicts")
    return {
        "schema_version": SCHEMA_VERSION,
        "run_id": rs.get("run_id") or ws.name,
        "workspace": str(ws),
        "problem_hash": rs.get("problem_hash"),
        "host": host_facts["host"],
        "host_source": host_facts["host_source"],
        "run_flags": host_facts["run_flags"],
        "run_flags_source": host_facts["run_flags_source"],
        "status": status,
        "runstate_status": rs.get("status"),
        "current_phase": rs.get("current_phase"),
        "produced_paper": produced,
        "pdf": pdf,
        "verdicts": verdicts,
        "events": events,
        "budget": budget,
        "approval_attempts": approval_attempts,
        "human_wait": human_wait,
        "unverified": unverified,
    }


def discover_runs(archive: Path) -> list[Path]:
    """Sibling directories that look like runs (have .sciforge/ or PROBLEM.md)."""
    archive = Path(archive)
    if not archive.is_dir():
        return []
    out = []
    for p in sorted(archive.iterdir()):
        if not p.is_dir() or p.name.startswith("."):
            continue
        if (p / ".sciforge").is_dir() or (p / "PROBLEM.md").is_file():
            out.append(p)
    return out


def build_ledger(archive: Path, out: Path | None = None) -> dict:
    """Rebuild the ledger from disk. Idempotent: one row per
    (run_id, workspace) — re-reading the same workspace replaces its own row.

    run_id alone is NOT a unique key: two workspaces can carry the same one
    (a copied or restored run directory), and the previous single-key map
    silently dropped one of them — last-wins by directory sort, no signal, a
    whole run's evidence gone. Colliding rows now BOTH survive, each marked
    `run_id_collision` with its siblings' workspaces, and the collision count
    is returned and summarized so it can never be silent again.
    """
    archive = Path(archive)
    out = Path(out) if out else archive / LEDGER_NAME

    def _key(rid, workspace):
        return (str(rid), str(workspace or ""))

    rows: dict[tuple[str, str], dict] = {}
    # Preserve rows for runs whose workspace has since been removed — the
    # ledger is the durable record, so deleting a workspace must not erase
    # history. Disk evidence always wins for runs still present.
    if out.is_file():
        with open(out, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    prev = json.loads(line)
                except ValueError:
                    continue
                rid = prev.get("run_id")
                if rid:
                    prev.setdefault("workspace_missing", False)
                    rows[_key(rid, prev.get("workspace"))] = prev
    for ws in discover_runs(archive):
        rec = run_record(ws)
        rec["workspace_missing"] = False
        rows[_key(rec["run_id"], rec["workspace"])] = rec
    for rid, rec in rows.items():
        if not Path(rec.get("workspace") or "").is_dir():
            rec["workspace_missing"] = True
    # collision marking: same run_id, different workspaces
    by_rid: dict[str, list[dict]] = {}
    for rec in rows.values():
        by_rid.setdefault(str(rec.get("run_id")), []).append(rec)
    collisions = 0
    for group in by_rid.values():
        if len(group) > 1:
            collisions += 1
            spaces = sorted(str(r.get("workspace")) for r in group)
            for rec in group:
                rec["run_id_collision"] = True
                rec["run_id_collision_with"] = [
                    s for s in spaces if s != str(rec.get("workspace"))]
        else:
            group[0].setdefault("run_id_collision", False)
    ordered = [rows[k] for k in sorted(rows)]
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_suffix(".jsonl.tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        for rec in ordered:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    tmp.replace(out)
    return {"ledger": str(out), "runs": len(ordered),
            "run_id_collisions": collisions, "summary": summarize(ordered)}


def summarize(rows: list[dict]) -> dict:
    """Aggregate view: throughput, gate interception, failure modes.

    These are the macro signals the RSI layer needs; per-run gates only see
    one run at a time.

    Three anti-Goodhart counters ride along, all "absence is not zero" aware
    (the usage_log lesson: an in-memory-only metric is a metric that lies
    after the process exits):

    - `blocked_self_approval`: forged-approval attempts the machinery
      detected and refused. `runs_measured` counts runs whose approvals
      directory exists (every kernel run creates one); `attempts_total: 0`
      with `runs_measured: 0` means NOT MEASURED, with `runs_measured > 0`
      it is a measured zero. The counts are COMPUTED from each run's current
      disk state (approval-log line classes + event-chain state) plus the
      moment-in-time refusals that cannot be recomputed, so they are a pure
      function of the archive — never of who happened to read a log.
      `unverifiable_lines` is the separate class the attestation must not
      launder: approval-log lines an unverifiable event chain could not
      judge — counted, never added to `attempts_total`, because "we could
      not read the evidence" is not "we stopped a forgery" (and the kernel's
      own legitimate human_skip lines live in that class whenever the chain
      is broken). `legitimate_delegations` is the third class, counted
      positively: delegations the kernel recorded and the ledger vouches for.
    - `gates_by_name`: per-gate pass/fail tallies across runs, so
      "which gate is stopping what" is answerable and a regression can be
      attributed to a gate instead of a rate. `gates_by_name_runs` is the
      coverage (runs with a kernel event log); Mode A runs contribute
      nothing and are already counted in `unverified_counts`.
    - `human_wait`: human-checkpoint turnaround in seconds — the autonomy
      -boundary input. `runs_measured` is the coverage; totals over an
      unmeasured archive stay 0.0 with `runs_measured: 0`, never a fake
      zero over runs that were never measured.
    """
    n = len(rows)
    produced = sum(1 for r in rows if r.get("produced_paper"))
    by_status: dict[str, int] = {}
    tiers: dict[str, int] = {}
    unverified: dict[str, int] = {}
    cost = 0.0
    cost_known = 0
    boundaries = rejected = loopbacks = 0
    blocked_total = 0
    blocked_runs = 0
    blocked_measured = 0
    blocked_by_kind: dict[str, int] = {}
    unverifiable_total = 0
    unverifiable_runs = 0
    backed_total = 0
    gates_by_name: dict[str, dict[str, int]] = {}
    gates_runs = 0
    human_total = 0.0
    human_measured = 0
    human_open = 0
    rid_seen: dict[str, int] = {}
    for r in rows:
        rid_seen[str(r.get("run_id"))] = rid_seen.get(str(r.get("run_id")), 0) + 1
        by_status[r.get("status", "unknown")] = by_status.get(r.get("status", "unknown"), 0) + 1
        t = (r.get("verdicts") or {}).get("submission_tier")
        if t:
            tiers[t] = tiers.get(t, 0) + 1
        for u in r.get("unverified") or []:
            unverified[u] = unverified.get(u, 0) + 1
        b = r.get("budget") or {}
        c = b.get("api_cost_usd")
        if isinstance(c, (int, float)):
            cost += float(c)
            cost_known += 1
        e = r.get("events") or {}
        boundaries += e.get("boundaries_committed") or 0
        rejected += e.get("gates_rejected") or 0
        loopbacks += e.get("loopbacks") or 0
        aa = r.get("approval_attempts") or {}
        if aa.get("present"):
            blocked_measured += 1
            k = int(aa.get("blocked") or 0)       # attested forgeries ONLY
            blocked_total += k
            if k:
                blocked_runs += 1
            uv = int(aa.get("unverifiable") or 0)
            unverifiable_total += uv
            if uv:
                unverifiable_runs += 1
            backed_total += int(aa.get("backed") or 0)
            for kind, cnt in (aa.get("by_kind") or {}).items():
                blocked_by_kind[kind] = blocked_by_kind.get(kind, 0) + int(cnt)
        gbn = e.get("gates_by_name")
        if e.get("present") and isinstance(gbn, dict):
            gates_runs += 1
            for gname, sts in gbn.items():
                bucket = gates_by_name.setdefault(gname, {})
                for st, cnt in sts.items():
                    bucket[st] = bucket.get(st, 0) + int(cnt)
        hw = r.get("human_wait") or {}
        if hw.get("measured"):
            human_measured += 1
            human_total += float(hw.get("human_seconds") or 0.0)
            human_open += int(hw.get("open_human_spans") or 0)
    rid_collisions = sum(1 for n in rid_seen.values() if n > 1)
    return {
        "runs": n,
        "papers_produced": produced,
        "production_rate": round(produced / n, 4) if n else None,
        "by_status": by_status,
        "submission_tiers": tiers,
        "unverified_counts": unverified,
        "api_cost_usd_total": round(cost, 6),
        "runs_with_cost": cost_known,
        "cost_per_paper_usd": round(cost / produced, 6) if produced and cost_known else None,
        "boundaries_committed": boundaries,
        "gates_rejected": rejected,
        "loopbacks": loopbacks,
        "gate_interception_rate": round(rejected / (boundaries + rejected), 4)
        if (boundaries + rejected) else None,
        "blocked_self_approval": {
            "attempts_total": blocked_total,        # attested forgeries ONLY
            "runs_with_attempts": blocked_runs,
            "runs_measured": blocked_measured,
            "by_kind": blocked_by_kind,             # full breakdown
            # lines the event chain could not vouch for: judged NEITHER a
            # forgery NOR a delegation, so they never inflate the attestation
            "unverifiable_lines": unverifiable_total,
            "runs_with_unverifiable": unverifiable_runs,
            # the third class, counted positively: delegations the kernel
            # itself recorded and the ledger vouches for
            "legitimate_delegations": backed_total,
        },
        "gates_by_name": gates_by_name,
        "gates_by_name_runs": gates_runs,
        "run_id_collisions": rid_collisions,
        "human_wait": {
            "seconds_total": round(human_total, 3),
            "runs_measured": human_measured,
            "open_spans": human_open,
            "avg_seconds_per_measured_run":
                round(human_total / human_measured, 3) if human_measured else None,
        },
    }


def load_ledger(path: Path) -> list[dict]:
    rows = []
    p = Path(path)
    if not p.is_file():
        return rows
    with open(p, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                try:
                    rows.append(json.loads(line))
                except ValueError:
                    continue
    return rows


# ---------------------------------------------------------------------------
# RSI evolution-round aggregation — the macro-level selection signal
# ---------------------------------------------------------------------------
# `EvolutionRun.run()` returns one round's result to its caller and writes a
# replayable NDJSON trail; nothing ever aggregated rounds ACROSS runs, so
# "a skill patch that raises the FAIL rate across runs is visible here" was
# a sentence, not a mechanism. Everything below is derived from disk only
# (trails + extension meta + the production ledger), same rule as run_record.

# Landing dispositions of an evolved patch, from skill-extensions meta.json.
_DISPOSITIONS = (
    ("ROLLED_BACK", "rolled_back"),
    ("ROLLBACK", "rolled_back"),
    ("MERGED", "merged"),
    ("BRANCH_READY", "branch_ready"),      # review branch only; master untouched
    ("PENDING_HUMAN_MERGE", "pending_human_merge"),
    ("REJECTED", "rejected"),
)

# An extension is written by the same process, immediately after its round
# finishes, so a legitimate attribution lag is milliseconds. Anything beyond
# this window is NOT guessed at: the extension stays unattributed
# (`extension_match: "none"`, counted in extensions_without_trail) rather
# than being credited to whichever round happened to be last — a late
# landing must not inflate the headline best_score. Generous versus the real
# gap (clock skew, slow filesystems); tight enough to refuse a foreign one.
EVO_EXTENSION_MAX_LAG_S = 300.0

# Final-record event kinds, honoured when the evolve engine emits one
# (preferred over heuristics; the trail today ends at `expanded`).
_FINAL_KINDS = ("run_done", "evolution_done", "result")


def _num(x):
    return float(x) if isinstance(x, (int, float)) and not isinstance(x, bool) else None


def _round_sort_key(p: Path):
    """evolve_<unix_ts>.ndjson -> (ts, path): chronological round order."""
    m = re.match(r"evolve_(\d+)", p.stem)
    return (int(m.group(1)) if m else 0, str(p))


def _read_ndjson(p: Path) -> list[dict]:
    rows: list[dict] = []
    try:
        with open(p, encoding="utf-8", errors="replace") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    d = json.loads(line)
                except ValueError:
                    continue
                if isinstance(d, dict):
                    rows.append(d)
    except OSError:
        return []
    return rows


def evolve_trajectories(ws: Path, evo_workspace: Path | None = None) -> list[Path]:
    """NDJSON trails of RSI evolution rounds, oldest first.

    Searched, in order: the workspace's own `.sciforge/`, a depth-capped walk
    under the workspace (the scratch `checkout_<ts>/.sciforge/` layout when
    the evo workspace lives inside the archive), and the external evo
    workspace (`evo_workspace`, e.g. kernel/config/evolve.json's
    /tmp/sciforge-evo) where `sciforge-kernel evolve` writes its trails today.
    """
    roots = [Path(ws)]
    if evo_workspace:
        roots.append(Path(evo_workspace))
    out: list[Path] = []
    seen: set[Path] = set()
    for root in roots:
        direct = sorted((root / ".sciforge").glob(EVOLVE_GLOB), key=_round_sort_key)
        nested: list[Path] = []
        if not direct:
            try:
                for p in root.rglob(EVOLVE_GLOB):
                    if len(p.relative_to(root).parts) <= 4:
                        nested.append(p)
            except OSError:
                nested = []
        for p in direct + sorted(nested, key=_round_sort_key):
            rp = p.resolve()
            if rp not in seen:
                seen.add(rp)
                out.append(p)
    return sorted(out, key=_round_sort_key)


def _round_facts(path: Path) -> dict:
    """Observable facts of one round from its NDJSON trail (no inference)."""
    evs = _read_ndjson(path)
    probe_ev = next((e for e in reversed(evs) if e.get("kind") == "probe"), None)
    probe = ({k: probe_ev.get(k) for k in
              ("discriminates", "headroom", "stable", "base", "corrupt", "ok")}
             if probe_ev is not None else None)
    child_scores = [_num(e.get("child_score")) for e in evs if e.get("kind") == "expanded"]
    child_scores = [s for s in child_scores if s is not None]
    guarded = 0
    for e in evs:
        if e.get("kind") == "mutation_guarded":
            r = e.get("rejected")
            guarded += len(r) if isinstance(r, list) else 0
    notes = [e for e in evs if e.get("kind") in ("mutator_selected", "mutator_summary")]
    mut = notes[-1] if notes else None
    final = next((e for e in reversed(evs) if e.get("kind") in _FINAL_KINDS), None)
    ts = [e.get("ts") for e in evs if isinstance(e.get("ts"), (int, float))]
    return {
        "round": path.stem,
        "trail": str(path),
        "started_ts": min(ts) if ts else None,
        "finished_ts": max(ts) if ts else None,
        "probe": probe,
        "probe_ok": (probe or {}).get("ok"),
        "expansions": sum(1 for e in evs if e.get("kind") == "expanded"),
        # the seed's score is never emitted as an event, so this is a LOWER
        # BOUND on the round's best_score (disclosed wherever it is used)
        "best_child_score": max(child_scores) if child_scores else None,
        "guarded_ops": guarded,
        "mutator": ({k: mut.get(k) for k in
                     ("mode", "disclosure", "degraded", "calls", "fallbacks")}
                    if mut else None),
        "final_event": ({k: final.get(k) for k in
                         ("status", "best_score", "held_out", "run_id",
                          "extension_run_id")} if final else None),
    }


def _extension_index(ws: Path) -> list[dict]:
    """skill-extensions/<run_id>/meta.json — the landing record of a winner."""
    out: list[dict] = []
    ext = Path(ws) / ".sciforge" / "skill-extensions"
    if not ext.is_dir():
        return out
    for d in sorted(ext.iterdir()):
        if not d.is_dir():
            continue
        m = _read_json(d / "meta.json")
        if not isinstance(m, dict):
            continue
        out.append({"dir": d.name, "run_id": m.get("run_id") or d.name,
                    "created_at": m.get("created_at"), "status": m.get("status"),
                    "score": _num(m.get("score")), "held_out": m.get("held_out"),
                    "mutator": m.get("mutator")})
    return out


def _disposition(status) -> str:
    s = str(status or "").upper()
    if not s:
        return "unknown"
    for needle, label in _DISPOSITIONS:
        if needle in s:  # substring: tolerate future spellings
            return label
    return "unknown"


def _match_extension(f: dict, exts: list[dict], used: set,
                     next_started) -> tuple[dict | None, str]:
    """Which extension belongs to this round, and how it was matched.

    Explicit first: the trail's own final event naming the extension run id.
    Then a time window — an extension is created right after its round
    finishes and before the next round starts, within
    EVO_EXTENSION_MAX_LAG_S of the finish (the last round has no next round
    to bound it, so the lag cap bounds it instead). That window is a
    heuristic, disclosed as `time_window` in the row (fairness's ledger_only
    lesson: a derived join must say it is derived), and an extension outside
    it is left unattributed rather than guessed at.
    """
    fe = f.get("final_event") or {}
    rid = fe.get("extension_run_id") or fe.get("run_id")
    if rid:
        for x in exts:
            if x["dir"] not in used and x["run_id"] == rid:
                return x, "explicit"
    t0 = f.get("finished_ts")
    if t0 is not None:
        best = None
        for x in exts:
            if x["dir"] in used:
                continue
            c = x.get("created_at")
            if not isinstance(c, (int, float)):
                continue
            if c < t0 - 1 or c > t0 + EVO_EXTENSION_MAX_LAG_S:
                continue          # too early (a previous round's) or far too late
            if next_started is not None and c >= next_started:
                continue          # the next round's own landing
            if best is None or c < best["created_at"]:
                best = x
        if best is not None:
            return best, "time_window"
    return None, "none"


def _gain_row(f: dict, ext: dict | None, how: str, index: int) -> dict:
    """One per-round capability-gain fact. Absences are recorded, not hidden."""
    unverified: list[str] = []
    fe = f.get("final_event") or {}
    best_score = _num(fe.get("best_score"))
    source = "final_event" if best_score is not None else None
    if best_score is None and ext is not None:
        best_score = _num(ext.get("score"))
        source = "extension_meta" if best_score is not None else None
    if best_score is None:
        best_score = f.get("best_child_score")
        if best_score is not None:
            source = "ndjson_max_child"
            unverified.append("best_score_from_trail_lower_bound")
    ho = fe.get("held_out") if fe.get("held_out") is not None else (ext or {}).get("held_out")
    held_out = held_out_score = None
    if isinstance(ho, dict):
        held_out = {k: ho.get(k) for k in ("digest", "score", "shard")}
        held_out_score = _num(ho.get("score"))
    elif isinstance(ho, (int, float)):
        held_out = ho
        held_out_score = _num(ho)
    if held_out_score is None:
        unverified.append("held_out_not_recorded")
    if f.get("probe") is None:
        unverified.append("no_probe_event")
    if ext is None:
        unverified.append("no_extension_record")
    return {
        "round": f["round"],
        "index": index,
        "trail": f["trail"],
        "started_ts": f["started_ts"],
        "finished_ts": f["finished_ts"],
        "probe_ok": f["probe_ok"],
        "probe": f["probe"],
        "expansions": f["expansions"],
        "guarded_ops": f["guarded_ops"],
        "mutator": f["mutator"],
        "best_score": best_score,
        "best_score_source": source,
        "held_out": held_out,
        "held_out_score": held_out_score,
        "disposition": _disposition((ext or {}).get("status")) if ext is not None
                       else "not_landed",
        "extension_run_id": (ext or {}).get("run_id"),
        "extension_dir": (ext or {}).get("dir"),
        "extension_match": how,
        "unverified": unverified,
    }


def evolution_rounds(ws: Path, evo_workspace: Path | None = None) -> list[dict]:
    """One fact row per RSI evolution round, oldest first, disk-derived only."""
    facts = [_round_facts(p) for p in evolve_trajectories(ws, evo_workspace)]
    facts.sort(key=lambda f: (f["started_ts"] or 0, f["round"]))
    exts = _extension_index(ws)
    used: set[str] = set()
    rows: list[dict] = []
    for i, f in enumerate(facts):
        next_started = facts[i + 1]["started_ts"] if i + 1 < len(facts) else None
        ext, how = _match_extension(f, exts, used, next_started)
        if ext is not None:
            used.add(ext["dir"])
        rows.append(_gain_row(f, ext, how, i))
    return rows


def _strictly_better(prev: float, cur: float) -> bool:
    """The repo's own rule: ties are NOT improvements (s2/ladder.py's
    `is_improvement`, ScientistTwo §3.2). Imported when reachable so the
    semantics stay pinned to that one implementation; the inline fallback
    keeps this module importable standalone."""
    try:
        from .s2.ladder import is_improvement
        return bool(is_improvement(prev, cur, "maximize"))
    except Exception:
        return cur > prev


def _find_ledger(ws: Path) -> Path | None:
    for cand in (Path(ws) / LEDGER_NAME, Path(ws) / ".sciforge" / LEDGER_NAME):
        if cand.is_file():
            return cand
    return None


def evolution_gains(ws: Path, evo_workspace: Path | None = None,
                    ledger_path: Path | None = None) -> dict:
    """Per-round capability-gain facts across RSI evolution rounds.

    Each round carries its best_score, held_out score, pre-flight probe
    verdict and final disposition (merged / branch_ready /
    pending_human_merge / rolled_back / rejected / not_landed), differenced
    against the previous round with `_strictly_better` — a tie is NOT an
    improvement. The production-ledger macro view rides along so a patch
    that moves the cross-run FAIL rate is visible next to the rounds that
    produced it. Everything is read from disk; nothing is self-reported.
    """
    ws = Path(ws)
    rounds = evolution_rounds(ws, evo_workspace)
    for i, row in enumerate(rounds):
        prev = rounds[i - 1] if i else None
        cur = row.get("best_score")
        old = (prev or {}).get("best_score")
        if prev is not None and cur is not None and old is not None:
            row["delta_vs_prev"] = {
                "prev_round": prev["round"],
                "prev_best_score": old,
                "delta": round(cur - old, 6),
                "strict_improvement": _strictly_better(old, cur),
            }
        else:
            row["delta_vs_prev"] = None
    dispositions: dict[str, int] = {}
    unverified: dict[str, int] = {}
    probe_rejections = strict = 0
    for r in rounds:
        dispositions[r["disposition"]] = dispositions.get(r["disposition"], 0) + 1
        if r["probe_ok"] is False:
            probe_rejections += 1
        d = r.get("delta_vs_prev")
        if d and d.get("strict_improvement"):
            strict += 1
        for u in r.get("unverified") or []:
            unverified[u] = unverified.get(u, 0) + 1
    lp = ledger_path or _find_ledger(ws)
    ledger_rows = load_ledger(lp) if lp else []
    matched = {r["extension_dir"] for r in rounds if r.get("extension_dir")}
    unmatched = [x for x in _extension_index(ws) if x["dir"] not in matched]
    top: list[str] = []
    if not rounds:
        top.append("no_evolution_trails")
    if not ledger_rows:
        top.append("no_production_ledger")
    if unmatched:
        top.append("extensions_without_trail")
    return {
        "schema_version": GAINS_SCHEMA_VERSION,
        "rounds": rounds,
        "unmatched_extensions": len(unmatched),
        "unverified": top,
        "summary": {
            "evolution_rounds": len(rounds),
            "probe_rejections": probe_rejections,
            "strict_improvements": strict,
            "dispositions": dispositions,
            "latest_best_score": rounds[-1]["best_score"] if rounds else None,
            "unverified_counts": unverified,
            "production_ledger": summarize(ledger_rows) if ledger_rows else None,
        },
    }


def build_evolution_gains(ws: Path, out: Path | None = None,
                          evo_workspace: Path | None = None) -> dict:
    """Compute the gains view and write it atomically to
    `.sciforge/EVOLUTION_GAINS.json` (tmp + replace, same as accrue's
    RUN_BUDGET write). Returns {"gains": path, "rounds": n, "summary": {...}}
    — the same shape as build_ledger."""
    ws = Path(ws)
    gains = evolution_gains(ws, evo_workspace)
    out = Path(out) if out else ws / ".sciforge" / GAINS_NAME
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(gains, indent=2, ensure_ascii=False))
    tmp.replace(out)
    return {"gains": str(out), "rounds": len(gains["rounds"]),
            "summary": gains["summary"]}