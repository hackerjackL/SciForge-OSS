"""Run state + event-sourcing for the SciForge kernel (S01/S02).

The event log (.sciforge/events.ndjson) is the durable truth; RUNSTATE.json is
a derived snapshot rewritten at every boundary. A crashed run recovers by
replaying events: status interrupted -> resume from next_action. This mirrors
ScienceDiscovery's events.ndjson + `interrupted` lifecycle and DeepScientist's
replayable quest state, but for our 26-node DAG.

Stdlib only. Every event carries: seq, ts, phase, kind, payload.

v1.7.4 integrity + performance:
  - Events written by this module carry a sha256 hash chain (`prev_hash` +
    `hash` over seq/ts/phase/kind/payload/prev_hash). A same-user agent can no
    longer advance the pipeline by appending a bare `checkpoint_cleared` /
    `phase_done` line: the chain check detects the forged/missing link and
    `recover()` refuses to trust the log. Legacy logs (pre-v1.7.4, no chain
    fields) are recognised explicitly and still replay (marked `legacy`);
    chain-less events are never mistaken for a break. This is tamper-EVIDENT,
    not tamper-proof: no secret is involved, so a determined agent that
    rewrites the whole file with a recomputed chain is out of this threat
    model (same uid; the same agent could patch this source file).

v1.8.0 integrity levels (the full statement of what each level does and does
not resist lives in the block just below GENESIS_HASH -- read it before
touching any of this):
  - The chain digest is selectable between three levels and ONLY three:
    `unkeyed` (sha256; the v1.7.4 behaviour; the default), `keyed_workspace`
    (HMAC-SHA256 under <ws>/.sciforge/EVENT_KEY, mode 0600) and `keyed_env`
    (HMAC-SHA256 under $SCIFORGE_EVENT_KEY; preferred, because the key never
    lands on the workspace disk). A keyed event carries `hash_alg` plus a
    non-secret `key_id`, and both are committed into its digest.
  - Every run reports the level it is ACTUALLY at: verify_chain() and
    integrity() return `keyed` / `key_level` / `key_id` / `key_source` /
    `log_keyed` next to the unchanged v1.7.4 keys. A run with no key material
    keeps working and reports `keyed: false` -- "unmeasured" must never be
    dressed up as "protected".
  - A log's level is fixed by its first chained event and never changes
    afterwards; re-keying a log that already carries unkeyed links would
    manufacture exactly the mixed log that verification rejects.
  - HMAC does not defeat a same-uid attacker who can read the key. It
    separates "can append to the log" from "knows the key", which is real
    resistance against a process that cannot read the key. Nothing here is
    tamper-proof and nothing here may be described as unforgeable.
  - `replay()` is incremental: it keeps the parsed event list and the file
    offset in memory and only reads/parses the newly appended tail. A
    truncated/replaced file invalidates the offset and falls back to a full
    re-read; a torn final line is skipped (and left pending) exactly as the
    old full-scan code did.
"""
from __future__ import annotations

import atexit
import contextlib
import hashlib
import hmac
import json
import os
import secrets
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path

try:  # POSIX advisory locks; the primary atomicity mechanism
    import fcntl as _fcntl
except ImportError:  # Windows
    _fcntl = None


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


# Fixed anchor for the first chained event (conventional all-zero digest).
GENESIS_HASH = "0" * 64

# The fields an event's own hash commits to. `hash` is excluded (it is the
# digest itself); everything else that identifies the event is covered.
# Deliberately NOT extended by the keyed levels: `event_hash()` must stay
# byte-identical to what v1.7.4 wrote, or every existing unkeyed log would
# stop verifying. The keyed extras are added conditionally in
# `_canonical_core()` instead.
_HASHED_FIELDS = ("seq", "ts", "phase", "kind", "payload", "prev_hash")

# Stable-prefix tamper tripwire. The prefix digest is what makes `_sync()`
# notice that already-consumed bytes were rewritten in place — the tail-only
# read would otherwise never look at them again, so a chain break there would
# go unreported until some *other* process replayed the log.
#
# Re-digesting the whole prefix on every emit is O(prefix) per event, i.e.
# quadratic over a run (measured: 20k emits, 46s vs 1.8s capped). So the full
# re-digest is bounded — see `_verify_prefix()` for exactly what is checked how
# often, and for why the bound delays detection without creating a region the
# chain check cannot see.
_TAIL_BLOCK = 4096            # re-digested on every sync (constant cost)
_VERIFY_STRIDE = 256 * 1024   # min log growth between full-prefix re-digests
_VERIFY_EVERY_SYNCS = 64      # min syncs between them (keeps short logs covered)


# ---------------------------------------------------------------------------
# v1.8.0 -- event-log integrity levels
# ---------------------------------------------------------------------------
# Three levels, and only three. There is no fourth, stronger level to graduate
# to, and no level may be reported as more than it is.
#
#   unkeyed          No key material. Digest = sha256 over the committed
#                    fields (exactly the v1.7.4 computation). Real
#                    resistance: tamper-EVIDENT only -- anybody can recompute
#                    the whole chain, so this level must never be described as
#                    protected. It is the default and it is what a run gets
#                    when no key is configured.
#
#   keyed_workspace  Key = <ws>/.sciforge/EVENT_KEY, created mode 0600.
#                    Digest = HMAC-SHA256 over the same committed fields.
#                    Real resistance: a process that can write the log but
#                    cannot read that file fails every digest it writes.
#
#   keyed_env        Key = the SCIFORGE_EVENT_KEY environment variable.
#                    Same digest. Preferred: the key never lands on the
#                    workspace disk, so it is not carried along by workspace
#                    copies, archives or tarballs. Degradation is explicit --
#                    an unset/blank variable means `unkeyed`, disclosed as
#                    such, never silently upgraded.
#
# WHAT HMAC BUYS, AND WHAT IT DOES NOT BUY.
#   HMAC cannot defeat a same-uid attacker who can read the key. If the key
#   material is reachable from the same account, then whoever can rewrite the
#   log can usually read the key too (and the same agent could patch this
#   source file, or just read the variable out of /proc). What HMAC actually
#   buys is the separation of two abilities that used to be one -- "can append
#   to events.ndjson" versus "knows the key" -- and that separation is real
#   resistance against a process that cannot read the key: a different uid, or
#   a permission-restricted agent process, can still rewrite the file but
#   cannot produce a digest that verifies. Nothing in this module is
#   tamper-proof; no comment, docstring, report or artifact may call these
#   levels unforgeable, and none of them claims to have defeated a same-uid
#   attacker.
#
# KEY ROTATION IS NOT SUPPORTED.
#   The key id is committed into every event's digest, so replacing the key
#   invalidates the chain from the first event written under the old one:
#   there is no overlap window, no dual-key verification and no re-signing
#   path. Rotating therefore means starting a new workspace (or accepting
#   that the old log becomes unverifiable and is reported as such). Supporting
#   rotation is a protocol change (a key schedule in every event), not a flag.
#
# KEY MATERIAL NEVER APPEARS IN OUTPUT.
#   Raw key bytes live only inside `_KeyContext`. They are never logged, never
#   interpolated into an exception message, never written into an artifact and
#   never returned by verify_chain()/integrity(). The only key derivative that
#   leaves this module is `key_id`: a truncated HMAC fingerprint whose only job
#   is to tell "wrong key" apart from "no key". It is one-way and it is not
#   the key.
# ---------------------------------------------------------------------------

EVENT_KEY_ENV_VAR = "SCIFORGE_EVENT_KEY"
EVENT_KEY_FILENAME = "EVENT_KEY"
EVENT_LEVEL_FILENAME = "EVENT_LEVEL.json"
HASH_ALG_HMAC = "hmac-sha256"

