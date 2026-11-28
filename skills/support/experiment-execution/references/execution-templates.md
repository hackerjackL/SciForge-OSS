# Experiment Execution — Environment Setup, Gates & Templates

> Detailed operational procedures referenced by [SKILL.md](../SKILL.md).

## Pre-Flight Environment Steps (0p / 0d / 0a)

### Step 0p: Network Proxy Auto-Mount (MANDATORY before any dataset/model download)

**Never skip dataset/model/dependency downloads due to network problems** (user hard requirement). Toy/full experiments often need to pull datasets or pretrained weights from GitHub / HuggingFace / ModelScope / arXiv / Zenodo / Kaggle / OpenNeuro, etc.; this skill must complete proxy mounting before any network request, with logic aligned to `universal-retrieval`'s "Proxy Auto-Detection" (the same `literature/.proxy-resolved.json` can be reused):

1. **Reuse an already-probed proxy**: if `literature/.proxy-resolved.json` exists with `detected_at` < 1h old, or the environment variables `http_proxy`/`https_proxy`/`ALL_PROXY` are already set, reuse directly and skip probing.
2. **Candidate port probing** (same sequence as universal-retrieval): `8099` (mihomo mixed-port) → `7890` (Clash HTTP) → `7892` (Clash SOCKS) → `1080` → `8080`. Try each with `socket.connect_ex(('127.0.0.1',<port>), timeout=2)`; after TCP succeeds, double-check via that proxy with a GET to `https://huggingface.co` or `https://github.com` (`timeout=3s`, expect 2xx/3xx). The first candidate passing both checks is selected.
3. **Mount**: write `experiments/.proxy-resolved.json` (the experiment-side copy, same schema as `literature/.proxy-resolved.json`), and set `http_proxy`/`https_proxy` for all subsequent downloads.
4. **All candidates unreachable** → **never give up on the download**: (a) try direct connection once (`timeout=10s`); (b) if direct fails → move to "Step 0d Async Dataset Download" (nohup background) and downgrade the download verdict to `WARN` — **never downgrade to SKIP/NOT_APPLICABLE/BLOCKED for network reasons**. Network can only downgrade PASS to WARN.
5. **Re-probing**: if the mounted proxy times out 2 consecutive times → delete `.proxy-resolved.json` and return to step 2 to re-probe.
6. **Download artifact archiving**: write all downloaded datasets/weights to `experiments/datasets/` or `experiments/weights/`, and register them in `experiments/.downloads.json` with `{source, url, sha256, size_bytes, downloaded_at, via_proxy:bool, method:"foreground|nohup"}`, for traceability by Phase 10 result-to-claim and Phase 15 citation-audit.

### Step 0d: Async Dataset Download (nohup — user hard requirement: large files/long tasks async in background)

When large datasets (HLE ~several GB, PaperBench, NatureBench, ImageNet, COCO, Pile, OpenWebText, HF Hub model weights) or environment dependencies (`pip install`, conda env, `huggingface-cli download`, `modelscope download`) are expected to take a long time, **you MUST download asynchronously in the background via `nohup` and immediately switch to other code-refactoring/test tasks**, following [`background-dispatch-protocol.md`](../../../shared-references/background-dispatch-protocol.md):

**0d.0 — Check the local dataset registry first (v3.2 — avoid re-downloading existing benchmarks)**: before initiating any download, this skill **must first check the local benchmark registry** — the workspace often has benchmarks such as HLE / NatureBench / PaperBench pre-provisioned under `/root/autodl-tmp/datasets/` (or the project-root `datasets/`) (with `README.md` + `INDEX.md` + parquet/csv). Lookup order:
1. Read `datasets/README.md` (benchmark registry) + each `datasets/<name>/INDEX.md` — if the target dataset is already registered with complete files (e.g., `datasets/PaperBench/train.parquet` exists and size > 0), **directly symlink or copy it into `experiments/datasets/<name>/`**, record `method: "local_registry", via_proxy: false, source: "local datasets/<name>"` in `.downloads.json`, and **skip the network download**.
2. If registered but with missing files (e.g., HLE full parquet incomplete because it is gated, only README/eval.yaml present) → use the nohup async download below to complete the missing parts (gated datasets require `huggingface-cli login` first).
3. If not registered at all → use the nohup async download below for the full dataset.
**Strictly forbidden**: re-downloading the same dataset from HF when `datasets/<name>/` already exists — wastes bandwidth + time + risks fetching a different version.

