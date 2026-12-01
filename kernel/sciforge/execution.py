"""Experiment execution layer (S06/S07/S10).

- Worker pool with per-seed jobs and STATUS.json aggregation (AI-Scientist v2 lesson).
- Background dispatch: nohup + STATUS.json polling per the contract; kernel owns
  the queue so >60s experiments never block the foreground (v1.5.0 rule, now code).
- Sandbox policy: macOS `sandbox-exec` (Seatbelt), Linux `bwrap` (bubblewrap) when
  available; deny network + workspace-rooted writes for agent-authored scripts by
  default, allow-list overrides recorded in events (ScienceDiscovery sandbox lesson).
- Device scheduling: wraps scripts/detect_device.py, persists DEVICE profile,
  planner maps backend by domain+machine (GPU/NPU/CPU/MPS), never hardcodes cuda.

Pre-dispatch security scan (S04) is mandatory here: every agent-authored script
passes scripts/security_scan.py before it may run anywhere.
"""
from __future__ import annotations

import json
import os
import platform
import shutil
import signal
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

RE_SENSITIVE_HOME_DIRS = (".ssh", ".aws", ".config", ".claude", ".gemini")

REPO_ROOT = Path(__file__).resolve().parents[2]
from .gates import security_scan_script  # noqa: E402


# ---------------- sandbox policy (S07) ----------------
def _sensitive_home_dirs(ws: Path) -> list[Path]:
    """Sensitive user home directories that agent scripts must never read."""
    home = Path.home().resolve()
    ws_res = ws.resolve()
    out: list[Path] = []
    for name in RE_SENSITIVE_HOME_DIRS:
        sub = (home / name).resolve()
        if sub.exists() and sub != ws_res and not ws_res.is_relative_to(sub):
            out.append(sub)
    return out


def sandbox_cmd(workspace: Path, net: bool = False, *, isolate_home: bool = True) -> list[str] | None:
    """Return a sandbox wrapper prefix, or None if no sandbox available (then WARN)."""
    sysname = platform.system()
    ws = str(workspace.resolve())
    if sysname == "Darwin":
        if not shutil.which("sandbox-exec"):
            return None
        # `(allow signal *)` is rejected outright on macOS 27 (Seatbelt parses
        # the wildcard as an invalid subpath and exits `illegal argument`), and
        # without `process-exec` the sandboxed interpreter cannot even be
        # exec'd. Both were measured on Darwin 27.0.1.
        # `sysctl-read` is required for `os.uname()`, which numpy calls at
        # import time.
        deny_reads = ""
        if isolate_home:
            sens = _sensitive_home_dirs(workspace)
            if sens:
                subpaths = "".join(f'(subpath "{p}")' for p in sens)
                deny_reads = f"(deny file-read* {subpaths})"
        prof = (
            "(version 1)(allow file-read*)(allow process-fork)"
            "(allow process-exec)(allow signal)(allow sysctl-read)"
            + deny_reads
            + f"(allow file-read* (subpath \"{ws}\"))"
            + f"(allow file-write* (subpath \"{ws}\")(subpath \"/tmp\"))"
            + ("(allow network*)" if net else "(deny network*)")
        )
        return ["sandbox-exec", "-p", prof]
    if sysname == "Linux":
        bwrap = shutil.which("bwrap")
        if not bwrap:
            return None
        cmd = ["bwrap", "--ro-bind", "/", "/", "--dev", "/dev", "--proc", "/proc"]
        if isolate_home:
            for sens in _sensitive_home_dirs(workspace):
                cmd += ["--tmpfs", str(sens)]
        cmd += ["--bind", ws, ws, "--bind", "/tmp", "/tmp", "--unshare-pid"]
        if not net:
            cmd += ["--unshare-net"]
        return cmd
    # Windows/WSL: document WSL2; kernel degrades to unsandboxed + WARN
    return None


class SandboxWarning(RuntimeError):
    pass