# Domain-separation label for the key fingerprint. Changing it changes every
# key_id, which (per the no-rotation note above) invalidates existing logs.
_KEY_ID_LABEL = b"sciforge-event-log-key-id/v1"
_KEY_ID_LEN = 16

# Break reasons shared by the fresh scan (_verify_events) and the incremental
# path (_absorb/_check_link) so both report byte-identical strings. None of
# them contains key material.
_REASON_UNSUPPORTED_ALG = "unsupported hash_alg (only hmac-sha256 is defined)"
_REASON_NO_KEY = ("keyed log but no key material is available to this process; "
                  "refusing to report an unverifiable log as verified")
_REASON_KEY_MISMATCH = ("key id mismatch (a different key signed this log; "
                        "rotation is not supported)")
_REASON_DOWNGRADE = ("unkeyed log in a workspace pinned to a keyed level "
                     "(downgrade)")
_REASON_PINNED_LEGACY = ("chainless legacy log in a workspace pinned to a keyed "
                         "level (chain fields stripped)")
_REASON_MIXED_LEVELS = "mixed keyed/unkeyed events in one log"
_REASON_WIPED = ("pinned keyed workspace has an empty event log (the log was "
                 "wiped or truncated to nothing)")


def key_id_of(key: bytes) -> str:
    """Non-secret fingerprint of a key (16 hex chars).

    One-way (HMAC under the key itself), so it is safe to put in a break
    reason, an integrity report or a sidecar file. It exists so that "wrong
    key" is distinguishable from "no key" without ever disclosing the key.
    """
    return hmac.new(key, _KEY_ID_LABEL, hashlib.sha256).hexdigest()[:_KEY_ID_LEN]


class _KeyContext:
    """Resolved key material for one process + one workspace.

    `key` is the only place raw key bytes live in this module. Nothing here is
    ever stringified into a log line, an exception or an artifact: `key_id` is
    a fingerprint, not the key.
    """

    __slots__ = ("level", "source", "key", "key_id")

    def __init__(self, level: str = "unkeyed", source: str | None = None,
                 key: bytes | None = None):
        self.level = level
        self.source = source
        self.key = key
        self.key_id = key_id_of(key) if key else None

    @property
    def keyed(self) -> bool:
        return self.key is not None


def _clean_key_material(raw) -> bytes | None:
    """Normalise key material to bytes; None when it carries nothing at all.

    Surrounding whitespace is stripped (a trailing newline in EVENT_KEY, or a
    shell-quoted value, must not become part of the key). A blank value is
    treated as absent rather than as a weak key, so the run degrades to
    `unkeyed` and says so.
    """
    if isinstance(raw, bytes):
        raw = raw.decode("utf-8", errors="replace")
    if not isinstance(raw, str):
        return None
    text = raw.strip()
    return text.encode("utf-8") if text else None


def resolve_key(ws: Path | None = None,
                env: dict | None = None) -> _KeyContext:
    """Resolve the key material this process holds for one workspace.

    Precedence: the environment variable wins over the workspace file, because
    `keyed_env` is the preferred level (the key never touches the disk). A
    variable that is set but blank is treated as unset, and the workspace file
    is then consulted. When neither yields material the result is the
    `unkeyed` context, which every caller reports honestly.
    """
    env = os.environ if env is None else env
    raw_env = env.get(EVENT_KEY_ENV_VAR)
    if raw_env is not None:
        key = _clean_key_material(raw_env)
        if key is not None:
            return _KeyContext("keyed_env", "env", key)
    if ws is not None:
        try:
            key = _clean_key_material(
                (Path(ws) / ".sciforge" / EVENT_KEY_FILENAME).read_bytes())
        except OSError:
            key = None
        if key is not None:
            return _KeyContext("keyed_workspace", "workspace_file", key)
    return _KeyContext()


def _event_keyed(ev: dict) -> bool:
    """True when this event carries a keyed digest."""
    return ev.get("hash_alg") == HASH_ALG_HMAC


def _canonical_core(ev: dict, keyed: bool) -> dict:
    """The committed fields of one event, key order independent.

    With keyed=True the algorithm and the key fingerprint join the core, so an
    attacker cannot flip a keyed event to unkeyed (or onto another key)
    without invalidating the very digest they would have to recompute. With
    keyed=False the result is byte-identical to the pre-v1.8.0 core, which is
    what keeps every existing unkeyed log verifiable.
    """
    core = {k: ev.get(k) for k in _HASHED_FIELDS}
    if core.get("payload") is None:
        core["payload"] = {}
    if keyed:
        core["hash_alg"] = HASH_ALG_HMAC
        core["key_id"] = ev.get("key_id")
    return core


