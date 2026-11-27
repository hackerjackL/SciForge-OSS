"""Per-call provider usage must outlive the process.

The providers module docstring promises durable per-call accounting; the old
`usage_log` was a process-local list, so every per-call fact (tokens,
latency, retries, backend, model, role) evaporated at exit and only a USD
total survived in RUN_BUDGET. These tests pin the
`.sciforge/USAGE_LOG.jsonl` contract:

* every call — success AND failure — appends exactly one row;
* the rows are readable after a real process restart (new interpreter);
* the kernel's construction sites pass the workspace (the gap is closed on
  the production path, not just in the library);
* a broken disk never kills the LLM call, but is never silent either.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "kernel"))

from sciforge import providers  # noqa: E402

# A model name unique to this file: the limiter singleton is process-global
# and another suite cools down keys on 429; sharing a name would import that
# cooldown into these tests.
_MODEL = "usage-probe-model"
_CFG = {"backends": {"anthropic": {"base_url": "http://x", "api_key_env": ""}},
        "roles": {"grading": {"backend": "anthropic", "model": _MODEL}},
        "pricing_usd_per_mtok": {_MODEL: {"input": 2.0, "output": 4.0}}}


def _prov(ws=None):
    return providers.Providers(config=_CFG, workspace=ws)


def _stub_call(prov, monkeypatch, *, usage=None, exc=None):
    """Replace the network call; return a fixed usage dict or raise."""
    def _call(*a, **k):
        if exc is not None:
            raise exc
        return "ok-text", dict(usage or {"input_tokens": 11, "output_tokens": 5,
                                         "cached_tokens": 3, "_latency": 0.25})
    monkeypatch.setattr(prov, "_raw_call", _call)


# ---------------------------------------------------------------------------
# the row itself
# ---------------------------------------------------------------------------
def test_successful_call_appends_one_usage_row(tmp_path, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key-not-real")
    prov = _prov(tmp_path)
    _stub_call(prov, monkeypatch)
    text, rec = prov.complete("grading", "s", "p")
    assert text == "ok-text"
    p = tmp_path / ".sciforge" / providers.USAGE_LOG_NAME
    assert p.is_file()
    rows = providers.load_usage(tmp_path)
    assert len(rows) == 1
    row = rows[0]
    assert row["role"] == "grading"
    assert row["backend"] == "anthropic"
    assert row["model"] == _MODEL
    assert (row["input_tokens"], row["output_tokens"], row["cached_tokens"]) == (11, 5, 3)
    assert row["ok"] is True and row["retries"] == 0
    assert row["cost_usd"] == rec.cost_usd          # (11*2 + 5*4 + 3*0.2)/1e6
    assert row["latency_s"] == 0.25
    assert prov.total_cost == rec.cost_usd


def test_failed_call_is_persisted_too(tmp_path, monkeypatch):
    """A failed call is budget spent (retries, latency); it must be countable,
    not silently absent from the ledger."""
    import urllib.error
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key-not-real")
    prov = _prov(tmp_path)
    _stub_call(prov, monkeypatch,
               exc=urllib.error.HTTPError("http://x/v1/messages", 500, "boom", {}, None))
    with pytest.raises(providers.ProviderError):
        prov.complete("grading", "s", "p", retries=0)
    rows = providers.load_usage(tmp_path)
    assert len(rows) == 1
    assert rows[0]["ok"] is False
    assert rows[0]["retries"] == 0
    assert rows[0]["input_tokens"] == 0


# ---------------------------------------------------------------------------
# restart survival — the actual gap
# ---------------------------------------------------------------------------
def test_usage_survives_a_real_process_restart(tmp_path):
    """A fresh interpreter (not just a fresh object) reads the rows back."""
    code = (
        "import sys; sys.path.insert(0, %r)\n"
        "from sciforge import providers\n"
        "p = providers.Providers(config=%r, workspace=%r)\n"
        "p._raw_call = lambda *a, **k: ('hi', {'input_tokens': 7, 'output_tokens': 2,"
        " 'cached_tokens': 0, '_latency': 0.1})\n"
        "p.complete('grading', 's', 'p')\n"
        % (str(REPO / "kernel"), _CFG, str(tmp_path))
    )
    env = {**os.environ, "ANTHROPIC_API_KEY": "test-key-not-real",
           "PYTHONDONTWRITEBYTECODE": "1"}
    r = subprocess.run([sys.executable, "-c", code], capture_output=True,
                       text=True, env=env, timeout=120)
    assert r.returncode == 0, r.stderr
    rows = providers.load_usage(tmp_path)
    assert len(rows) == 1 and rows[0]["input_tokens"] == 7
    s = providers.usage_summary(rows)
    assert s["total"]["calls"] == 1
    assert s["total"]["input_tokens"] == 7
    assert s["by_role"]["grading"]["calls"] == 1
    assert f"anthropic/{_MODEL}" in s["by_model"]


def test_rows_accumulate_across_calls_and_restarts(tmp_path, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key-not-real")
    prov = _prov(tmp_path)
    _stub_call(prov, monkeypatch, usage={"input_tokens": 4, "output_tokens": 1,
                                         "cached_tokens": 0, "_latency": 0.2})
    prov.complete("grading", "s", "p")
    prov.complete("grading", "s", "p")
    # a "restarted" instance over the same workspace sees all history
    again = _prov(tmp_path)
    rows = providers.load_usage(again.workspace)
    assert len(rows) == 2
    s = providers.usage_summary(rows)
    assert s["total"]["input_tokens"] == 8
    assert s["total"]["calls"] == 2


def test_torn_tail_line_is_skipped_not_fatal(tmp_path):
    p = tmp_path / ".sciforge" / providers.USAGE_LOG_NAME
    p.parent.mkdir(parents=True)
    good = json.dumps({"role": "grading", "input_tokens": 1, "ok": True})
    p.write_text(good + "\n" + '{"role": "grading", "input_tok', encoding="utf-8")
    rows = providers.load_usage(tmp_path)
    assert len(rows) == 1 and rows[0]["role"] == "grading"


def test_missing_log_reads_back_empty(tmp_path):
    assert providers.load_usage(tmp_path) == []


# ---------------------------------------------------------------------------
# durability is honest about its own failures
# ---------------------------------------------------------------------------
def test_persist_failure_never_kills_the_call_but_is_counted(tmp_path, monkeypatch,
                                                             capsys):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key-not-real")
    (tmp_path / ".sciforge").mkdir()
    # make the log path unwritable: a directory where the JSONL file belongs
    (tmp_path / ".sciforge" / providers.USAGE_LOG_NAME).mkdir()
    prov = _prov(tmp_path)
    _stub_call(prov, monkeypatch)
    text, rec = prov.complete("grading", "s", "p")     # must still succeed
    assert text == "ok-text"
    assert len(prov.usage_log) == 1                   # in-memory record intact
    assert prov.persist_failures == 1
    assert "usage persist failed" in capsys.readouterr().err  # and never silent


def test_no_workspace_means_no_disk_writes(tmp_path, monkeypatch):
    """Backward compatibility: Providers() without a workspace behaves exactly
    as before (in-memory only) and writes nothing anywhere."""
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key-not-real")
    monkeypatch.chdir(tmp_path)
    prov = _prov(None)
    assert prov.workspace is None
    _stub_call(prov, monkeypatch)
    prov.complete("grading", "s", "p")
    assert len(prov.usage_log) == 1
    assert prov.persist_failures == 0
    assert list(tmp_path.rglob(providers.USAGE_LOG_NAME)) == []


# ---------------------------------------------------------------------------
# the gap must be closed on the kernel's construction path, not just in here
# ---------------------------------------------------------------------------
def test_kernel_providers_are_workspace_bound(tmp_path):
    from sciforge.pipeline import Kernel
    # a stub graph: PhaseGraph() reads phasegraph.json, which another work
    # stream may be editing concurrently — this test must not depend on it
    k = Kernel(tmp_path, graph=SimpleNamespace(phases={}, order=[]))
    assert k.providers().workspace == tmp_path


def test_integrity_monitor_gate_passes_the_workspace(tmp_path, monkeypatch):
    from sciforge import gates
    seen = {}

    class _Recorder:
        def __init__(self, *a, **kw):
            seen.update(kw)

    monkeypatch.setattr("sciforge.providers.Providers", _Recorder)
    monkeypatch.setattr("sciforge.s2.monitor.evaluate",
                        lambda ws, providers=None: ("SKIP", {}))
    r = gates.check(tmp_path, {"check": "command", "cmd": "integrity_monitor"}, "6b")
    assert r["status"] == "SKIP"
    assert seen.get("workspace") == tmp_path


# ---------------------------------------------------------------------------
# the summary surface
# ---------------------------------------------------------------------------
def test_usage_summary_groups_by_role_and_model():
    rows = [
        {"role": "grading", "backend": "a", "model": "m1", "input_tokens": 10,
         "output_tokens": 2, "cached_tokens": 5, "cost_usd": 0.001,
         "latency_s": 1.5, "retries": 1, "ok": True},
        {"role": "review", "backend": "b", "model": "m2", "input_tokens": 20,
         "output_tokens": 4, "cached_tokens": 0, "cost_usd": 0.002,
         "latency_s": 2.5, "retries": 0, "ok": False},
    ]
    s = providers.usage_summary(rows)
    t = s["total"]
    assert t["calls"] == 2 and t["failures"] == 1 and t["retries"] == 1
    assert t["input_tokens"] == 30 and t["output_tokens"] == 6
    assert t["cost_usd"] == 0.003 and t["latency_s"] == 4.0
    assert s["by_role"]["grading"]["cost_usd"] == 0.001
    assert s["by_role"]["review"]["failures"] == 1
    assert s["by_model"]["b/m2"]["input_tokens"] == 20


def test_usage_summary_tolerates_junk_rows():
    s = providers.usage_summary([{"role": None}, {}, {"cost_usd": "x"}])
    assert s["total"]["calls"] == 3
    assert s["total"]["cost_usd"] == 0.0