def venv_site_packages(interpreter: str | Path) -> list[str]:
    """site-packages dirs of the virtualenv that `interpreter` belongs to.

    Needed because macOS `sandbox-exec` resolves symlinks before exec: a venv
    shim (.venv/bin/python -> /opt/homebrew/bin/pythonX.Y) loses its
    pyvenv.cfg context, CPython then behaves as the *system* interpreter and
    the child cannot import anything installed in the venv ("No module named
    numpy"). Measured on the S01 real run: every smoke re-execution failed
    inside the sandbox for exactly this reason while the same command passed
    outside it.

    Inspects the path as given (the symlink), not the resolved target, since
    that is where pyvenv.cfg lives. Returns [] for a non-venv interpreter, so
    callers can splice the result into PYTHONPATH unconditionally.
    """
    raw = Path(interpreter)
    roots = {raw.parent.parent, Path(os.path.abspath(raw)).parent.parent}
    try:
        roots.add(Path(raw).resolve().parent.parent)
    except OSError:
        pass
    out: list[str] = []
    for root in roots:
        if not (root / "pyvenv.cfg").is_file():
            continue
        for pattern in ("lib/python*/site-packages", "Lib/site-packages"):
            for p in sorted(root.glob(pattern)):
                if p.is_dir() and str(p) not in out:
                    out.append(str(p))
    return out


# ---------------- device planner (S10) ----------------
def plan_device(workspace: Path, needs_gpu: bool | None = None) -> dict:
    """domain-driven device selection, reusing the registered detector."""
    p = subprocess.run([sys.executable, str(REPO_ROOT / "scripts" / "detect_device.py")],
                       capture_output=True, text=True, timeout=60)
    try:
        dev = json.loads(p.stdout)
    except json.JSONDecodeError:
        dev = {"device": "cpu", "raw": p.stdout[:500]}
    profile = {"schema_version": "1.0", "probed_at": time.time(), **dev}
    if needs_gpu and dev.get("device") not in ("cuda", "rocm", "npu", "mps"):
        profile["warn"] = "gpu_required_but_absent — auto-fallback CPU (never blocks per contract)"
    out = workspace / ".sciforge" / "verdicts" / "DEVICE.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(profile, indent=2))
    return profile


def _make_preexec_limits(max_cpu_s: int | None, max_mem_mb: int | None):
    """POSIX child resource limit setter (RLIMIT_CPU everywhere; RLIMIT_AS on Linux)."""
    if os.name != "posix" or (max_cpu_s is None and max_mem_mb is None):
        return None
    is_linux = platform.system() == "Linux"

    def _apply() -> None:
        import resource
        if max_cpu_s is not None and max_cpu_s > 0:
            lim = int(max_cpu_s)
            resource.setrlimit(resource.RLIMIT_CPU, (lim, lim))
        if is_linux and max_mem_mb is not None and max_mem_mb > 0:
            bytes_lim = int(max_mem_mb) * 1024 * 1024
            resource.setrlimit(resource.RLIMIT_AS, (bytes_lim, bytes_lim))

    return _apply