def _canonical_blob(ev: dict, keyed: bool) -> bytes:
    return json.dumps(_canonical_core(ev, keyed), sort_keys=True,
                      separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def event_hash(ev: dict) -> str:
    """Unkeyed digest of an event's committed fields (key order independent).

    This is the `unkeyed`-level digest and its output is byte-identical to
    what pre-v1.8.0 wrote, so an unkeyed log stays verifiable forever. For a
    keyed event use `event_digest()`: calling this on one returns the unkeyed
    digest of the same fields, which is NOT the stored `hash` and verifies
    nothing.
    """
    return hashlib.sha256(_canonical_blob(ev, keyed=False)).hexdigest()


def event_digest(ev: dict, key: bytes | None) -> str:
    """Digest of one event at the level `key` selects (None => unkeyed)."""
    blob = _canonical_blob(ev, keyed=key is not None)
    if key is None:
        return hashlib.sha256(blob).hexdigest()
    return hmac.new(key, blob, hashlib.sha256).hexdigest()


class EventChainError(RuntimeError):
    """A chained event log failed verification (forgery / tampering).

    Only non-secret fields are interpolated into the message (position, seq,
    reason). Key material is never part of the integrity dict, so it cannot
    reach this string; `key_id`, which is, is a one-way fingerprint.
    """

    def __init__(self, integrity: dict):
        self.integrity = integrity or {}
        at = self.integrity.get("broken_at")
        where = (f" at index {at} (seq {self.integrity.get('broken_seq')})"
                 if at is not None else "")
        super().__init__(
            f"event log hash chain broken{where}: "
            f"{self.integrity.get('reason')}")


def _seq_of(ev: dict):
    try:
        return int(ev.get("seq"))
    except (TypeError, ValueError):
        return None


def _parse_event_lines(raw: bytes) -> list[dict]:
    """All parseable events from raw NDJSON bytes (torn lines skipped)."""
    out: list[dict] = []
    for line in raw.split(b"\n"):
        text = line.strip()
        if not text:
            continue
        try:
            ev = json.loads(text.decode("utf-8", errors="replace"))
        except (json.JSONDecodeError, UnicodeDecodeError):
            continue  # torn write during crash; skip, keep replaying
        if isinstance(ev, dict):
            out.append(ev)
    return out


def _verify_events(events: list[dict], ctx: "_KeyContext | None" = None,
                   pinned: bool = False) -> dict:
    """Validate a parsed event sequence. Pure; used by verify_chain().

    Returns ok/legacy/total/broken_at(0-based index)/broken_seq/reason/head_hash
    -- the pre-v1.8.0 contract, unchanged, no key removed -- plus the
    integrity-level report: keyed/key_level/key_id/key_source/log_keyed.

    A log with NO chain fields anywhere is a legitimate legacy log (pre-v1.7.4)
    and verifies as `legacy: True, ok: True`, unless this workspace is pinned
    to a keyed level, in which case the chain was stripped and that is a break.
    Once chain fields appear, every event must carry a valid link — a
    missing/mismatched link, or a chainless event after a chained one, is a
    break (first one reported).

    v1.8.0: `ctx` is the key material this process holds and `pinned` says
    whether this workspace's log is pinned to a keyed level (see
    EventLog._pinned_keyed). The log's level is read off its first chained
    event and must be honoured: a keyed log with no key here, or under a
    different key, is NOT reported as ok, and an unkeyed log in a pinned
    workspace is a downgrade, not a legacy run.
    """
    ctx = ctx if ctx is not None else _KeyContext()
    out = {"ok": True, "legacy": False, "total": len(events),
           "broken_at": None, "broken_seq": None, "reason": "",
           "head_hash": GENESIS_HASH,
           # ---- v1.8.0 integrity-level report (additive) ----
           "keyed": False, "key_level": "unkeyed", "key_id": None,
           "key_source": ctx.source, "log_keyed": False}
    if not events:
        # Nothing was measured, so nothing may be reported as keyed. The
        # available material is still disclosed through `key_source`. A pinned
        # workspace with an empty log is the one exception: the pin is only
        # written together with a keyed event, so "pin present, log empty"
        # means the log was wiped -- the cheapest attack there is, and the one
        # the old (pinless) design could not see at all.
        if pinned:
            out.update(ok=False, reason=_REASON_WIPED)
        return out
    if not any(("prev_hash" in e) or ("hash" in e) for e in events):
        out["legacy"] = True
        if pinned:
            out.update(ok=False, broken_at=0, broken_seq=_seq_of(events[0]),
                       reason=_REASON_PINNED_LEGACY)
        return out
    # The first chained event fixes the log's integrity level for good.
    first = events[0]
    log_keyed = _event_keyed(first)
    # Reported before any early return: "this log IS keyed" and "this process
    # could not verify it" are two different facts and must not collapse.
    out["log_keyed"] = log_keyed
    reject = None
    if "hash_alg" in first and not log_keyed:
        reject = _REASON_UNSUPPORTED_ALG
    elif log_keyed and not ctx.keyed:
        reject = _REASON_NO_KEY
    elif log_keyed and first.get("key_id") != ctx.key_id:
        reject = _REASON_KEY_MISMATCH
    elif not log_keyed and pinned:
        reject = _REASON_DOWNGRADE
    if reject is not None:
        out.update(ok=False, broken_at=0, broken_seq=_seq_of(first),
                   reason=reject)
        return out
    if log_keyed:
        out.update(keyed=True, key_level=ctx.level, key_id=ctx.key_id)
    key = ctx.key if log_keyed else None
    prev = GENESIS_HASH
    for i, ev in enumerate(events):
        if "prev_hash" not in ev or "hash" not in ev:
            out.update(ok=False, broken_at=i, broken_seq=_seq_of(ev),
                       reason="chain fields missing (mixed or forged event)")
            return out
        if ev.get("prev_hash") != prev:
            out.update(ok=False, broken_at=i, broken_seq=_seq_of(ev),
                       reason="prev_hash mismatch (event inserted/reordered)")
            return out
        if _event_keyed(ev) != log_keyed:
            out.update(ok=False, broken_at=i, broken_seq=_seq_of(ev),
                       reason=_REASON_MIXED_LEVELS)
            return out
        if "hash_alg" in ev and not log_keyed:
            out.update(ok=False, broken_at=i, broken_seq=_seq_of(ev),
                       reason=_REASON_UNSUPPORTED_ALG)
            return out
        if log_keyed and ev.get("key_id") != ctx.key_id:
            out.update(ok=False, broken_at=i, broken_seq=_seq_of(ev),
                       reason=_REASON_KEY_MISMATCH)
            return out
        if event_digest(ev, key) != ev.get("hash"):
            out.update(ok=False, broken_at=i, broken_seq=_seq_of(ev),
                       reason="event hash mismatch (content tampered)")
            return out
        prev = ev["hash"]
    out["head_hash"] = prev
    return out


class EventLog:
    """Append-only NDJSON event stream; replay = authoritative state rebuild.

    Incremental: the parsed events + byte offset are cached per instance, so
    replay() only reads the tail appended since the previous call. Instances
    never share mutable state — two EventLogs on the same file each track their
    own offset and re-synchronise from disk before every emit/replay.
    """

    def __init__(self, ws: Path):
        self.ws = Path(ws)
        self.path = self.ws / ".sciforge" / "events.ndjson"
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._thread_lock = threading.RLock()
        self._key = _KeyContext()
        self._pin_cache = None
        self._parse_count = 0  # test/diagnostics: cumulative, survives resets
        self._reset()
        self._sync()

    # ---- internal cache ----
    def _reset(self) -> None:
        self._events: list[dict] = []
        self._seq = 0
        self._offset = 0
        self._file_id = None
        self._prefix_len = 0
        self._prefix_sig = None
        # Incremental prefix fingerprint: the hasher has absorbed exactly
        # `_prefix_len` bytes of the log as first read from disk. `_tail_buf` is
        # the last `_TAIL_BLOCK` of those bytes (the part re-checked on every
        # sync, digested as `_tail_sig`), and `_verified_len` /
        # `_syncs_since_full` pace the full re-digest. All cache, rebuilt from
        # disk.
        self._prefix_hasher = hashlib.sha256()
        self._tail_buf = b""
        self._tail_sig = hashlib.sha256(b"").hexdigest()
        self._verified_len = 0
        self._syncs_since_full = 0
        self._head_hash = GENESIS_HASH
        self._legacy = False
        self._chain_ok = True
        self._broken_at = None
        self._broken_seq = None
        self._break_reason = ""
        # v1.8.0: the integrity level of THIS log, fixed by its first chained
        # event. `_key` is deliberately NOT reset here -- it is resolved from
        # the process/workspace on every _sync(), and clearing it here would
        # make a mid-sync reset (file replaced) blind to a keyed log.
        self._log_keyed = False
        self._log_key_id = None
        self._chain_started = False

    def _mark_broken(self, idx: int, ev: dict, reason: str) -> None:
        if self._chain_ok:  # report the FIRST break only
            self._chain_ok = False
            self._broken_at = idx
            self._broken_seq = _seq_of(ev)
            self._break_reason = reason

    def _pinned_keyed(self) -> bool:
        """True when this workspace's event log is pinned to a keyed level.

        The pin is a sidecar (EVENT_LEVEL.json) written once, when the first
        keyed event lands. It is the only thing that makes a whole-file
        rewrite DOWN to an unkeyed chain detectable: once the attacker has
        rewritten every line, the log itself can no longer say "I used to be
        keyed", so something outside the log has to. It is a speed bump, not a
        wall -- anyone who can delete files under .sciforge/ can delete the
        pin -- and it is documented as exactly that, not as a proof.
        """
        path = self.path.parent / EVENT_LEVEL_FILENAME
        try:
            st = path.stat()
        except OSError:
            self._pin_cache = None
            return False
        ident = (st.st_mtime_ns, st.st_size)
        if self._pin_cache is not None and self._pin_cache[0] == ident:
            return self._pin_cache[1]
        pinned = False
        try:
            doc = json.loads(path.read_text())
        except (OSError, ValueError, UnicodeDecodeError):
            doc = None
        if isinstance(doc, dict):
            pinned = str(doc.get("level") or "").startswith("keyed")
        self._pin_cache = (ident, pinned)
        return pinned

    def _write_pin(self) -> None:
        """Pin this workspace's event log to a keyed level (see _pinned_keyed).

        Written once, atomically, while holding the write lock. Only the level
        and the non-secret key id go in -- never key material.
        """
        path = self.path.parent / EVENT_LEVEL_FILENAME
        doc = {"level": self._key.level, "key_id": self._key.key_id,
               "pinned_at": time.time(), "writer": "sciforge.state v1.8.0",
               "note": "this workspace's event log is keyed; an unkeyed or "
                       "chainless log here is a downgrade, not a legacy run"}
        tmp = path.parent / f"{path.name}.{os.getpid()}.tmp"
        try:
            tmp.write_text(json.dumps(doc, indent=2), encoding="utf-8")
            os.chmod(tmp, 0o600)
            os.replace(tmp, path)
        except OSError:
            try:
                tmp.unlink()
            except OSError:
                pass

    def _level_reject(self, idx: int, ev: dict) -> str | None:
        """Why the first chained event's integrity level is unacceptable."""
        if "hash_alg" in ev and not _event_keyed(ev):
            return _REASON_UNSUPPORTED_ALG
        if self._log_keyed:
            if not self._key.keyed:
                return _REASON_NO_KEY
            if ev.get("key_id") != self._key.key_id:
                return _REASON_KEY_MISMATCH
            return None
        if self._pinned_keyed():
            return _REASON_DOWNGRADE
        return None

    def _check_link(self, idx: int, ev: dict) -> None:
        """Verify one chained event against the running head (level aware)."""
        if "prev_hash" not in ev or "hash" not in ev:
            self._mark_broken(idx, ev,
                              "chain fields missing (mixed or forged event)")
            return
        if ev.get("prev_hash") != self._head_hash:
            self._mark_broken(idx, ev,
                              "prev_hash mismatch (event inserted/reordered)")
            return
        if _event_keyed(ev) != self._log_keyed:
            self._mark_broken(idx, ev, _REASON_MIXED_LEVELS)
            return
        if "hash_alg" in ev and not self._log_keyed:
            self._mark_broken(idx, ev, _REASON_UNSUPPORTED_ALG)
            return
        if self._log_keyed and ev.get("key_id") != self._key.key_id:
            self._mark_broken(idx, ev, _REASON_KEY_MISMATCH)
            return
        key = self._key.key if self._log_keyed else None
        if event_digest(ev, key) != ev.get("hash"):
            self._mark_broken(idx, ev,
                              "event hash mismatch (content tampered)")

    def _absorb(self, ev: dict) -> None:
        """Append one parsed event to the cache and extend the chain state."""
        idx = len(self._events)
        self._events.append(ev)
        self._parse_count += 1
        seq = _seq_of(ev)
        if seq is not None:
            self._seq = max(self._seq, seq)
        chained = ("prev_hash" in ev) or ("hash" in ev)
        if idx == 0 and not chained:
            self._legacy = True
            self._head_hash = GENESIS_HASH
            if self._pinned_keyed():
                # A chainless log in a pinned workspace means the chain fields
                # were stripped, not that this is a pre-v1.7.4 run.
                self._mark_broken(idx, ev, _REASON_PINNED_LEGACY)
            return
        if self._legacy:
            if chained:
                self._mark_broken(idx, ev,
                                  "chained event appended to a legacy log")
            return
        if idx == 0:
            # First chained event: it fixes this log's integrity level.
            self._log_keyed = _event_keyed(ev)
            self._log_key_id = ev.get("key_id") if self._log_keyed else None
            reject = self._level_reject(idx, ev)
            if reject is not None:
                self._mark_broken(idx, ev, reject)
        self._chain_started = True
        self._check_link(idx, ev)
        if isinstance(ev.get("hash"), str):
            # Follow the stored link even after a break: subsequent events are
            # judged against what is on disk, not against our expectation.
            self._head_hash = ev["hash"]

    def _read_span(self, start: int, end: int) -> bytes | None:
        """Bytes [start, end) of the log, or None if unreadable.

        The single read primitive for the fingerprint machinery, so a test can
        count what the tripwire costs by wrapping this one method.
        """
        if end <= start:
            return b""
        try:
            with open(self.path, "rb") as f:
                f.seek(start)
                return f.read(end - start)
        except OSError:
            return None

    def _digest_span(self, start: int, end: int) -> str | None:
        """sha256 of bytes [start, end) of the log, or None if unreadable."""
        raw = self._read_span(start, end)
        return None if raw is None else hashlib.sha256(raw).hexdigest()

    def _prefix_signature(self, n: int):
        """sha256 of the first n bytes (n bounded by the consumed prefix)."""
        return self._digest_span(0, n)

    def _record_prefix(self) -> None:
        """Extend the stable-prefix fingerprint to cover `self._offset` bytes.

        Covers the whole consumed region, so an in-place rewrite anywhere
        inside it (not just the first 4096 bytes) is detectable. The hasher is
        extended IN PLACE rather than recomputed: each byte of the log is read
        and digested exactly once per instance, so appending N bytes costs
        O(N) in total instead of O(N) per emit. Recomputing from scratch here
        made emit() quadratic — 20k events took 46s where the capped version
        took 1.8s.

        The hasher is strictly forward-only and never re-absorbs a byte, so
        `_prefix_sig` always describes the log AS FIRST READ. A rewrite that
        lands after a byte was absorbed therefore shows up as a digest
        mismatch; a rewrite that lands before it was absorbed is caught by the
        chain check on the event itself. Neither path can launder the other.
        """
        if self._offset <= self._prefix_len:
            return
        # Absorb the whole span before committing any of it: advancing
        # `_prefix_len` and then bailing would leave it ahead of `_prefix_sig`,
        # and the next verification would compare a stale digest against a
        # longer read and reset for no reason.
        buf = bytearray()
        while len(buf) < self._offset - self._prefix_len:
            chunk = self._read_span(self._prefix_len + len(buf), self._offset)
            if not chunk:
                return          # file shrank underneath us; _sync resets
            buf += chunk
        self._prefix_hasher.update(buf)
        self._prefix_len = self._offset
        # Rolling tail buffer: the last _TAIL_BLOCK bytes of the region we have
        # fingerprinted. Maintaining it here means the always-checked tail
        # digest costs no read of its own.
        self._tail_buf = (self._tail_buf + buf)[-_TAIL_BLOCK:]
        self._prefix_sig = self._prefix_hasher.hexdigest()
        self._tail_sig = hashlib.sha256(self._tail_buf).hexdigest()

    def _verify_prefix(self) -> bool:
        """Re-digest the recorded prefix; False means it was rewritten.

        A full re-digest is O(prefix), so doing it on every emit is what made
        emit() quadratic. The re-digest is therefore bounded, and the tail
        block — where an edit to the event just written lands — is re-digested
        on EVERY sync for a constant cost.

        The full pass fires when EITHER bound trips, whichever comes first:
        the log has grown by `_VERIFY_STRIDE` bytes, or `_VERIFY_EVERY_SYNCS`
        syncs have passed. The byte bound alone would leave a short log (one
        that never reaches the stride) permanently unverified past its tail,
        so the sync bound is what keeps small runs covered.

        Detection latency for an edit deeper in the log is therefore bounded by
        `_VERIFY_STRIDE` bytes of appends or `_VERIFY_EVERY_SYNCS` syncs. A
        fresh reader — `recover()`, an auditor, the next process — always
        replays from offset 0 and re-checks every chain link, so it is not
        subject to the bound; the rate limit delays in-process detection, it
        does not create a region the chain check cannot see.
        """
        if self._digest_span(max(0, self._prefix_len - _TAIL_BLOCK),
                             self._prefix_len) != self._tail_sig:
            return False
        self._syncs_since_full += 1
        if (self._prefix_len - self._verified_len < _VERIFY_STRIDE
                and self._syncs_since_full < _VERIFY_EVERY_SYNCS):
            return True
        self._syncs_since_full = 0
        if self._prefix_signature(self._prefix_len) != self._prefix_sig:
            return False
        self._verified_len = self._prefix_len
        return True

    def _sync(self) -> list[dict]:
        """Read and absorb only the file tail appended since the last call."""
        # Resolved here (not cached across calls) so that a key that appears,
        # disappears or is corrected mid-process is honoured immediately, and
        # so a mid-sync _reset() can never leave us blind to a keyed log.
        self._key = resolve_key(self.ws)
        if not self.path.exists():
            if self._events or self._offset or self._file_id is not None:
                self._reset()
            return self._events
        try:
            st = self.path.stat()
        except OSError:
            return self._events
        ident = (st.st_dev, st.st_ino)
        reset = False
        if self._file_id is not None and ident != self._file_id:
            reset = True            # replaced (atomic rename / new inode)
        elif st.st_size < self._offset:
            reset = True            # truncated
        elif self._prefix_len and self._prefix_sig is not None:
            if not self._verify_prefix():
                reset = True        # consumed region rewritten in place
        if reset:
            self._file_id = None
            self._prefix_len = 0
            self._prefix_sig = None
            self._reset()
        if self._file_id is None:
            self._file_id = ident
        if st.st_size <= self._offset:
            self._record_prefix()
            return self._events
        with open(self.path, "rb") as f:
            f.seek(self._offset)
            chunk = f.read()
        pos = 0
        consumed = 0
        n = len(chunk)
        while pos < n:
            nl = chunk.find(b"\n", pos)
            has_nl = nl != -1
            end = (nl + 1) if has_nl else n
            raw = chunk[pos:nl] if has_nl else chunk[pos:]
            text = raw.decode("utf-8", errors="replace").strip()
            if not text:
                consumed = end
                pos = end
                continue
            try:
                ev = json.loads(text)
            except (json.JSONDecodeError, UnicodeDecodeError):
                consumed = end
                pos = end
                if not has_nl:
                    # Incomplete final line (crash mid-write): skip it but do
                    # NOT consume it, so a later completed write is still read.
                    consumed = chunk.rfind(b"\n", 0, n) + 1 if b"\n" in chunk else 0
                    break
                continue
            if isinstance(ev, dict):
                self._absorb(ev)
            consumed = end
            pos = end
        self._offset += consumed
        self._record_prefix()
        return self._events

    # ---- public API ----
    def emit(self, phase: str, kind: str, payload: dict | None = None) -> dict:
        """Append one event, serialised across processes.

        The read-compute-append sequence must be atomic: two writers that both
        sync to the same head each compute prev_hash from it and fork the chain.
        Measured with three concurrent writers: 121 events landed but the chain
        broke at seq 2 and 78 seq values were duplicated — which recover() then
        reports as a tampered log, blocking the run. daemon --workers N makes
        this reachable, so the whole sequence runs under an exclusive flock on
        a sidecar lock file (never on events.ndjson itself: appending through a
        locked handle would complicate the offset/inode tracking in _sync).
        """
        with self._thread_lock:
            with self._write_lock():
                return self._emit_locked(phase, kind, payload)

    @contextlib.contextmanager
    def _write_lock(self):
        """Exclusive cross-process write lock; a no-op where flock is absent.

        Windows has no fcntl; the O_EXCL workspace lock already serialises
        kernel drivers there, and a failed lock must not silently drop events,
        so we degrade to unserialised appends rather than raising.
        """
        if _fcntl is None:
            yield
            return
        lock_path = self.path.with_suffix(".ndjson.lock")
        fd = None
        try:
            fd = os.open(str(lock_path), os.O_CREAT | os.O_RDWR, 0o600)
            _fcntl.flock(fd, _fcntl.LOCK_EX)
        except OSError:
            if fd is not None:
                try:
                    os.close(fd)
                except OSError:
                    pass
            fd = None
        try:
            yield
        finally:
            if fd is not None:
                try:
                    _fcntl.flock(fd, _fcntl.LOCK_UN)
                finally:
                    os.close(fd)

    def _emit_keyed(self) -> bool:
        """Digest the event we are about to write with the key, or not.

        The level is decided by the FIRST chained event and never changes:
        keying a log that already carries unkeyed links would manufacture
        exactly the mixed log that verification rejects, and silently
        re-keying an existing unkeyed run would strand every reader that has
        no key. A legacy (chainless) log also stays chainless -- that is the
        documented pre-v1.7.4 compatibility path, and it must not gain a
        keyed suffix. So: key while the log has no chain yet (we are starting
        it) or while the chain it already has is keyed; never otherwise.
        """
        if self._legacy or not self._key.keyed:
            return False
        return self._log_keyed or not self._chain_started

    def _emit_locked(self, phase: str, kind: str, payload: dict | None) -> dict:
        self._sync()  # another instance may have appended since our last look
        if self._log_keyed and not (self._key.keyed
                                    and self._key.key_id == self._log_key_id):
            # Refuse to extend a ledger we cannot verify. Appending anyway
            # would either mix levels into the chain or, worse, add links
            # signed by a key nobody checking this log holds -- lengthening an
            # already-unverifiable log instead of stopping. The reason names
            # the key problem without disclosing any key material.
            raise EventChainError({
                "broken_at": None, "broken_seq": None,
                "reason": ("refusing to append to a keyed event log this "
                           "process cannot verify ("
                           + (_REASON_NO_KEY if not self._key.keyed
                              else _REASON_KEY_MISMATCH) + ")")})
        if not self._chain_ok:
            raise EventChainError({
                "broken_at": self._broken_at, "broken_seq": self._broken_seq,
                "reason": ("refusing to append onto a broken event chain ("
                           + str(self._break_reason or "broken") + ")")})
        self._seq += 1
        ev = {"seq": self._seq, "ts": time.time(), "phase": phase, "kind": kind,
              "payload": payload or {}}
        key = self._key.key if self._emit_keyed() else None
        starting_keyed = key is not None and not self._chain_started
        if not self._legacy:
            ev["prev_hash"] = self._head_hash
            if key is not None:
                ev["hash_alg"] = HASH_ALG_HMAC
                ev["key_id"] = self._key.key_id
                ev["hash"] = event_digest(ev, key)
            else:
                ev["hash"] = event_hash(ev)
        # A crashed writer may have left an unterminated fragment; terminate it
        # so this event starts on its own (invalid) line instead of being
        # concatenated into it. The fragment is skipped by replay either way.
        sep = ""
        try:
            if self.path.exists() and self.path.stat().st_size > 0:
                with open(self.path, "rb") as f:
                    f.seek(-1, os.SEEK_END)
                    if f.read(1) != b"\n":
                        sep = "\n"
        except OSError:
            sep = ""
        line = sep + json.dumps(ev, ensure_ascii=False) + "\n"
        with open(self.path, "a", encoding="utf-8") as f:
            f.write(line)
        if starting_keyed:
            # Pin the level only after the keyed event is durably on disk, so
            # a pin can never exist for a log that has no keyed link, and only
            # once per log (the level is immutable, so re-pinning is noise).
            self._write_pin()
        try:
            self._offset = self.path.stat().st_size
        except OSError:
            self._offset += len(line.encode("utf-8"))
        self._record_prefix()
        self._absorb(ev)
        return ev

    def replay(self, strict: bool = False):
        """All events (full list contract preserved); reads only the new tail.

        strict=True raises EventChainError instead of returning events from a
        chained log that failed verification.
        """
        with self._thread_lock:
            self._sync()
            ok, _reason = self._chain_verdict()
            if strict and not ok:
                raise EventChainError(self.integrity())
            return list(self._events)

    def _level_report(self, log_keyed: bool, log_key_id, ok: bool, legacy: bool,
                      total: int, broken_at, broken_seq, reason: str,
                      head_hash: str) -> dict:
        """Build an integrity report: the v1.7.4 keys plus the v1.8.0 level.

        `keyed` describes the LEVEL the log sits at and the key this process
        holds for it -- it says nothing about whether the chain verified. Read
        `ok` for the verdict: a keyed log under the right key that was then
        edited reports `keyed: true, ok: false`, which is exactly the
        distinction an operator needs ("this was a protected log and it was
        broken into"). Everything else (no key here, wrong key here, log not
        keyed) reports `keyed: false`, and `log_keyed` / `key_source` say
        which of those it was -- so "unmeasured" and "measured, then failed"
        never collapse into one another.
        """
        keyed = bool(log_keyed and self._key.keyed
                     and log_key_id == self._key.key_id)
        return {"ok": ok, "legacy": legacy, "total": total,
                "broken_at": broken_at, "broken_seq": broken_seq,
                "reason": reason, "head_hash": head_hash,
                # ---- v1.8.0 integrity-level report (additive) ----
                "keyed": keyed,
                "key_level": self._key.level if keyed else "unkeyed",
                "key_id": self._key.key_id if keyed else None,
                "key_source": self._key.source,
                "log_keyed": bool(log_keyed)}

    def _chain_verdict(self) -> tuple[bool, str]:
        """(ok, reason) for the cached state, including the level rules.

        The incremental cache cannot see an empty log through `_absorb` (there
        is nothing to absorb), so the pinned-wipe rule is applied here and in
        `_verify_events` -- the two must never disagree about the same file.
        """
        if not self._events and self._pinned_keyed():
            return False, _REASON_WIPED
        return self._chain_ok, self._break_reason

    def integrity(self) -> dict:
        """Cached chain state (updated by the incremental sync)."""
        with self._thread_lock:
            self._sync()
            ok, reason = self._chain_verdict()
            return self._level_report(self._log_keyed, self._log_key_id,
                                      ok, self._legacy,
                                      len(self._events), self._broken_at,
                                      self._broken_seq, reason,
                                      self._head_hash)

    def verify_chain(self) -> dict:
        """Authoritative fresh scan of the file on disk (not the cache)."""
        try:
            raw = self.path.read_bytes()
        except OSError:
            raw = b""
        # The key is re-resolved per call: the level a run reports must be the
        # level it is at right now, not the one captured at construction.
        return _verify_events(_parse_event_lines(raw), resolve_key(self.ws),
                              self._pinned_keyed())


class RunState:
    """RUNSTATE.json v2 — derived snapshot + resume contract (output-protocol compatible)."""

    FILENAME = "RUNSTATE.json"

    def __init__(self, ws: Path):
        self.ws = Path(ws)
        self.path = self.ws / ".sciforge" / self.FILENAME
        self.data = {}
        if self.path.exists():
            try:
                self.data = json.loads(self.path.read_text())
            except json.JSONDecodeError:
                self.data = {}

    # ---- lifecycle status: exactly the registered RUNSTATE.schema.json enum ----
    STATUS = ("running", "paused_checkpoint", "paused_blocked", "completed", "killed")

    @property
    def status(self) -> str:
        return self.data.get("status", "created")

    @status.setter
    def status(self, v: str):
        assert v in self.STATUS, v
        self.data["status"] = v

    def update(self, *, phase: str | None = None, next_action: str | None = None,
               last_boundary: str | None = None, pending: list | None = None,
               budget_snapshot: dict | None = None, verdict: str | None = None,
               reason_code: str | None = None):
        d = self.data
        if phase is not None:
            d["current_phase"] = phase
        if next_action is not None:
            d["next_action"] = next_action
        if last_boundary is not None:
            d["last_completed_boundary"] = last_boundary
        if pending is not None:
            d["pending_approvals"] = pending
        if budget_snapshot is not None:
            d["budget_snapshot"] = budget_snapshot
        if verdict is not None:
            d["phase_verdicts"] = d.get("phase_verdicts", {})
            vkey = last_boundary if last_boundary is not None else d.get("current_phase", "")
            d["phase_verdicts"][vkey] = verdict
        if reason_code is not None:
            d["reason_code"] = reason_code
        d["schema_version"] = "2.0"
        d["updated_at"] = time.time()

    def write(self):
        tmp = self.path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(self.data, indent=2, ensure_ascii=False))
        os.replace(tmp, self.path)  # atomic: torn RUNSTATE can never strand a run

    @classmethod
    def open_workspace(cls, ws: Path, run_id: str, problem: str) -> "RunState":
        ws = Path(ws)
        (ws / ".sciforge" / "verdicts").mkdir(parents=True, exist_ok=True)
        (ws / ".sciforge" / "logs").mkdir(parents=True, exist_ok=True)
        (ws / ".sciforge" / "refine-logs").mkdir(parents=True, exist_ok=True)
        rs = cls(ws)
        if rs.data and rs.status not in ("completed", "failed", "cancelled"):
            raise FileExistsError(
                f"workspace {ws} has live run {rs.data.get('run_id')} ({rs.status}); "
                "use `sciforge resume` or a fresh dir")
        rs.data = {"run_id": run_id, "problem": problem,
                   "problem_hash": None, "phase_order_source": "kernel/config/phasegraph.json",
                   "created_at": time.time()}
        return rs


