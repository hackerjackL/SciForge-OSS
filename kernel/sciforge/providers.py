"""Provider abstraction (S03/S23): role-tiered multi-backend LLM routing with real usage accounting.

Lessons taken:
- STORM: per-role model config (cheap model for grunt work, strong model for judgment).
- AI-Scientist v2: retry/backoff + real token tracking feeding the cost ledger.
- ScienceDiscovery: sidecar never holds keys — calls go through the control plane;
  here the kernel is the control plane, keys live in env/config only.

Backends: anthropic (Messages API), openai-compatible (incl. Ollama/vLLM via base_url).
No third-party deps: urllib over https. Roles map to models in kernel/config/providers.json.

Usage is measured per call: input_tokens, output_tokens, cached tokens when the backend
reports them — RUN_BUDGET.api_cost_usd becomes a real number, not an agent self-report.

Per-call usage is also DURABLE: constructed with a workspace, every CallRecord
(success and failure alike) is appended to `<ws>/.sciforge/USAGE_LOG.jsonl`, so
tokens/latency/retries/cost by role survive the process. The in-memory usage_log
alone died at exit, which made "real token accounting" true only inside one run;
`load_usage` / `usage_summary` read the rows back after a restart.
"""
from __future__ import annotations

import json
import os
import random
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

from . import limiter as _limiter

DEFAULT_CONFIG_PATH = os.path.join(os.path.dirname(__file__), "..", "config", "providers.json")

# Role tiers: which role does which kind of work (phase roles from auto-pipeline).
ROLES = ("ideation", "retrieval", "reasoning", "coding", "grading", "review",
         "adjudication", "writing")

# Durable per-call usage ledger, same .sciforge/ convention as events.ndjson
# and RUNSTATE.json (JSONL, append + fsync).
USAGE_LOG_NAME = "USAGE_LOG.jsonl"


class ProviderError(RuntimeError):
    pass


def load_config(path: str | None = None) -> dict:
    """Provider config. SCIFORGE_PROVIDERS selects an alternate file so a
    heterogeneous panel (several backends, pinned roles) can be opted into
    without editing the shipped single-backend default — the default must keep
    working on a box that only has one credential."""
    p = path or os.environ.get("SCIFORGE_PROVIDERS") or DEFAULT_CONFIG_PATH
    if not os.path.exists(p):
        return {}
    with open(p) as f:
        return json.load(f)


class CallRecord:
    __slots__ = ("role", "backend", "model", "input_tokens", "output_tokens",
                 "cached_tokens", "latency_s", "cost_usd", "ok", "retries", "ts")

    def __init__(self, **kw):
        for k in self.__slots__:
            setattr(self, k, kw.get(k))

    def as_dict(self):
        return {k: getattr(self, k) for k in self.__slots__}


def usage_log_path(ws) -> Path:
    """Per-call usage ledger inside the workspace (`.sciforge/` convention)."""
    return Path(ws) / ".sciforge" / USAGE_LOG_NAME


def append_usage(ws, rec: dict) -> Path:
    """Append one CallRecord row durably: JSONL, single append + fsync.

    A torn tail line after a crash is skipped by `load_usage`, never fatal —
    the same tolerance `ledger.load_ledger` already applies to its JSONL.
    """
    p = usage_log_path(ws)
    p.parent.mkdir(parents=True, exist_ok=True)
    with open(p, "a", encoding="utf-8") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")
        f.flush()
        os.fsync(f.fileno())
    return p


def load_usage(ws) -> list[dict]:
    """Per-call usage rows that survived the process (restart-proof read)."""
    rows: list[dict] = []
    p = usage_log_path(ws)
    if not p.is_file():
        return rows
    try:
        with open(p, encoding="utf-8", errors="replace") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    d = json.loads(line)
                except ValueError:
                    continue  # torn tail from a crash: skip, never fatal
                if isinstance(d, dict):
                    rows.append(d)
    except OSError:
        return []
    return rows