# ---------------- experiment dispatch ----------------
def dispatch(ws: Path, script: Path, args: list[str] | None = None, *,
             background: bool = True, net: bool = False, env: dict | None = None,
             group: str | None = None, seed: int | None = None,
             max_cpu_s: int | None = None, max_mem_mb: int | None = None,
             wall_timeout_s: int | None = None) -> dict:
    """Scan-gate -> sandbox-wrap -> background (nohup, returns immediately) or foreground.

    STATUS contract (background-dispatch-protocol.md): per-job STATUS.json +
    group-level aggregation at Phase 10 read time.
    """
    # mandatory security gate (S04): unscanned code does not run, period
    scan = security_scan_script(script)
    if scan["status"] != "PASS":
        return {"dispatched": False, "blocked_by": "security_scan", "detail": scan}

    sb = sandbox_cmd(ws, net=net)
    base = [sys.executable, str(script), *(args or [])]
    cmd = (sb or []) + base
    e = dict(os.environ)
    e.update(env or {})
    e.setdefault("MPLBACKEND", "Agg")  # headless default
    # The sandbox resolves the venv shim away; hand the venv's own
    # site-packages to the child or it silently falls back to system packages.
    if sb:
        sp = venv_site_packages(sys.executable)
        if sp:
            prior = e.get("PYTHONPATH", "")
            e["PYTHONPATH"] = os.pathsep.join(sp + ([prior] if prior else []))
    run_id = f"{group or 'exp'}_{'s' + str(seed) if seed is not None else 'r0'}_{int(time.time())}"
    logdir = ws / "logs"
    logdir.mkdir(exist_ok=True)
    status = {"run_id": run_id, "script": str(script), "group": group, "seed": seed,
              "state": "running", "started_at": time.time(),
              "sandbox": bool(sb), "log": str(logdir / f"{run_id}.log")}
    if wall_timeout_s is not None and wall_timeout_s > 0:
        status["wall_timeout_s"] = int(wall_timeout_s)
    st_file = logdir / f"{run_id}.STATUS.json"
    preexec = _make_preexec_limits(max_cpu_s, max_mem_mb)
    if background:
        with open(logdir / f"{run_id}.log", "wb") as lf:
            proc = subprocess.Popen(cmd, stdout=lf, stderr=lf, cwd=str(ws), env=e,
                                    stdin=subprocess.DEVNULL,
                                    preexec_fn=preexec,
                                    start_new_session=True)  # survive kernel exit
        status["pid"] = proc.pid
    else:
        t0 = time.time()
        proc = subprocess.run(cmd, capture_output=True, text=True,
                              timeout=int(wall_timeout_s) if wall_timeout_s else 3600,
                              cwd=str(ws), env=e, preexec_fn=preexec)
        status.update(state="done" if proc.returncode == 0 else "failed",
                      returncode=proc.returncode, duration_s=round(time.time() - t0, 1),
                      stdout_tail=proc.stdout[-2000:], stderr_tail=proc.stderr[-2000:])
    st_file.write_text(json.dumps(status, indent=2))
    return {"dispatched": True, **status, "sandboxed": bool(sb)}


def group_status(ws: Path, group: str, *, reap_timed_out: bool = False) -> dict:
    """Aggregate STATUS.json files of one experiment group (Phase 10 contract read)."""
    runs = []
    now = time.time()
    for f in sorted((ws / "logs").glob(f"{group}_*.STATUS.json")):
        try:
            s = json.loads(f.read_text())
        except json.JSONDecodeError:
            continue
        # liveness check for 'running' entries whose pid died unrecorded or timed out
        if s.get("state") == "running" and s.get("pid"):
            pid_int = int(s["pid"])
            alive = True
            try:
                os.kill(pid_int, 0)
            except (ProcessLookupError, PermissionError):
                alive = False
                s["state"] = "exited_unrecorded"
            wt = s.get("wall_timeout_s")
            if alive and wt and s.get("started_at") and (now - float(s["started_at"])) > float(wt):
                s["state"] = "timed_out"
                if reap_timed_out:
                    try:
                        os.kill(pid_int, signal.SIGKILL)
                    except (ProcessLookupError, PermissionError):
                        pass
        runs.append(s)
    done = [r for r in runs if r.get("state") in ("done", "failed", "timed_out")]
    return {"group": group, "total": len(runs), "completed": len(done),
            "failed": sum(1 for r in runs if r.get("state") in ("failed", "timed_out")),
            "runs": runs}


def worker_pool(ws: Path, jobs: list[dict], max_workers: int = 4) -> list[dict]:
    """Foreground-capable parallel seed runs (toy stage; full stage uses dispatch bg)."""
    out: list[dict] = []
    with ThreadPoolExecutor(max_workers=max_workers) as ex:
        futs = [ex.submit(dispatch, ws, Path(j["script"]), j.get("args"),
                         background=False, group=j.get("group"), seed=j.get("seed"),
                         net=j.get("net", False)) for j in jobs]
        for f in futs:
            out.append(f.result())
    return out