# ---------------- kernel lock (atomic, pid-reuse safe) ----------------
#
# v1.7.3 defect-3 fix. The old lock was a pid file probed with os.kill(pid, 0):
# (a) a dead holder's pid can be reused by an unrelated process -> a false
# "alive", and (b) two processes could both pass recover() before either
# wrote the file (TOCTOU). The lock is now an OS advisory lock (fcntl.flock on
# POSIX) held for the lifetime of the owning process, with an in-file JSON
# identity (pid + process start time + random nonce) so a probe can detect pid
# reuse. Stale files are harmless: correctness comes from the OS lock, never
# from the file's existence. Plain-pid files written by v1.7.2 or earlier are
# still understood (pid probe) for crash recovery. On Windows (no fcntl) the
# degraded path is O_CREAT|O_EXCL creation + the same pid/start identity.

LOCK_FILENAME = "kernel.lock"


class LockHeldError(RuntimeError):
    """Another live process already owns this workspace's kernel lock."""


_lock_registry: dict[str, dict] = {}
_registry_guard = threading.Lock()


def _lock_path(ws: Path) -> Path:
    return Path(ws) / ".sciforge" / LOCK_FILENAME


def pid_alive(pid: int | None) -> bool:
    """Cross-platform liveness probe. os.kill(pid, 0) is NOT safe on Windows
    (CPython maps any non-console signal to TerminateProcess — probing would
    kill the target), so Windows uses OpenProcess+WaitForSingleObject."""
    if pid is None:
        return False
    try:
        pid = int(pid)
    except (TypeError, ValueError):
        return False
    if pid <= 0:
        return False
    if sys.platform.startswith("win"):
        return _win_pid_alive(pid)
    try:
        os.kill(pid, 0)  # 0 = liveness probe, sends nothing
    except ProcessLookupError:
        return False
    except PermissionError:
        return True  # exists but owned by another user
    except OSError:
        return False
    return True