def usage_summary(rows: list[dict]) -> dict:
    """Aggregate per-call rows: tokens/cost/latency by role and by backend/model.

    This is the accounting surface RUN_BUDGET.api_cost_usd cannot provide: one
    USD total says nothing about which role burned it, how many calls failed,
    or how many retries the budget paid for.
    """
    def _z(v):
        try:
            return float(v)
        except (TypeError, ValueError):
            return 0.0

    def _bucket() -> dict:
        return {"calls": 0, "input_tokens": 0, "output_tokens": 0,
                "cached_tokens": 0, "cost_usd": 0.0, "latency_s": 0.0,
                "retries": 0, "failures": 0}

    by_role: dict[str, dict] = {}
    by_model: dict[str, dict] = {}
    total = _bucket()
    total["calls"] = len(rows)
    for r in rows:
        it, ot, ct = int(_z(r.get("input_tokens"))), int(_z(r.get("output_tokens"))), \
            int(_z(r.get("cached_tokens")))
        cost, lat = _z(r.get("cost_usd")), _z(r.get("latency_s"))
        retr, ok = int(_z(r.get("retries"))), bool(r.get("ok"))
        for bucket, key in ((by_role, str(r.get("role") or "?")),
                            (by_model, f"{r.get('backend') or '?'}/{r.get('model') or '?'}")):
            b = bucket.setdefault(key, _bucket())
            b["calls"] += 1
            b["input_tokens"] += it
            b["output_tokens"] += ot
            b["cached_tokens"] += ct
            b["cost_usd"] += cost
            b["latency_s"] += lat
            b["retries"] += retr
            if not ok:
                b["failures"] += 1
        total["input_tokens"] += it
        total["output_tokens"] += ot
        total["cached_tokens"] += ct
        total["cost_usd"] += cost
        total["latency_s"] += lat
        total["retries"] += retr
        if not ok:
            total["failures"] += 1
    for b in list(by_role.values()) + list(by_model.values()) + [total]:
        b["cost_usd"] = round(b["cost_usd"], 6)
        b["latency_s"] = round(b["latency_s"], 3)
    return {"total": total, "by_role": by_role, "by_model": by_model}


def _anthropic_text(blocks: list) -> str:
    """Concatenate the assistant's text, ignoring non-text blocks.

    Reasoning models return a `thinking` block before the `text` block. The
    old extraction serialised every non-text block as `json.dumps(b["input"])`,
    which for a thinking block (no `input` key) emitted a literal `{}` into the
    payload — so a reviewer's `{"scores": ...}` arrived as `{}{"scores": ...}`
    and json.loads failed with "Extra data". Measured against a live gateway
    while wiring a second reviewer backend: every review would have failed to
    parse. Only `tool_use` carries a structured `input` worth keeping.
    """
    out = []
    for b in blocks:
        if not isinstance(b, dict):
            continue
        kind = b.get("type")
        if kind == "text":
            out.append(b.get("text", ""))
        elif kind == "tool_use":
            out.append(json.dumps(b.get("input", {})))
        # thinking / redacted_thinking / anything else: not part of the answer
    return "".join(out)