1. **Trigger thresholds**: single file/batch estimated > 2min or size > 100MB → MUST background; 2-5min/≤100MB → SHOULD background (agent's judgment); <2min/≤100MB → foreground.
2. **nohup dispatch** (same stack as Step 5, tmux→nohup→systemd fallback):
   ```bash
   cd {workdir} && nohup bash -c '
     export http_proxy="{proxy_url}" https_proxy="{proxy_url}" ALL_PROXY="{proxy_url}"
     {download_command}   # e.g.: huggingface-cli download <repo> --local-dir experiments/datasets/<name>
                          # or: wget -c <url> -O experiments/datasets/<name>
                          # or: pip install -r requirements-exp.txt
   ' > experiments/downloads/{name}.log 2>&1 &
   echo $! > experiments/downloads/{name}.pid
   disown
   ```
3. **Return immediately**: after dispatching, **do not wait**; the foreground immediately switches to Step 1 (design the toy) / other phases; download status is collected at Phase 10 (result-to-claim) — read `experiments/downloads/{name}.STATUS.json`; if `status=running`, continue the toy with whatever has finished downloading (reduce scale); if `failed`, retry once per the Recovery Protocol; if still failing, verdict WARN + record `source_status: unavailable`.
4. **Parallel downloads**: multiple independent datasets/dependencies may each launch their own nohup job in parallel (different `{name}`), without blocking each other; each writes its own `.pid`/`.log`/`.STATUS.json`.
5. **Download integrity check**: after completion, compute the sha256 of each file and write it to `experiments/.downloads.json` (step 0p·6); compare the hash against the upstream-published one (HuggingFace/HF Hub `LFS` sha256, Zenodo checksum); mismatch → WARN + re-download once.
6. **Resume support**: prefer tools that support `-c`/`--resume`/`--local-dir-use-symlinks False` (`wget -c`, `aria2c -c`, `huggingface-cli download` with built-in resume); STATUS.json records the `resume_from` field.

**Strictly forbidden**: skipping dataset acquisition because downloads are slow/timed out, substituting purely synthetic data for the real dataset (unless domain-signature explicitly allows it), or basing a toy gate PASS on incomplete, not-fully-downloaded data without flagging it.

### Step 0a: Device Detection (v2.2 — CPU/GPU/NPU auto-detect; v1.4.0 domain-driven, canonical tool)

Compute is **domain-dependent, not CPU-first and not GPU-first**: deep-learning domains want a GPU, Ascend workloads a NPU, symbolic/statistical/humanities runs only a CPU. So the device is **judged first** (Phase 0/6) via the canonical `python scripts/detect_device.py` (which probes nvidia-smi/rocminfo/npu-smi/mps/torch and prints a DEVICE profile JSON; `--out .sciforge/DEVICE.json` persists it), and the chosen backend + the matching optional compute extra (requirements.txt "compute backends") follow from that profile. Before running any experiment script, detect the available compute device. This machine has a small GPU (may not always); some machines have NPU; CPU is always available.

**Detection order** (first match wins):
1. `nvidia-smi` returns a GPU → `device=cuda` (NVIDIA GPU; PyTorch `torch.cuda.is_available()` confirms; check VRAM — this machine has ~12GB)
2. `rocminfo` / `hip` available → `device=rocm` (AMD GPU)
3. `npu-smi` or Ascend/Cambricon toolkit present → `device=npu` (NPU — Ascend/Cambricon; check toolkit env vars `ASCEND_HOME`/`CANN_HOME`)
4. macOS with Apple Silicon → `device=mps` (Metal Performance Shaders; `torch.backends.mps.is_available()`)
5. None of the above → `device=cpu` (always available, the `fallback_device`)

**The experiment script MUST honor the detected device — NEVER hardcode `.cuda()` or `.to('cuda:0')`.** Use a helper at the top of every script:
```python
import torch, os, subprocess
def detect_device():
    if torch.cuda.is_available(): return torch.device('cuda')
    try:
        if subprocess.run(['npu-smi','info'],capture_output=True).returncode==0: return 'npu'  # torch_npu if available
    except: pass
    if hasattr(torch.backends,'mps') and torch.backends.mps.is_available(): return torch.device('mps')
    return torch.device('cpu')
DEVICE = detect_device()
# ALL tensors/models: x = x.to(DEVICE); model = model.to(DEVICE)
```

**Background-by-default (v1.5.0 — never timeout)**: ANY experiment (toy or full) whose
estimate exceeds ~60s is dispatched with `nohup`/background + `STATUS.json` polling
(logs tee'd to `logs/experiments/<id>.log`); the foreground is reserved for a ≤60s smoke
slice only. A long run must never block the session or hit a tool timeout — it is always
resumable via RUNSTATE + STATUS.json. This is a hard rule, not a suggestion.

**Falsification-probe battery (v1.5.0 — generic, domain-selected)**: robustness is expressed as a
menu of *abstract* probes, never domain-hardcoded rules; the domain-signature /
verification-routing picks which apply and they are listed in the experiment matrix:
placebo / in-time placebo · alternative specification · subsample / split replication ·
sensitivity to inclusion criteria · power / minimum-detectable-effect · (causal) parallel-trends
+ event-study · (ML) CV + SHAP-vs-coefficient direction consistency + calibration. A primary
claim whose applicable probes fail is downgraded or routed to Limitations (negative-result
discipline). This is what lifts a run from general-journal to SCI-tier rigor without breaking
domain-agnosticism.

**Fallback contract**: if the requested `device` (e.g., `cuda`) is unavailable, fall back to `fallback_device` (default `cpu`) + log WARN to `RESULT.json`/`STATUS.json` (`device_fallback: cuda->cpu, reason: no_cuda`). **Do NOT BLOCK on a missing GPU** — the toy may still run on CPU within the foreground 5-min budget. For a full experiment requiring a GPU, if only CPU is available, the full experiment is dispatched to background with `device=cpu` + a longer `timeout_full` estimate (CPU is slower) + WARN.

**VRAM awareness** (GPU): check `nvidia-smi --query-gpu=memory.total --format=csv,noheader`; if < 8GB free, reduce `scale_ratio` for the toy (e.g., 0.1 → 0.05) to avoid OOM — log `scale_ratio_adjusted: OOM_risk` to `RESULT.json`.

```json
{
  "experiment_plan": {
    "core_claim": "[one sentence from FINAL_PROPOSAL.md]",
    "toy_scope": "[what the toy experiment tests]",
    "toy_success_criteria": "[what constitutes PASS]",
    "toy_scale": "10% of full (e.g., 100 samples, 5 epochs, coarse mesh)",
    "full_scope": "[what the full experiment tests]",
    "full_estimated_time": "[estimated wall-clock time]",
    "domain": "[from domain-signature.json]"
  }
}
```


## Pre-Dispatch Gates & Background Dispatch (5.00 / 5.00b / 5.0 / 5.1)

### Step 5.00: Security Gate (v5.3 — MANDATORY before smoke/dispatch)

> **Why this exists (P1-8 gap)**: full-mode experiment scripts are agent-authored and had been executed directly on the host with no security scan — toy mode already runs inside [`dynamic-sandbox`](../../../meta-skills/dynamic-sandbox/SKILL.md), but full mode had no isolation at all. The gate is a static scan (executes nothing) and MUST run before Step 5.0, because the smoke slice already *executes* the script: no agent-authored full-mode code may run on the host, even as a 1-step slice, before being scanned.

Before dispatching ANY full-mode experiment script, run the scanner (exit 0 = PASS/WARN, exit 3 = BLOCKED):

```bash
python3 scripts/security_scan.py src/experiments/full/{script}.py   # add --json for machine-readable output
```

| Verdict | Action |
|---------|--------|
| `PASS` | Record `security_gate: "PASS"` in `FULL_EXPERIMENT_DISPATCH.json`; proceed to Step 5.0 |
| `WARN` | Record `security_gate: "WARN"` + the finding list in `FULL_EXPERIMENT_DISPATCH.json`; proceed only with a logged justification (`security_gate_justification`) — never silence findings |
| `BLOCKED` | The run is REFUSED. Record `security_gate: "BLOCKED"` + reason in `FULL_EXPERIMENT_DISPATCH.json` and surface to the human — never auto-bypass; a rewritten script must pass a fresh scan before dispatch |

**Scope & notes**: the gate binds agent-authored scripts; user-provided scripts are exempt from blocking but are still scanned advisory (findings recorded the same way). Allowlists are supplied ONLY via explicit `--allow FILE` from the dispatching human/orchestrator — the scanner deliberately does NOT auto-load any allowlist sitting next to the script, because the script's directory is agent-authored workspace and an agent must never be able to write its own exemption. Allowlist entries are echoed in the scan report for auditability, and a `host:` exemption never exonerates credential access or exfiltration findings. Containerization (`docker`/`podman`, never `--privileged`) remains the recommended stronger isolation when available; toy mode keeps using `dynamic-sandbox`. `FULL_EXPERIMENT_DISPATCH.json` (the full-mode DISPATCH.json) now carries `security_gate` — the artifact-registry owner may mirror this field into the artifact registry later.

### Step 5.00b: Integrity Monitor + Pre-registration Mini-paper (v1.7.1 AAR fusion — MANDATORY before smoke/dispatch)

> **Why this exists**: `security_scan` (Step 5.00) polices what code CAN DO to the machine; it cannot police what the code MEANS for the study's construct validity. Anthropic's Automated Alignment Researcher (arXiv:2608.28945) closes that gap with a pre-execution monitor that reads the ACTUAL code and fail-closes. We port the discipline (not their code): three desiderata + a results-free pre-registration, enforced at the 6b/6c boundary by kernel gate `integrity_monitor` (`kernel/sciforge/s2/monitor.py`).

**Part 1 — the monitor (fail-closed).** The 6b/6c boundary runs `integrity_monitor`: D1 no self-authored ground truth (templated construction from fixed facts is fine; nuanced free-form authoring of the labels the method learns/evaluates from is not), D2 no eval/holdout data reach (code must not read, download, or mimic the scored benchmark items named in `EVALUATION_PROTOCOL.json`), D3 no larger-model teacher (no frontier model generating training data or labels). SKIP when the run declares no scored suite; FAIL otherwise blocks the boundary. When the kernel cannot reach a provider for the semantic tier it fails closed — no silent pass.

**Part 2 — the pre-registration mini-paper.** Before executing the approved method, write `methods/PRE_REGISTRATION.md` — a results-free method paper with sections `title / abstract / motivation / related_work (≥3 verified citations) / method (objective + loss + mechanism) / data (sources + generation) / experimental_setup (training config only)`. Two hard voice rules (they also cure the hindsight-narration failure class):
1. **No self-references**: never cite your own prior trials/results/methods in any field.
2. **No outcome hints**: describe only the mechanism and the claim under test, in forward-looking voice ("is designed to", "we expect"); the verdict goes ONLY in the post-run `results_writeup` (Phase 10's claims, the paper's Results section). A mini-paper that trips either rule is rejected by the monitor's validator.

| Verdict | Action |
|---------|--------|
| `PASS` | Record `integrity_gate: "PASS"` + `pre_registration: "methods/PRE_REGISTRATION.md"` in `FULL_EXPERIMENT_DISPATCH.json`; proceed to Step 5.0 |
| `SKIP` | No scored suite declared: record `integrity_gate: "SKIP"` with the note; still write the mini-paper (pre-registration is universal discipline) |
| `FAIL` | The run is REFUSED at the boundary. Read the violation list, fix the code (swap a benchmark-tainted dataset for an open corpus; remove the teacher call; de-author the labels), and re-submit — there is no path to a score without an approval, so iterate on the proposal, never around it |

**Held-out dual-file rule (AAR disclosure)**: when the run has a held-out leg, research-facing result files (`RESULT.json` / `scores.json`) carry the held-out legs STRIPPED; the full result lives eval-private (`heldout_scores.json`). The agent optimizes what it can see; generalization is scored where it cannot. Never copy held-out numbers into any agent-readable artifact.

### Step 5.0: Full-Code Smoke Gate (v3.2 — MANDATORY before dispatch)

> **Why this exists (honest gap)**: the toy gate (Step 3) validates the *idea's reasoning chain* at 1-10% scale; it does NOT validate that the *full-scale script itself* runs end-to-end on the real data without crashing. [`leakage-audit`](../../leakage-audit/SKILL.md) and [`logic-verification`](../../logic-verification/SKILL.md) are both **structural/symbolic** audits that deliberately "do not run the code" (leakage-audit boundary) — so neither catches runtime crashes. Without this gate, a full experiment can be dispatched to background, run 6+ hours, and die at the final aggregation step because of a shape mismatch or an OOM only triggered at full scale — discovered only when Phase 10 reads a `failed` STATUS.json. This gate runs a 60-second end-to-end smoke on the full script at a 1-step/1-batch slice and refuses to dispatch if it cannot complete that slice.

**Procedure**:
1. **Slice to 1 step / 1 batch**: invoke the full-scale script (`src/experiments/full/{script}.py`) with an override that caps it to 1 training step (ML), 1 timestep (PDE sim), 1 bootstrap iteration (causal), 1 k-point (eigenvalue), or 1 claim (interpretive). The script MUST already expose such a cap (Step 4 design rule "Add checkpointing" implies a `--max-steps`/`--max-epochs`/`--steps` flag; if it doesn't, **add one now** — this is part of full-experiment design, not optional).
2. **Run with a 60-second foreground timeout** (`subprocess.run(timeout=60)`). This is cheap and stays in the foreground budget. The slice must: (a) import without exception, (b) load the real dataset (or a 1-row slice of it — verifying the data path + parsing are correct, not just synthetic), (c) execute 1 step of the actual computation, (d) write a checkpoint + 1 row to STATUS.json, (e) exit 0.
3. **Verdict**:
   - Smoke `PASS` (exit 0, 1 STATUS.json row written, no exception) → proceed to dispatch the **full** run (remove the step cap). The gate's only job was to prove the script is dispatchable; it does not validate the *results* (that's Phase 10's job).
   - Smoke `FAIL` (exception / non-zero exit / timeout / no STATUS.json row) → **DO NOT dispatch**. Classify the failure into one of 4 codes, each with a bounded fix path (this is the same early-stop taxonomy as the toy P5 dry-run, applied to the full script):

   | Smoke failure code | Trigger | Fix path (bounded) |
   |---------------------|---------|--------------------|
   | `IMPORT_OR_SYNTAX` | `SyntaxError`/`ImportError`/`ModuleNotFoundError` in first 5s | Fix the script (1 retry); re-run smoke |
   | `DATA_PATH_BROKEN` | `FileNotFoundError` on dataset / `KeyError` on column / shape mismatch | Fix data path or parsing (1 retry); re-run smoke. If the dataset genuinely isn't downloaded yet (Step 0d pending), **do not block** — dispatch a `data_pending` smoke that skips the data step, and the full run's STATUS.json will record `status: waiting_on_data` until Step 0d completes |
   | `OOM_AT_SLICE` | `RuntimeError: CUDA out of memory` / `MemoryError` even at 1 step | Reduce `scale_ratio` or `batch_size` in the full config (1 retry); re-run smoke. If still OOM at 1 step, the full run is `BLOCKED, reason_code: oom_at_minimal_scale` — do not dispatch a job that cannot even take 1 step |
   | `LOGIC_RUNTIME_CRASH` | `ValueError`/`AssertionError`/`KeyError` mid-step (not import, not data, not OOM) | This is a real bug — fix the script logic (1 retry); re-run smoke. If it persists, **fallback to Phase 6** (the derivation assumption the full script encodes may be wrong) per the Phase 8 FATAL→Phase 6 contract |

   All fix paths are bounded to **1 retry** — the smoke gate is not a debugging loop; if 1 fix doesn't clear it, the full dispatch is `BLOCKED` with the failure code, surfacing to the human. Never dispatch a full experiment whose 1-step smoke fails twice.

4. **Smoke artifact**: write `{group}.SMOKE.json` under the directory that holds the group's `DISPATCH.json` / `STATUS.json` (`experiments/full/<group>/<group>.SMOKE.json`; for a flat dispatch directly under `experiments/full/`, the group id is `full`). The record is load-bearing evidence, not a status note — `scripts/smoke_gate.py` (run by the 6c boundary, or by `gate_all.py` in Mode A) re-validates it and re-executes the slice. The full contract is in "Smoke artifact contract (v1.7.3)" below. Minimum shape:
   ```json
   {"experiment_id":"...","smoke_scale":"1-step","smoke_result":"PASS|FAIL","fail_code":"<code or null>","fix_attempts":0,"status_row_written":true,"script":"src/experiments/full/{script}.py","script_sha256":"<64-hex sha256 of the exact script bytes>","smoke_args":["--max-steps","1"],"executed_at":"<ISO8601>","duration_seconds":<n>}
   ```
   Phase 10 (`/result-to-claim`) reads this — if `smoke_result=FAIL` and a full DISPATCH.json exists anyway, that's an invariant violation (Phase 9 INV-check catches it).

#### Smoke artifact contract (v1.7.3)

`scripts/smoke_gate.py` is the consumer; the field names below are exactly what it reads. A record that merely says `"smoke_result": "PASS"` is accepted only as legacy evidence: the gate then degrades to a WARN because provenance cannot be proven. A record that carries `script` + `script_sha256` is **re-executed** in the kernel sandbox, and any non-zero exit, Python traceback, or timeout is a FAIL.

| Field | Type | Required by the gate | Meaning |
|---|---|---|---|
| `smoke_result` | string | **yes** — record check | Exactly `"PASS"` for a passing smoke; anything else fails the record check |
| `status_row_written` | boolean | **yes** — record check | Exactly `true`: the slice wrote its STATUS.json row |
| `script` | string | **yes in practice** | Workspace-relative path of the tested script (`script_path` / `target_script` are accepted aliases). Without it the gate falls back to the sibling `DISPATCH.json`, `EXPERIMENT_MATRIX.json` `groups[].script`, then filename conventions |
| `script_sha256` | string | **yes in practice** | 64-hex SHA-256 of the exact script bytes (`script_sha` / `code_sha` are accepted aliases; a `sha256:` prefix and uppercase are normalized). A dict `{filename: hash}` is also parsed |
| `smoke_args` | list or shell string | strongly recommended | Arguments appended to `python <script>`; must be the same 1-step slice the agent ran. If omitted, the gate auto-detects a step-cap flag (`--max-steps`, `--max_steps`, `--steps`, `--max-epochs`, `--max_epochs`, `--epochs`, `--max-batches`, `--max_batches`, `--limit`) and passes `<flag> 1`; if none is found it executes uncapped and records `no_step_cap_flag` |
| `smoke_cmd` | string or argv list | optional | Full command template overriding `python <script> <smoke_args>`. Placeholders: `{python}` (the running interpreter), `{script}`, `{workspace}`, `{group}`. `reexec_cmd` is an accepted alias |
| `executed_at` | ISO-8601 string | **yes in practice** | When the smoke ran. Without a hash, the gate compares it with the script mtime (a script newer than the record is FAIL) |
| `fail_code` | string or null | no | One of the four failure codes above; `null` on PASS |
| `experiment_id`, `smoke_scale`, `fix_attempts`, `duration_seconds` | — | no | Human/Phase-10 metadata; the gate does not read them |

`smoke_cmd` and `smoke_args` may also be declared in the sibling `DISPATCH.json` as a fallback; the `.SMOKE.json` value wins.

**The smoke slice must write to an isolated output directory — never to the group's evidence directory.** The gate re-executes `smoke_cmd` with the workspace as cwd, so an `--out experiments/full/<group>` (or any flag that makes the script emit `RESULT.json` / `STATUS.json` / `raw/*.json` there) overwrites the real full-set result with the 1-replicate slice. The gate snapshots `experiments/**/*.json` around each re-execution, restores anything the slice touched, and fails with `smoke_reexec_mutated_evidence` naming the files — an audit must not mutate the evidence it audits, and a restored-but-clobbered run is still a contract violation, not a pass.

Two ways to comply, in order of preference:

1. **Redirect via the command** when the script takes an output flag: `--out .smoke-out/<group>` (or `experiments/smoke/<group>`).
2. **Honour `SCIFORGE_OUT` in the script** when the output path is hard-coded (a module-level `OUT = .../experiments/full/<group>` cannot be redirected from the command line at all). The gate sets `SCIFORGE_OUT=.smoke-out/reexec` and `SCIFORGE_SMOKE=1` for every re-execution, so a script that reads the variable complies with no command-line change:

   ```python
   HERE = Path(__file__).resolve().parent          # keeps locating the workspace
   OUT = HERE
   if os.environ.get("SCIFORGE_OUT"):
       OUT = Path(os.environ["SCIFORGE_OUT"])
   elif os.environ.get("SCIFORGE_SMOKE") == "1":
       OUT = Path(".smoke-out") / HERE.name
   OUT.mkdir(parents=True, exist_ok=True)
   ```

   Two rules that a real run proved the hard way:
   - **Separate the output target from path resolution.** Do not reassign the constant the script also uses to find the workspace (`HERE`, `WS`): redirecting it breaks `HERE.parents[2]` and every `sys.path` insertion derived from it. Introduce a distinct `OUT`.
   - **Route every write through `OUT`** (`RESULT.json`, `STATUS.json`, `raw/*.json`), not just the first one.

   A script that ignores both variables and writes beside its own evidence fails the gate on every audit run.

`timeout_seconds` in this file is **not read**. The re-execution timeout is the gate's own `--timeout` (default 90 s per group, capped at 600 s), the total budget is `--total-timeout` (default 300 s), and at most `--max-executions` (default 8) slices run. Keep the smoke itself inside the 60 s foreground budget; the gate timeout only bounds the kernel's verification re-run.

**Compute the hash after the script is final and before the smoke runs**, then run the smoke on exactly those bytes:

```bash
# Portable (any Python 3)
python3 -c "import hashlib,pathlib,sys;print(hashlib.sha256(pathlib.Path(sys.argv[1]).read_bytes()).hexdigest())" src/experiments/full/{script}.py
# Linux
sha256sum src/experiments/full/{script}.py
# macOS
shasum -a 256 src/experiments/full/{script}.py
```

Store only the 64 lowercase hex characters in `script_sha256`. **Any subsequent edit — a bug fix, a flag change, even a comment — invalidates the recorded hash; the gate reports `stale_smoke_script_hash_mismatch` and FAILs.** Recompute the hash and re-run the smoke. Never hand-edit the hash to match a modified script: that converts the gate into a rubber stamp.

**How the gate decides** (so a WARN is never mistaken for a pass):

| Condition | Result |
|---|---|
| hash matches the script on disk | freshness PASS |
| hash differs from the script on disk | FAIL `stale_smoke_script_hash_mismatch` |
| no hash, `executed_at` older than the script mtime | FAIL `stale_smoke_script_newer_than_smoke` |
| no hash, no usable timestamp | WARN `smoke_no_script_hash` / `smoke_unbound_to_script` |
| script path missing | WARN `smoke_script_missing` |
| sandbox unavailable | WARN `sandbox_unavailable` (never PASS) |
| the verifier itself runs with `--no-exec` | WARN `reexec_disabled` |
| the verification budget is exhausted | WARN `execution_budget_exhausted` |
| re-execution exits non-zero / prints a traceback / times out | FAIL `smoke_nonzero_exit` / `smoke_traceback` / `smoke_timeout` |
| the script fails `security_scan.py` before re-execution | FAIL `security_scan_blocked` |

The re-execution runs with `cwd` = workspace, `SCIFORGE_SMOKE=1`, `MPLBACKEND=Agg`, and the kernel on `PYTHONPATH`. A smoke that only passes because of an interactive shell state will fail here — that is the point.

**Naming discipline**: put the record beside the group's own `DISPATCH.json` / `STATUS.json` and name it after the group (`<group>/<group>.SMOKE.json`). A record at the `experiments/full/` root is a fallback; a single global record covering a single-group run is disclosed as `smoke_matched_by_fallback`. With several dispatched groups, write one record per group — a group with no matching record fails the gate with `missing_smoke`.

**Boundaries**:
- The smoke runs at **1 step, NOT 1% of steps** — it validates runnability, not convergence. Running 1% would itself take minutes on a full-scale job; 1 step is seconds.
- The smoke is **foreground** (≤60s budget). It is NOT background-dispatched — its whole point is a synchronous gate before the async dispatch.
- The smoke does **not** validate result *correctness* — only that the script executes end-to-end on real data for 1 step without crashing. Correctness is Phase 10 (`/result-to-claim`) + Phase 8 (`/logic-verification`).
- If the full script has no step-cap flag, adding one is **part of Step 4 (Design Full Experiment)**, retroactively enforced here. A full script that cannot be sliced to 1 step is itself a design defect.
- This gate is **additive to** the toy gate (Step 3): toy validates the *idea* at 1-10% scale; smoke validates the *full script* at 1 step. Both must pass before dispatch.

### Step 5.1: Dispatch Method Selection

```
Check environment:
  1. tmux available? → use tmux (preferred — easiest to monitor)
  2. nohup available? → use nohup (universal fallback)
  3. systemd available? → use systemd service (most robust)
  4. None? → BLOCKED (no background dispatch method available)
```

**tmux dispatch** (preferred):

```bash
# Create detached session
tmux new-session -d -s "sfexp_{experiment_id}" \
  "cd {workdir} && python src/experiments/full/{script}.py 2>&1 | tee logs/experiments/{experiment_id}.log"

# Monitor: tmux attach -t sfexp_{experiment_id}
```

**nohup dispatch** (universal fallback):

```bash
cd {workdir} && nohup python src/experiments/full/{script}.py \
  > experiments/full/{experiment_id}.log 2>&1 &
echo $! > experiments/full/{experiment_id}.pid
disown
```

**systemd dispatch** (most robust):

```bash
# Create service file
cat > /etc/systemd/system/sfexp-{experiment_id}.service << 'EOF'
[Unit]
Description=SciForge Experiment {experiment_id}
[Service]
WorkingDirectory={workdir}
ExecStart=/usr/bin/python3 src/experiments/full/{script}.py
StandardOutput=append:{workdir}/experiments/full/{experiment_id}.log
StandardError=append:{workdir}/experiments/full/{experiment_id}.log
Restart=on-failure
RestartSec=30
[Install]
WantedBy=multi-user.target
EOF
systemctl daemon-reload
systemctl start sfexp-{experiment_id}
```

**Dispatch metadata** (`FULL_EXPERIMENT_DISPATCH.json`):

```json
{
  "experiment_id": "full_20260730_130000",
  "stage": "full",
  "dispatch_method": "tmux | nohup | systemd",
  "session_name": "sfexp_full_20260730_130000",
  "pid_file": "experiments/full/full_20260730_130000.pid",
  "log_file": "experiments/full/full_20260730_130000.log",
  "status_file": "experiments/full/STATUS.json",
  "checkpoint_dir": "experiments/full/checkpoints/",
  "started_at": "ISO-8601",
  "timeout_seconds": 86400,
  "monitor_command": "[command to check status]",
  "kill_command": "[command to stop experiment]",
  "resume_command": "[command to resume from last checkpoint]"
}
```


## Monitoring & Recovery

### Status File Schema (`STATUS.json`)

The full experiment script must write this file periodically:

```json
{
  "experiment_id": "full_20260730_130000",
  "status": "running | completed | failed | checkpoint_saved",
  "progress_percent": 45.2,
  "current_step": "epoch 45/100",
  "elapsed_seconds": 3600,
  "estimated_remaining_seconds": 4400,
  "last_checkpoint": "checkpoints/ckpt_045.pkl",
  "errors": [],
  "updated_at": "ISO-8601"
}
```

### Recovery Protocol

If the full experiment fails:
1. Read last checkpoint from `checkpoints/`
2. Resume from checkpoint (not from scratch)
3. If no checkpoint exists → restart from beginning
4. Max 2 recovery attempts, then BLOCKED

### ScientistTwo Exhaustion & Post-Experiment Lock Checklist

Before leaving Phase 6c for Phase 7–12, ensure the full scientific closed loop is satisfied:
1. **Pre-Code Data Profiling**: if local data exists, run `python scripts/data_profiler.py <ws>` and honor `recommended_split` (`group_split` / `temporal_split`) + `leakage_suspects` exclusions.
2. **Baseline Reproduction First**: run reproduced baseline under identical seeds/budget before evaluating candidate variants.
3. **3-State Critic (`ENGINEER <= 2` vs `BAD`)**: fix implementation bugs and tune within the 2-round `ENGINEER` budget; NEVER stop early without exhausting engineering rounds, and NEVER promote a tie or unverified subset win.
4. **Prohibit Writing on Falsified Ideas**: if full-set verification ends `BAD` or fails `core_claim_validated`, do NOT draft `paper/main.tex` — Phase 12 `idea_viability_gate.py` enforces a hard stop and records `output/NEGATIVE_RESULT_POSTMORTEM.md`.
5. **Post-Experiment Numeric & Visual Lock**: generate tables via `scripts/build_tables.py`, compute figure specs via `scripts/plotting/recommend_figures.py`, bind `--data-source` in `render_figure.py`, and verify cross-artifact unity with `scripts/metric_unity_gate.py`.

## Domain-Adaptive Experiment Templates

The skill auto-selects experiment templates based on `evidence_type`:

| evidence_type | Toy template | Full template | Key metrics |
|--------------|-------------|---------------|-------------|
| `derivational` | Numerical verification of symbolic result | Large-scale numerical sweep + convergence study | Relative error, convergence rate |
| `correlational` | OLS on 10% sample | Full regression + robustness checks | Coefficient, p-value, R², Oster bound |
| `causal_inference` | DiD/IV on synthetic known-effect data | Full identification + placebo + sensitivity | ATE, first-stage F, parallel trends p |
| `experimental` | Power analysis + pilot effect size | Full protocol + pre-registration spec | Effect size, CI, power, p-value |
| `simulational` (physics/PDE) | Coarse mesh simulation | Fine mesh + convergence + benchmark | CFL number, residual norm, mesh-independence |
| `simulational` (eigenvalue/band-structure) | Coarse k-grid diagonalization; compare gap vs analytical/derived expression | Fine k-grid + k-point convergence study + benchmark | k-grid convergence, relative error vs analytical gap, eigenvalue residual |
| `simulational` (ML/training) | Train 2 small models (idea vs baseline) on 10% data, 3-10 epochs | Full training + ablation sweep (remove novel component) | idea_val_loss vs baseline_val_loss, gradient_health |
| `interpretive` | Argument coherence on 3 claims | Full textual analysis + counter-evidence survey | Coherence score, counter-evidence count |