def _win_pid_alive(pid: int) -> bool:
    try:
        import ctypes
        from ctypes import wintypes
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.OpenProcess.restype = wintypes.HANDLE
        k32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        k32.WaitForSingleObject.restype = wintypes.DWORD
        k32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
        k32.CloseHandle.argtypes = [wintypes.HANDLE]
        SYNCHRONIZE = 0x00100000
        handle = k32.OpenProcess(SYNCHRONIZE, False, pid)
        if not handle:
            return False
        try:
            return k32.WaitForSingleObject(handle, 0) == 0x102  # WAIT_TIMEOUT
        finally:
            k32.CloseHandle(handle)
    except Exception:
        return False


def proc_start_time(pid: int) -> str | None:
    """Stable identity for a pid (defeats pid reuse). Linux: /proc starttime;
    macOS/BSD: `ps -o lstart=`; Windows: GetProcessTimes via ctypes. Returns
    None when the platform cannot answer — callers then fall back to the OS
    lock (POSIX) or a pessimistic pid check."""
    try:
        pid = int(pid)
    except (TypeError, ValueError):
        return None
    if pid <= 0:
        return None
    if sys.platform.startswith("win"):
        return _win_proc_start(pid)
    stat = Path(f"/proc/{pid}/stat")
    if stat.exists():
        try:
            raw = stat.read_text()
            # comm (field 2) may contain spaces/parens -> split after last ')'
            rest = raw[raw.rfind(")") + 2:]
            return rest.split()[19]  # field 22 = starttime
        except (OSError, IndexError):
            return None
    try:
        out = subprocess.run(
            ["ps", "-o", "lstart=", "-p", str(pid)],
            capture_output=True, text=True, timeout=5,
            env={**os.environ, "LC_ALL": "C", "LANG": "C"})
        if out.returncode == 0 and out.stdout.strip():
            return out.stdout.strip()
    except (OSError, subprocess.SubprocessError):
        pass
    return None