class Providers:
    """Routes a role -> backend/model, executes chat completion, returns (text, usage)."""

    def __init__(self, config: dict | None = None, config_path: str | None = None,
                 workspace=None):
        self.cfg = config if config is not None else load_config(config_path)
        self.backends = self.cfg.get("backends", {})
        self.roles = self.cfg.get("roles", {})
        self.pricing = self.cfg.get("pricing_usd_per_mtok", {})
        self.usage_log: list[dict] = []
        self.total_cost = 0.0
        # Durable per-call accounting: with a workspace, every CallRecord is
        # appended to .sciforge/USAGE_LOG.jsonl, so tokens/latency/retries/
        # cost by role survive the process instead of evaporating at exit.
        # Construction never touches the disk — only a completed call does.
        self.workspace = Path(workspace) if workspace is not None else None
        self.persist_failures = 0
        # gateway support: Claude-compatible proxies (LiteLLM, enterprise gateways,
        # agent harnesses) export ANTHROPIC_BASE_URL/KEY; honor them over defaults.
        base = os.environ.get("ANTHROPIC_BASE_URL")
        if base:
            self.backends.setdefault("anthropic", {})["base_url"] = base.rstrip("/")
        # model override: SCIFORGE_MODEL (host-reported current model) is a
        # convenience default, not a mandate. A role that pins its own backend
        # is an explicit routing decision — flattening it would silently undo a
        # deliberately heterogeneous review panel (three personas plus the
        # chair all collapsing onto the host's model, which is exactly the
        # homogeneous_degraded state the panel is supposed to escape).
        override = os.environ.get("SCIFORGE_MODEL")
        if override:
            for r in self.roles.values():
                if isinstance(r, dict) and not r.get("pinned"):
                    r["model"] = override
        # host mode (BUG-7 fix): no providers configured, OR the configured
        # backends are declared-but-unusable (no key env, no gateway) -> the host
        # agent (claude/codex/manual) does the LLM work. A shipped providers.json
        # must NOT force non-host mode when credentials are absent.
        # A backend counts as usable ONLY when a gateway is exported or its key
        # env var actually holds a credential. A declared keyless backend (ollama
        # local) does NOT flip the system out of host_mode on its own — otherwise
        # the shipped providers.json would force non-host mode on every key-less box.
        usable = bool(base)
        if not usable:
            for be in self.backends.values():
                key_env = be.get("api_key_env", "") if isinstance(be, dict) else ""
                if key_env and os.environ.get(key_env):
                    usable = True
                    break
        self.host_mode = (not self.backends) or (not usable)

    def model_for(self, role: str) -> dict:
        entry = self.roles.get(role) or self.roles.get("default") or {}
        if not entry:
            if self.host_mode:
                raise ProviderError("host_mode: no provider configured (kernel delegates LLM work to host agent)")
            raise ProviderError(f"role '{role}' unmapped in kernel/config/providers.json")
        return entry

    def _persist(self, rec: CallRecord) -> None:
        """Append one usage row to the workspace ledger.

        A disk failure must never kill the LLM call — but it must never be
        silent either (gate_all's UNPROTECTED lesson: a guarantee that did
        not run must not read as a guarantee that passed): it is counted on
        the instance and reported on stderr.
        """
        if self.workspace is None:
            return
        try:
            append_usage(self.workspace, rec.as_dict())
        except OSError as e:
            self.persist_failures += 1
            print(f"[sciforge] usage persist failed "
                  f"({usage_log_path(self.workspace)}): {e}", file=sys.stderr)

    def _cost(self, backend: str, model: str, rec: CallRecord,
              *, cache_creation_tokens: int = 0) -> float:
        price = self.pricing.get(f"{model}") or self.pricing.get(backend, {})
        if isinstance(price, (int, float)):  # flat $/Mtok symmetric
            return (rec.input_tokens + rec.output_tokens) / 1e6 * price
        i = price.get("input", 0.0)
        o = price.get("output", 0.0)
        c = price.get("cache_read", i * 0.1)
        w = price.get("cache_write", i * 1.25)
        return (rec.input_tokens * i + rec.output_tokens * o
                + (rec.cached_tokens or 0) * c
                + max(0, int(cache_creation_tokens or 0)) * w) / 1e6

    def complete(self, role: str, system: str, prompt: str, *,
                 max_tokens: int = 4096, temperature: float = 0.3,
                 retries: int = 2, backoff: float = 1.0,
                 json_schema: dict | None = None) -> tuple[str, CallRecord]:
        """Single completion with retries+backoff. Retries count toward CallRecord.retries."""
        if self.host_mode:
            raise ProviderError("host_mode active: LLM work belongs to the host agent, not providers.complete()")
        entry = self.model_for(role)
        backend_name = entry["backend"]; model = entry["model"]
        backend = self.backends[backend_name]
        base = backend["base_url"].rstrip("/")
        key_env = backend.get("api_key_env", "")
        key = os.environ.get(key_env, "") if key_env else ""
        if backend_name == "anthropic" and not key and not os.environ.get("ANTHROPIC_API_KEY"):
            # Claude Code login sets proxy-managed keys; direct API needs ANTHROPIC_API_KEY.
            raise ProviderError(f"backend {backend_name}: set {key_env or 'ANTHROPIC_API_KEY'}")
        last_err: Exception | None = None
        schema = json_schema  # gateways lacking forced tool_choice => degrade to plain JSON ask
        use_cache = os.environ.get("SCIFORGE_DISABLE_PROMPT_CACHE", "").strip() != "1"
        key_limited = model.lower()
        lim = _limiter.limiter()
        for attempt in range(retries + 1):
            try:
                try:
                    lim.acquire(key_limited, timeout_s=120)
                except TimeoutError as te:
                    raise ProviderError(f"rate-limit queue: {te}") from te
                text, usage = self._raw_call(self._protocol(backend_name), base, key,
                                              model, system, prompt,
                                              max_tokens, temperature, schema,
                                              use_cache=use_cache)
                rec = CallRecord(role=role, backend=backend_name, model=model,
                                 input_tokens=usage.get("input_tokens", 0),
                                 output_tokens=usage.get("output_tokens", 0),
                                 cached_tokens=usage.get("cached_tokens", 0),
                                 latency_s=0.0, ok=True, retries=attempt, ts=time.time())
                rec.cost_usd = self._cost(
                    backend_name, model, rec,
                    cache_creation_tokens=usage.get("cache_creation_tokens", 0),
                )
                self.total_cost += rec.cost_usd
                rec.latency_s = usage.pop("_latency", 0.0)
                self.usage_log.append(rec.as_dict())
                self._persist(rec)
                return text, rec
            except (urllib.error.URLError, urllib.error.HTTPError, TimeoutError, json.JSONDecodeError) as e:
                last_err = e
                if isinstance(e, urllib.error.HTTPError) and e.code == 429:
                    # upstream told us to back off -> global cooldown for this key
                    ra = None
                    try:
                        ra = float(e.headers.get("retry-after", "")) or None
                    except (ValueError, AttributeError):
                        ra = None
                    lim.report_upstream_429(key_limited, retry_after_s=ra)
                if isinstance(e, urllib.error.HTTPError) and e.code in (400, 422):
                    if schema is not None:
                        # gateway rejected forced tool_choice / response_format: degrade
                        # to plain-prompt JSON (instructed in the prompt tail) and retry once
                        schema = None
                        prompt_tail = "\n\nReply ONLY a single JSON object, no prose."
                        if prompt_tail not in prompt:
                            prompt = prompt + prompt_tail
                        continue
                    if use_cache and self._protocol(backend_name) == "anthropic" and len(system) >= 1024:
                        # proxy/gateway rejected ephemeral cache_control block: degrade cleanly
                        use_cache = False
                        continue
                if attempt < retries:
                    time.sleep(backoff * (2 ** attempt) + random.uniform(0, 0.5))
                    continue
        rec = CallRecord(role=role, backend=backend_name, model=model, input_tokens=0,
                         output_tokens=0, cached_tokens=0, latency_s=0.0, cost_usd=0.0,
                         ok=False, retries=retries, ts=time.time())
        self.usage_log.append(rec.as_dict())
        self._persist(rec)  # a failed call is also budget spent: it must be countable
        raise ProviderError(f"role={role} backend={backend_name} failed after {retries} retries: {last_err}")

    def _protocol(self, backend_name: str) -> str:
        """Wire protocol for a backend: explicit `protocol`, else by name.

        The name used to be the only signal, so any backend not literally
        called "anthropic" was driven with the OpenAI schema. A heterogeneous
        panel needs several Anthropic-protocol backends under distinct names
        (one per gateway provider id); those silently POSTed /chat/completions
        and 404'd. Declaring `protocol` keeps the routing explicit while
        existing configs keep working unchanged.
        """
        be = self.backends.get(backend_name)
        if isinstance(be, dict):
            proto = str(be.get("protocol") or "").lower()
            if proto in ("anthropic", "openai"):
                return proto
        return "anthropic" if backend_name == "anthropic" else "openai"

    def _raw_call(self, name, base, key, model, system, prompt, max_tokens, temperature, json_schema,
                  *, use_cache: bool = True):
        t0 = time.time()
        if name == "anthropic":
            cache_sys = (
                use_cache
                and len(system) >= 1024
                and os.environ.get("SCIFORGE_DISABLE_PROMPT_CACHE", "").strip() != "1"
            )
            sys_payload = (
                [{"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}]
                if cache_sys else system
            )
            body = {"model": model, "max_tokens": max_tokens, "temperature": temperature,
                    "system": sys_payload, "messages": [{"role": "user", "content": prompt}]}
            if json_schema:
                body["tools"] = [{"name": "structured_output", "description": "Return the final answer as validated JSON.",
                                  "input_schema": json_schema}]
                body["tool_choice"] = {"type": "tool", "name": "structured_output"}
            headers = {"content-type": "application/json",
                       "x-api-key": key or os.environ.get("ANTHROPIC_API_KEY", ""),
                       "anthropic-version": "2023-06-01"}
            req = urllib.request.Request(f"{base}/v1/messages", data=json.dumps(body).encode(), headers=headers)
            with urllib.request.urlopen(req, timeout=600) as r:
                data = json.loads(r.read())
            text = _anthropic_text(data.get("content") or [])
            u = data.get("usage", {})
            usage = {"input_tokens": u.get("input_tokens", 0),
                     "output_tokens": u.get("output_tokens", 0),
                     "cached_tokens": u.get("cache_read_input_tokens", 0),
                     "cache_creation_tokens": u.get("cache_creation_input_tokens", 0)}
        else:  # openai-compatible (openai, deepseek, gemini-openai, ollama, vllm, any base_url)
            msgs = [{"role": "system", "content": system}, {"role": "user", "content": prompt}]
            body = {"model": model, "messages": msgs, "max_tokens": max_tokens}
            mlow = str(model or "").lower()
            if not (mlow.startswith(("o1", "o3", "o4")) or mlow == "deepseek-reasoner"):
                body["temperature"] = temperature
            if json_schema:
                body["response_format"] = {"type": "json_object"}
            headers = {"content-type": "application/json"}
            if key:
                headers["authorization"] = f"Bearer {key}"
            req = urllib.request.Request(f"{base}/chat/completions", data=json.dumps(body).encode(), headers=headers)
            with urllib.request.urlopen(req, timeout=600) as r:
                data = json.loads(r.read())
            msg = data["choices"][0]["message"]
            text = msg.get("content") or ""
            u = data.get("usage", {})
            details = u.get("prompt_tokens_details") or {}
            cached = u.get("prompt_cache_hit_tokens")
            if cached is None:
                cached = details.get("cached_tokens", 0)
            usage = {"input_tokens": u.get("prompt_tokens", 0),
                     "output_tokens": u.get("completion_tokens", 0),
                     "cached_tokens": cached or 0}
        usage["_latency"] = round(time.time() - t0, 3)
        return text, usage