def _win_proc_start(pid: int) -> str | None:
    try:
        import ctypes
        from ctypes import wintypes
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.OpenProcess.restype = wintypes.HANDLE
        k32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        k32.GetProcessTimes.argtypes = [wintypes.HANDLE] + [ctypes.POINTER(wintypes.FILETIME)] * 4
        k32.CloseHandle.argtypes = [wintypes.HANDLE]
        PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
        handle = k32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
        if not handle:
            return None
        try:
            creation, exit_, kernel, user = (wintypes.FILETIME() for _ in range(4))
            ok = k32.GetProcessTimes(handle, ctypes.byref(creation), ctypes.byref(exit_),
                                     ctypes.byref(kernel), ctypes.byref(user))
            if not ok:
                return None
            return str((creation.dwHighDateTime << 32) | creation.dwLowDateTime)
        finally:
            k32.CloseHandle(handle)
    except Exception:
        return None


def _read_lock_file(lock: Path) -> tuple[str | None, object]:
    """-> (kind, data): ('json', dict) | ('legacy', raw text) | (None, None)."""
    try:
        raw = lock.read_text()
    except OSError:
        return None, None
    raw = raw.strip()
    if not raw:
        return "json", {}
    try:
        data = json.loads(raw)
    except (json.JSONDecodeError, UnicodeDecodeError):
        return "legacy", raw
    if isinstance(data, dict):
        return "json", data
    return "legacy", raw


def _flock_probe(lock: Path) -> bool | None:
    """Definitive POSIX probe: True = some live process holds the OS lock.
    None = unsupported platform."""
    if _fcntl is None:
        return None
    try:
        fd = os.open(lock, os.O_RDWR)
    except OSError:
        return None
    try:
        try:
            _fcntl.flock(fd, _fcntl.LOCK_EX | _fcntl.LOCK_NB)
        except OSError:
            return True
        try:
            _fcntl.flock(fd, _fcntl.LOCK_UN)
        except OSError:
            pass
        return False
    finally:
        os.close(fd)


def holder_alive(ws: Path) -> bool:
    """True only when a *live* process owns the workspace kernel lock.

    New-format locks validate pid + process start time (pid reuse => False);
    when identity is unavailable the OS flock probe is authoritative. Legacy
    bare-pid files keep the old pid probe so pre-v1.7.3 crash recovery and its
    regression tests behave identically."""
    lock = _lock_path(ws)
    kind, data = _read_lock_file(lock)
    if kind is None:
        return False
    if kind == "legacy":
        try:
            pid = int(str(data).split()[0])
        except (ValueError, IndexError):
            probe = _flock_probe(lock)
            return bool(probe) if probe is not None else False
        return pid_alive(pid)
    if not isinstance(data, dict) or data.get("released"):
        return False
    pid = data.get("pid")
    if not isinstance(pid, int) or not pid_alive(pid):
        return False
    stored_start = data.get("start")
    if stored_start is not None:
        actual = proc_start_time(pid)
        if actual is not None:
            return str(actual) == str(stored_start)
    probe = _flock_probe(lock)
    if probe is not None:
        return probe
    return True  # pid alive, identity unverifiable on this platform


def lock_owned_by_this_process(ws: Path) -> bool:
    key = str(Path(ws).resolve())
    with _registry_guard:
        rec = _lock_registry.get(key)
    if rec is None:
        return False
    if rec.get("fd") is not None:
        return True  # the OS lock cannot be held by anyone else
    kind, data = _read_lock_file(_lock_path(ws))
    return (kind == "json" and isinstance(data, dict)
            and data.get("nonce") == rec.get("nonce"))


def _payload(nonce: str) -> dict:
    return {"pid": os.getpid(), "nonce": nonce,
            "start": proc_start_time(os.getpid()),
            "host": socket.gethostname(), "acquired_at": time.time(),
            "lock_version": 2}


def _write_payload(fd: int, payload: dict) -> None:
    os.ftruncate(fd, 0)
    os.lseek(fd, 0, os.SEEK_SET)
    os.write(fd, json.dumps(payload).encode())
    os.fsync(fd)


def take_lock(ws: Path) -> dict:
    """Atomically acquire the workspace lock (raises LockHeldError on a live
    holder). Reentrant for the same process+workspace: the held fd is reused.
    Returns the lock payload (pid/nonce/start) for diagnostics."""
    ws = Path(ws)
    lock = _lock_path(ws)
    lock.parent.mkdir(parents=True, exist_ok=True)
    key = str(ws.resolve())
    with _registry_guard:
        existing = _lock_registry.get(key)
    if existing is not None:
        payload = _payload(existing["nonce"])
        if existing.get("fd") is not None:
            _write_payload(existing["fd"], payload)
        return payload
    if _fcntl is not None:
        return _take_flock(ws, lock, key)
    return _take_exclusive(ws, lock, key)


def _take_flock(ws: Path, lock: Path, key: str) -> dict:
    for _ in range(8):
        fd = os.open(lock, os.O_RDWR | os.O_CREAT, 0o644)
        try:
            _fcntl.flock(fd, _fcntl.LOCK_EX | _fcntl.LOCK_NB)
        except OSError:
            os.close(fd)
            raise LockHeldError(
                f"workspace {ws} is locked by another live kernel process")
        # unlink-vs-lock race: the path may have been replaced while we waited
        try:
            st = os.stat(lock)
        except FileNotFoundError:
            os.close(fd)
            continue
        fst = os.fstat(fd)
        if (st.st_dev, st.st_ino) != (fst.st_dev, fst.st_ino):
            os.close(fd)
            continue
        nonce = secrets.token_hex(16)
        payload = _payload(nonce)
        try:
            _write_payload(fd, payload)
        except OSError:
            os.close(fd)
            raise
        with _registry_guard:
            _lock_registry[key] = {"fd": fd, "nonce": nonce, "pid": os.getpid()}
        return payload
    raise LockHeldError(f"workspace {ws}: lock file replaced during acquisition")


def _take_exclusive(ws: Path, lock: Path, key: str) -> dict:
    """Windows/degraded path: O_CREAT|O_EXCL is the atomic primitive; stale
    files are reclaimed only when no live holder is detected."""
    nonce = secrets.token_hex(16)
    payload = _payload(nonce)
    for _ in range(4):
        try:
            fd = os.open(lock, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
        except FileExistsError:
            if holder_alive(ws):
                raise LockHeldError(
                    f"workspace {ws} is locked by another live kernel process")
            try:
                lock.unlink()
            except FileNotFoundError:
                pass
            continue
        try:
            os.write(fd, json.dumps(payload).encode())
            os.fsync(fd)
        finally:
            os.close(fd)
        with _registry_guard:
            _lock_registry[key] = {"fd": None, "nonce": nonce, "pid": os.getpid()}
        return payload
    raise LockHeldError(f"workspace {ws}: could not acquire lock after stale-file retries")


def release_lock(ws: Path):
    """Release only OUR lock (never a successor's). Unlink happens before the
    fd close so a racing opener detects the inode swap and retries."""
    ws = Path(ws)
    lock = _lock_path(ws)
    key = str(ws.resolve())
    with _registry_guard:
        rec = _lock_registry.pop(key, None)
    if rec is None:
        kind, data = _read_lock_file(lock)
        if kind == "json" and isinstance(data, dict):
            if data.get("pid") != os.getpid():
                return
        elif kind == "legacy":
            if str(data).strip() != str(os.getpid()):
                return
        try:
            lock.unlink()
        except FileNotFoundError:
            pass
        return
    kind, data = _read_lock_file(lock)
    ours = (kind == "json" and isinstance(data, dict)
            and data.get("nonce") == rec.get("nonce"))
    if ours:
        try:
            lock.unlink()
        except FileNotFoundError:
            pass
    if rec.get("fd") is not None:
        try:
            os.close(rec["fd"])
        except OSError:
            pass


def _close_registry_fds():  # pytest/daemon process teardown hygiene
    with _registry_guard:
        recs = list(_lock_registry.values())
        _lock_registry.clear()
    for rec in recs:
        if rec.get("fd") is not None:
            try:
                os.close(rec["fd"])
            except OSError:
                pass


atexit.register(_close_registry_fds)


def _claim_or_owned(ws: Path) -> bool:
    if lock_owned_by_this_process(ws):
        return True
    try:
        take_lock(ws)
        return True
    except LockHeldError:
        return False


def recover(log: EventLog, rs: RunState, ws: Path) -> str:
    """Startup recovery protocol. Returns: fresh | resume | completed | wait |
    integrity_broken.

    Process death mid-run => stale lock => `running` status is stale, replay
    decides the resume point (dangling boundaries are redone). The lock is now
    claimed atomically BEFORE any state/log mutation, so two processes racing
    on the same crashed workspace cannot both return "resume" (the second gets
    "wait"). Mirrors SciDis: `interrupted` runs recover after process failure;
    DeepScientist: events are replayable, so the log outranks any snapshot.

    v1.7.4: the hash chain is verified BEFORE any state is rebuilt. A chained
    log with a missing/mismatched link (a forged or edited event) is never
    trusted: the run is marked paused_blocked with
    reason_code=event_log_integrity_broken and "integrity_broken" is returned.
    Legacy chainless logs (pre-v1.7.4) verify as `legacy` and proceed.

    v1.8.0: the same fail-closed path now also covers the integrity level, so
    three more conditions land here instead of being waved through -- a keyed
    log this process cannot verify (no key material, or a different key), an
    unkeyed log in a workspace pinned to a keyed level (a downgrade rewrite),
    and a chainless log in such a workspace. The reason_code stays
    event_log_integrity_broken in every case; only the `reason` string
    distinguishes them, and it never carries key material. Note what this does
    NOT do: it does not make the log unforgeable against a same-uid attacker
    who can read the key -- see the integrity-level block near GENESIS_HASH.
    """
    ws = Path(ws)
    if log.path.exists():
        integrity = log.verify_chain()
        if not integrity.get("ok", True):
            if rs.data:
                rs.status = "paused_blocked"
                rs.update(reason_code="event_log_integrity_broken")
                try:
                    rs.write()
                except Exception:
                    pass
            return "integrity_broken"
    if not rs.data:
        return "fresh" if _claim_or_owned(ws) else "wait"
    if rs.status in ("completed", "killed"):
        return "completed"

    owned = lock_owned_by_this_process(ws)
    alive = owned or holder_alive(ws)

    if rs.status == "paused_checkpoint" and not Approvals_pending(ws):
        # human decided elsewhere (approve wrote the log); resume into running
        if alive and not owned:
            return "wait"
        if not owned and not _claim_or_owned(ws):
            return "wait"
        rs.status = "running"
        rs.write()
        return "resume"

    if rs.status == "running":
        if owned:
            return "resume"  # reentrant resume inside the owning process
        if alive:
            return "wait"  # another kernel owns this workspace
        if not _claim_or_owned(ws):
            return "wait"  # lost the race against another recovering process
        last = log.replay()
        uncommitted = [e for e in last if e["kind"] == "phase_done"]
        committed = {e["payload"].get("phase") for e in last if e["kind"] == "boundary_committed"}
        dangling = [e["payload"]["phase"] for e in uncommitted
                    if e["payload"].get("phase") not in committed]
        rs.update(next_action=f"redo boundaries: {dangling}" if dangling else rs.data.get("next_action", ""))
        log.emit(rs.data.get("current_phase", "?"), "recovered",
                 {"from": "crash", "dangling_boundaries": dangling})
        return "resume"

    # paused_blocked / created / other intermediate states
    if alive and not owned:
        return "wait"
    if not owned and not _claim_or_owned(ws):
        return "wait"
    return "resume"


def open_checkpoint_requests(ws: Path) -> dict[str, dict]:
    """Kernel-issued checkpoint requests that are still open, from the event
    ledger (the durable truth). A request is cleared only by a later
    checkpoint_cleared / checkpoint_skipped for the same checkpoint; when both
    carry an epoch nonce they must match. Deleting or forging the mutable
    PENDING_APPROVAL file therefore cannot clear a real request."""
    out: dict[str, dict] = {}
    try:
        log = EventLog(ws)
        events = log.replay()
        trust_clears = log.verify_chain().get("ok", True)
    except Exception:
        return out
    for ev in events:
        kind = ev.get("kind")
        pl = ev.get("payload") or {}
        ck = pl.get("checkpoint")
        if not ck:
            continue
        ck = str(ck)
        if kind == "checkpoint_requested":
            out[ck] = ev
        elif kind in ("checkpoint_cleared", "checkpoint_skipped"):
            # v1.7.4 fail-closed: on a broken hash chain the clear/skip
            # evidence itself is untrustworthy, so every issued request stays
            # open (a forged clear cannot close a real epoch).
            if not trust_clears:
                continue
            cur = out.get(ck)
            if cur is None:
                continue
            cur_nonce = (cur.get("payload") or {}).get("nonce")
            ev_nonce = pl.get("nonce")
            if cur_nonce and ev_nonce and cur_nonce != ev_nonce:
                continue  # a different epoch's clear
            out.pop(ck, None)
    return out


def Approvals_pending(ws: Path) -> bool:
    """Fail-closed: a kernel-issued request that was never cleared keeps the
    run blocked even if its approval file was deleted or hand-edited."""
    if open_checkpoint_requests(ws):
        return True
    d = Path(ws) / ".sciforge" / "approvals"
    if not d.exists():
        return False
    for f in d.glob("*.json"):
        try:
            if json.loads(f.read_text()).get("status") == "PENDING":
                return True
        except Exception:
            continue
    return False
