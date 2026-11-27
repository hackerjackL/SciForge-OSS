"""Event-log integrity levels: unkeyed / keyed_workspace / keyed_env (v1.8.0).

The v1.7.4 chain is tamper-EVIDENT only: no secret is involved, so an agent
that rewrites the whole file with a recomputed chain is undetectable. These
tests pin the three levels this module now reports, and above all they pin the
one property the whole change exists for:

    a party that can WRITE events.ndjson but cannot READ the key recomputes
    the entire chain with unkeyed digests -> verify_chain() still fails.

Everything here is written against the documented threat model. Nothing in
this file, and nothing in kernel/sciforge/state.py, claims the keyed levels
are unforgeable against a same-uid attacker who can read the key; the tests
that touch that boundary assert the *disclosed* behaviour instead.

Only stdlib + pytest. No existing test file is modified.
"""
from __future__ import annotations

import json
import os
import stat
import subprocess
import sys
import time
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "kernel"))

from sciforge.state import (  # noqa: E402
    EVENT_KEY_ENV_VAR,
    EVENT_KEY_FILENAME,
    EVENT_LEVEL_FILENAME,
    GENESIS_HASH,
    HASH_ALG_HMAC,
    EventChainError,
    EventLog,
    RunState,
    event_digest,
    event_hash,
    key_id_of,
    recover,
    release_lock,
    resolve_key,
)

# A deliberately recognisable secret: the leakage tests grep every artifact
# for this exact string, so it must never appear in output.
KEY_A = "event-key-material-A-3f9c1d-do-not-log"
KEY_B = "event-key-material-B-77aa02-do-not-log"

# The keys verify_chain() returned BEFORE this change. Nothing may be removed
# from this set -- ledger.py, approvals.py, pipeline.py and state.py itself
# consume it, and a silent key removal crashes them in someone else's file.
_LEGACY_VERDICT_KEYS = {"ok", "legacy", "total", "broken_at", "broken_seq",
                        "reason", "head_hash"}


# --------------------------------------------------------------------------- #
# helpers
# --------------------------------------------------------------------------- #
def _events_path(ws: Path) -> Path:
    return Path(ws) / ".sciforge" / "events.ndjson"


def _read_events(ws: Path) -> list[dict]:
    p = _events_path(ws)
    if not p.exists():
        return []
    return [json.loads(line) for line in
            p.read_text().splitlines() if line.strip()]


def _write_events(ws: Path, events: list[dict]) -> None:
    p = _events_path(ws)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(
        "".join(json.dumps(e, ensure_ascii=False) + "\n" for e in events))


def _write_key_file(ws: Path, key: str = KEY_A, mode: int = 0o600) -> Path:
    p = Path(ws) / ".sciforge" / EVENT_KEY_FILENAME
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(key + "\n")
    os.chmod(p, mode)
    return p


def _seed(ws: Path, n: int = 4) -> EventLog:
    """A small live log on a fresh workspace."""
    log = EventLog(ws)
    for i in range(n):
        log.emit("0", "probe", {"i": i})
    assert log.verify_chain()["ok"] is True
    return log


def _recompute_chain_unkeyed(ws: Path) -> None:
    """THE ATTACK: rewrite every link with an unkeyed sha256 digest.

    The attacker keeps the event contents and the link structure and simply
    drops the keyed markers, recomputing the chain with `event_hash` -- the
    exact function the pre-v1.8.0 writer used. Under the old design this is
    indistinguishable from the original file, which is the whole reason the
    keyed levels exist.
    """
    events = _read_events(ws)
    prev = GENESIS_HASH
    for ev in events:
        ev.pop("hash_alg", None)
        ev.pop("key_id", None)
        ev["prev_hash"] = prev
        ev["hash"] = event_hash(ev)
        prev = ev["hash"]
    _write_events(ws, events)


def _recompute_chain_keyed(ws: Path, key: str, keep_key_id: bool = True) -> None:
    """A stronger attacker: re-sign the whole chain, but with the wrong key.

    keep_key_id=True copies the original key id (so the id check passes) and
    only the digest is wrong -- the hardest variant, since it defeats any
    "the key id changed" shortcut.
    """
    events = _read_events(ws)
    original_ids = [e.get("key_id") for e in events]
    prev = GENESIS_HASH
    for i, ev in enumerate(events):
        ev.pop("hash_alg", None)
        ev.pop("key_id", None)
        ev["prev_hash"] = prev
        if keep_key_id and original_ids[i]:
            ev["key_id"] = original_ids[i]
        ev["hash_alg"] = HASH_ALG_HMAC
        ev["hash"] = event_digest(ev, key.encode("utf-8"))
        prev = ev["hash"]
    _write_events(ws, events)


def _tamper_middle_payload(ws: Path, idx: int = 2) -> None:
    events = _read_events(ws)
    events[idx]["payload"]["i"] = 999999
    _write_events(ws, events)


def _no_key(monkeypatch) -> None:
    monkeypatch.delenv(EVENT_KEY_ENV_VAR, raising=False)


def _all_workspace_text(ws: Path) -> str:
    """Every byte of every file under .sciforge/ (the artifact surface)."""
    root = Path(ws) / ".sciforge"
    if not root.exists():
        return ""
    chunks = []
    for p in sorted(root.rglob("*")):
        if p.is_file():
            try:
                chunks.append(p.read_text(errors="replace"))
            except OSError:
                continue
    return "\n".join(chunks)


# --------------------------------------------------------------------------- #
# 1. the three levels, and only three
# --------------------------------------------------------------------------- #
def test_unkeyed_is_the_default_and_never_disguised(tmp_path, monkeypatch):
    _no_key(monkeypatch)
    log = _seed(tmp_path)

    v = log.verify_chain()
    assert v["ok"] is True and v["legacy"] is False
    assert v["keyed"] is False
    assert v["key_level"] == "unkeyed"
    assert v["key_id"] is None
    assert v["key_source"] is None
    assert v["log_keyed"] is False
    # the log itself carries no keyed marker
    assert all("hash_alg" not in e and "key_id" not in e
               for e in _read_events(tmp_path))
    assert not (tmp_path / ".sciforge" / EVENT_LEVEL_FILENAME).exists()


def test_keyed_workspace_level_is_reported(tmp_path, monkeypatch):
    _no_key(monkeypatch)
    _write_key_file(tmp_path, KEY_A)
    log = _seed(tmp_path)

    v = log.verify_chain()
    assert v["ok"] is True
    assert v["keyed"] is True
    assert v["key_level"] == "keyed_workspace"
    assert v["key_source"] == "workspace_file"
    assert v["log_keyed"] is True
    assert v["key_id"] == key_id_of(KEY_A.encode("utf-8"))

    events = _read_events(tmp_path)
    assert all(e.get("hash_alg") == HASH_ALG_HMAC for e in events)
    assert all(e.get("key_id") == v["key_id"] for e in events)
    assert events[0]["prev_hash"] == GENESIS_HASH
    # the key file is created 0600 and stays 0600
    mode = stat.S_IMODE((tmp_path / ".sciforge" / EVENT_KEY_FILENAME).stat().st_mode)
    assert mode == 0o600


def test_keyed_env_level_is_reported_and_is_preferred(tmp_path, monkeypatch):
    monkeypatch.setenv(EVENT_KEY_ENV_VAR, KEY_B)
    _write_key_file(tmp_path, KEY_A)          # both configured...
    log = _seed(tmp_path)

    v = log.verify_chain()
    assert v["keyed"] is True
    assert v["key_level"] == "keyed_env"      # ...env wins (documented)
    assert v["key_source"] == "env"
    assert v["key_id"] == key_id_of(KEY_B.encode("utf-8"))
    assert _read_events(tmp_path)[0]["key_id"] == v["key_id"]


def test_exactly_three_levels_exist(tmp_path, monkeypatch):
    """Guard against a fourth, "stronger" level being invented later."""
    levels = set()

    _no_key(monkeypatch)
    _seed(tmp_path / "a", n=2)
    levels.add(EventLog(tmp_path / "a").verify_chain()["key_level"])

    _no_key(monkeypatch)
    _write_key_file(tmp_path / "b", KEY_A)
    _seed(tmp_path / "b", n=2)
    levels.add(EventLog(tmp_path / "b").verify_chain()["key_level"])

    monkeypatch.setenv(EVENT_KEY_ENV_VAR, KEY_B)
    _seed(tmp_path / "c", n=2)
    levels.add(EventLog(tmp_path / "c").verify_chain()["key_level"])

    assert levels == {"unkeyed", "keyed_workspace", "keyed_env"}


def test_blank_env_var_degrades_to_unkeyed_and_says_so(tmp_path, monkeypatch):
    monkeypatch.setenv(EVENT_KEY_ENV_VAR, "   ")   # set, but carries nothing
    log = _seed(tmp_path)
    v = log.verify_chain()
    assert v["keyed"] is False and v["key_level"] == "unkeyed"
    assert v["key_source"] is None
    assert all("hash_alg" not in e for e in _read_events(tmp_path))


def test_env_var_falls_back_to_the_workspace_file(tmp_path, monkeypatch):
    monkeypatch.setenv(EVENT_KEY_ENV_VAR, "")
    _write_key_file(tmp_path, KEY_A)
    v = _seed(tmp_path).verify_chain()
    assert v["keyed"] is True and v["key_level"] == "keyed_workspace"


# --------------------------------------------------------------------------- #
# 2. tamper detection at each level
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize("level", ["unkeyed", "keyed_workspace", "keyed_env"])
def test_tampered_payload_is_detected_at_every_level(tmp_path, monkeypatch, level):
    if level == "unkeyed":
        _no_key(monkeypatch)
    elif level == "keyed_workspace":
        _no_key(monkeypatch)
        _write_key_file(tmp_path, KEY_A)
    else:
        monkeypatch.setenv(EVENT_KEY_ENV_VAR, KEY_B)
    log = _seed(tmp_path, n=5)

    _tamper_middle_payload(tmp_path, idx=2)

    v = log.verify_chain()
    assert v["ok"] is False
    assert v["broken_at"] == 2
    assert v["broken_seq"] == 3
    assert "content tampered" in v["reason"]
    # the level report survives the failure (level != verdict)
    assert v["log_keyed"] is (level != "unkeyed")
    with pytest.raises(EventChainError):
        log.replay(strict=True)


@pytest.mark.parametrize("level", ["unkeyed", "keyed_workspace", "keyed_env"])
def test_forged_bare_append_is_detected_at_every_level(tmp_path, monkeypatch, level):
    if level == "unkeyed":
        _no_key(monkeypatch)
    elif level == "keyed_workspace":
        _no_key(monkeypatch)
        _write_key_file(tmp_path, KEY_A)
    else:
        monkeypatch.setenv(EVENT_KEY_ENV_VAR, KEY_B)
    log = _seed(tmp_path, n=3)

    with open(_events_path(tmp_path), "a", encoding="utf-8") as f:
        f.write(json.dumps({"seq": 4, "ts": time.time(), "phase": "3",
                            "kind": "checkpoint_cleared",
                            "payload": {"checkpoint": "idea-pick"}}) + "\n")

    v = log.verify_chain()
    assert v["ok"] is False
    assert v["broken_at"] == 3 and v["broken_seq"] == 4
    assert "chain fields missing" in v["reason"]


@pytest.mark.parametrize("level", ["keyed_workspace", "keyed_env"])
def test_incremental_path_reports_the_same_break(tmp_path, monkeypatch, level):
    """_absorb/_mark_broken must agree with the fresh scan, not just emit()."""
    if level == "keyed_workspace":
        _no_key(monkeypatch)
        _write_key_file(tmp_path, KEY_A)
    else:
        monkeypatch.setenv(EVENT_KEY_ENV_VAR, KEY_B)
    log = _seed(tmp_path, n=4)
    assert log.integrity()["ok"] is True

    _tamper_middle_payload(tmp_path, idx=1)

    fresh = EventLog(tmp_path)                 # full re-read through _absorb
    integ = fresh.integrity()
    assert integ["ok"] is False
    assert integ["broken_at"] == 1
    assert integ["reason"] == log.verify_chain()["reason"]
    with pytest.raises(EventChainError):
        fresh.replay(strict=True)


# --------------------------------------------------------------------------- #
# 3. THE CORE NEGATIVE TEST
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize("level", ["keyed_workspace", "keyed_env"])
def test_full_unkeyed_rewrite_is_rejected_when_the_key_is_held(
        tmp_path, monkeypatch, level):
    """The reason this change exists.

    A party that can write events.ndjson but cannot read the key rewrites the
    ENTIRE chain with unkeyed digests. Before the keyed levels this rewrite
    verified clean (proved by test_full_unkeyed_rewrite_defeats_the_old_design
    below); with a key it must not.
    """
    if level == "keyed_workspace":
        _no_key(monkeypatch)
        _write_key_file(tmp_path, KEY_A)
    else:
        monkeypatch.setenv(EVENT_KEY_ENV_VAR, KEY_B)
    log = _seed(tmp_path, n=6)
    assert log.verify_chain()["keyed"] is True

    _recompute_chain_unkeyed(tmp_path)

    v = log.verify_chain()
    assert v["ok"] is False, v
    assert v["keyed"] is False
    assert v["log_keyed"] is False
    assert "downgrade" in v["reason"], v["reason"]
    assert v["broken_at"] == 0 and v["broken_seq"] == 1
    with pytest.raises(EventChainError):
        log.replay(strict=True)


def test_full_unkeyed_rewrite_defeats_the_old_design(tmp_path, monkeypatch):
    """BEFORE/AFTER, same attack, same file shape.

    The identical rewrite is applied to an unkeyed log (the v1.7.4 regime, no
    key anywhere). It verifies ok:True -- which is precisely the hole the
    keyed levels close, and precisely why the previous test must fail.
    """
    _no_key(monkeypatch)
    log = _seed(tmp_path, n=6)
    before = log.verify_chain()
    assert before["ok"] is True and before["keyed"] is False

    _recompute_chain_unkeyed(tmp_path)

    after = log.verify_chain()
    assert after["ok"] is True          # <-- the old design is defeated
    assert after["legacy"] is False
    assert after["total"] == before["total"]
    # ...and nothing in the file records that a key was ever involved
    assert not (tmp_path / ".sciforge" / EVENT_LEVEL_FILENAME).exists()


def test_attacker_resigning_with_the_wrong_key_is_rejected(tmp_path, monkeypatch):
    """Even a full re-sign fails: the attacker does not hold the key."""
    monkeypatch.setenv(EVENT_KEY_ENV_VAR, KEY_A)
    log = _seed(tmp_path, n=5)

    # keep the original key_id so only the digest is wrong -- the hardest form
    _recompute_chain_keyed(tmp_path, KEY_B, keep_key_id=True)

    v = log.verify_chain()
    assert v["ok"] is False
    assert v["broken_at"] == 0
    assert "content tampered" in v["reason"]
    # the level report survives the failure: this WAS a keyed log signed by
    # the key we hold, and it was broken into (level != verdict)
    assert v["log_keyed"] is True and v["keyed"] is True


def test_attacker_resigning_with_a_new_key_id_is_rejected(tmp_path, monkeypatch):
    monkeypatch.setenv(EVENT_KEY_ENV_VAR, KEY_A)
    log = _seed(tmp_path, n=5)

    _recompute_chain_keyed(tmp_path, KEY_B, keep_key_id=False)

    v = log.verify_chain()
    assert v["ok"] is False
    assert "key id mismatch" in v["reason"]


def test_verifier_without_the_key_also_refuses_the_rewrite(tmp_path, monkeypatch):
    """Fail-closed the other way round: a reader that cannot verify must not
    report ok, so a keyless process cannot be talked into accepting the file."""
    _write_key_file(tmp_path, KEY_A)
    log = _seed(tmp_path, n=4)

    _recompute_chain_unkeyed(tmp_path)
    _no_key(monkeypatch)                 # this process lost the key entirely

    v = EventLog(tmp_path).verify_chain()
    assert v["ok"] is False
    assert "downgrade" in v["reason"]
    assert v["log_keyed"] is False


def test_recover_blocks_a_downgraded_log(tmp_path, monkeypatch):
    """The downgrade reaches the real consumer: recover() -> integrity_broken."""
    from sciforge.state import take_lock

    monkeypatch.setenv(EVENT_KEY_ENV_VAR, KEY_A)
    log = _seed(tmp_path, n=4)
    rs = RunState(tmp_path)
    rs.data = {"run_id": "R", "problem": "x", "current_phase": "2"}
    rs.status = "running"
    rs.write()
    take_lock(tmp_path)

    _recompute_chain_unkeyed(tmp_path)

    action = recover(EventLog(tmp_path), rs, tmp_path)
    assert action == "integrity_broken"
    assert rs.status == "paused_blocked"
    assert rs.data["reason_code"] == "event_log_integrity_broken"
    release_lock(tmp_path)


# --------------------------------------------------------------------------- #
# 4. degradation is explicit
# --------------------------------------------------------------------------- #
def test_no_key_keeps_the_old_behaviour_exactly(tmp_path, monkeypatch):
    _no_key(monkeypatch)
    log = _seed(tmp_path, n=3)
    a = log.emit("1", "phase_done", {"x": 1})
    assert a["seq"] == 4
    assert a["prev_hash"] == _read_events(tmp_path)[2]["hash"]
    assert "hash_alg" not in a and "key_id" not in a

    v = log.verify_chain()
    assert v["ok"] is True and v["legacy"] is False
    assert v["keyed"] is False and v["key_level"] == "unkeyed"
    assert v["total"] == 4
    assert len(log.replay()) == 4
    log.replay(strict=True)              # must not raise


def test_integrity_and_verify_chain_report_the_same_level(tmp_path, monkeypatch):
    monkeypatch.setenv(EVENT_KEY_ENV_VAR, KEY_A)
    log = _seed(tmp_path, n=3)
    a, b = log.verify_chain(), log.integrity()
    for k in ("keyed", "key_level", "key_id", "key_source", "log_keyed"):
        assert a[k] == b[k], k
    assert a["key_level"] == "keyed_env" and a["keyed"] is True


def test_blank_key_file_degrades_without_error(tmp_path, monkeypatch):
    _no_key(monkeypatch)
    _write_key_file(tmp_path, "\n  \n")
    v = _seed(tmp_path).verify_chain()
    assert v["ok"] is True
    assert v["keyed"] is False and v["key_level"] == "unkeyed"


# --------------------------------------------------------------------------- #
# 5. old logs keep working -- no regression from introducing a key
# --------------------------------------------------------------------------- #
def test_pre_existing_unkeyed_chain_log_still_verifies(tmp_path, monkeypatch):
    """A v1.7.4 sha256 chain (no hash_alg) is a legal log, not a break."""
    _no_key(monkeypatch)
    prev = GENESIS_HASH
    events = []
    for i in range(3):
        ev = {"seq": i + 1, "ts": 1.0 + i, "phase": "0", "kind": "probe",
              "payload": {"i": i}, "prev_hash": prev}
        ev["hash"] = event_hash(ev)
        prev = ev["hash"]
        events.append(ev)
    _write_events(tmp_path, events)

    v = EventLog(tmp_path).verify_chain()
    assert v["ok"] is True, v
    assert v["legacy"] is False
    assert v["keyed"] is False and v["log_keyed"] is False
    assert v["total"] == 3


def test_pre_existing_chainless_legacy_log_still_verifies(tmp_path, monkeypatch):
    _no_key(monkeypatch)
    _write_events(tmp_path, [
        {"seq": 1, "ts": 1.0, "phase": "0", "kind": "run_started",
         "payload": {"run_id": "OLD"}},
        {"seq": 2, "ts": 2.0, "phase": "0", "kind": "phase_entered",
         "payload": {}},
    ])
    v = EventLog(tmp_path).verify_chain()
    assert v["ok"] is True and v["legacy"] is True
    assert v["keyed"] is False and v["log_keyed"] is False


def test_old_unkeyed_log_is_not_broken_by_a_key_being_present(
        tmp_path, monkeypatch):
    """THE regression guard: introducing key material must not turn every
    existing run into integrity_broken."""
    _no_key(monkeypatch)
    _seed(tmp_path, n=4)                      # written unkeyed, no pin
    monkeypatch.setenv(EVENT_KEY_ENV_VAR, KEY_B)   # key appears afterwards

    log = EventLog(tmp_path)
    v = log.verify_chain()
    assert v["ok"] is True, v                  # must NOT become a break
    assert v["keyed"] is False and v["log_keyed"] is False

    # ...and appending must not silently re-key the log into a mixed chain
    ev = log.emit("1", "after_key_appeared", {})
    assert "hash_alg" not in ev and "key_id" not in ev
    v2 = log.verify_chain()
    assert v2["ok"] is True and v2["keyed"] is False
    assert not (tmp_path / ".sciforge" / EVENT_LEVEL_FILENAME).exists()


def test_old_chainless_log_is_not_broken_by_a_key_being_present(
        tmp_path, monkeypatch):
    _no_key(monkeypatch)
    _write_events(tmp_path, [
        {"seq": 1, "ts": 1.0, "phase": "0", "kind": "run_started", "payload": {}},
    ])
    monkeypatch.setenv(EVENT_KEY_ENV_VAR, KEY_B)

    log = EventLog(tmp_path)
    assert log.verify_chain()["ok"] is True
    assert log.verify_chain()["legacy"] is True
    ev = log.emit("1", "still_legacy", {})
    assert "prev_hash" not in ev and "hash" not in ev
    assert log.verify_chain()["legacy"] is True
    assert not (tmp_path / ".sciforge" / EVENT_LEVEL_FILENAME).exists()


def test_keyed_workspace_with_an_old_log_stays_unkeyed(tmp_path, monkeypatch):
    """Adding EVENT_KEY to a workspace that already has an unkeyed log must
    not brick that run either -- the level is decided at the first chained
    event, and this log's was already unkeyed."""
    _no_key(monkeypatch)
    _seed(tmp_path, n=3)
    _write_key_file(tmp_path, KEY_A)           # operator adopts a key, late

    log = EventLog(tmp_path)
    v = log.verify_chain()
    assert v["ok"] is True, v
    assert v["keyed"] is False and v["key_level"] == "unkeyed"
    assert v["key_source"] == "workspace_file"  # material is there, unused
    ev = log.emit("1", "still_unkeyed", {})
    assert "hash_alg" not in ev


def test_verify_chain_key_contract_is_additive_only(tmp_path, monkeypatch):
    _no_key(monkeypatch)
    _seed(tmp_path, n=2)
    v = EventLog(tmp_path).verify_chain()
    assert _LEGACY_VERDICT_KEYS <= set(v)
    assert set(v) - _LEGACY_VERDICT_KEYS == {
        "keyed", "key_level", "key_id", "key_source", "log_keyed"}
    # values of the legacy keys are unchanged in type and meaning
    assert isinstance(v["ok"], bool) and isinstance(v["legacy"], bool)
    assert isinstance(v["total"], int)
    assert v["broken_at"] is None and v["broken_seq"] is None
    assert v["reason"] == "" and len(v["head_hash"]) == 64


# --------------------------------------------------------------------------- #
# 6. key material never leaks
# --------------------------------------------------------------------------- #
def test_key_material_never_reaches_any_output(tmp_path, monkeypatch):
    monkeypatch.setenv(EVENT_KEY_ENV_VAR, KEY_A)
    log = _seed(tmp_path, n=4)
    rs = RunState(tmp_path)
    rs.data = {"run_id": "R", "problem": "x", "current_phase": "2"}
    rs.status = "running"
    rs.write()

    _tamper_middle_payload(tmp_path, idx=1)
    v = log.verify_chain()
    assert v["ok"] is False

    # 1. the exception message and its attached integrity dict
    with pytest.raises(EventChainError) as ei:
        log.replay(strict=True)
    exc = ei.value
    assert KEY_A not in str(exc) and KEY_A not in repr(exc)
    assert KEY_A not in json.dumps(exc.integrity)
    assert KEY_A not in json.dumps(v)

    # 2. the break reason strings themselves
    for reason in (v["reason"], exc.integrity["reason"]):
        assert KEY_A not in reason

    # 3. the key id is a fingerprint, not the key
    assert v["key_id"] is None or (KEY_A not in v["key_id"]
                                   and len(v["key_id"]) == 16)

    # 4. every artifact byte on disk, including the pin sidecar
    recover(EventLog(tmp_path), rs, tmp_path)
    assert KEY_A not in _all_workspace_text(tmp_path)
    assert KEY_A.encode() not in _events_path(tmp_path).read_bytes()

    # 5. the pin file holds only the level + the fingerprint
    pin = tmp_path / ".sciforge" / EVENT_LEVEL_FILENAME
    assert pin.exists()
    assert KEY_A not in pin.read_text()
    doc = json.loads(pin.read_text())
    assert doc["level"] == "keyed_env"
    assert doc["key_id"] == key_id_of(KEY_A.encode("utf-8"))
    assert stat.S_IMODE(pin.stat().st_mode) == 0o600


def test_key_id_is_one_way(tmp_path, monkeypatch):
    monkeypatch.setenv(EVENT_KEY_ENV_VAR, KEY_A)
    _seed(tmp_path, n=2)
    kid = key_id_of(KEY_A.encode("utf-8"))
    assert kid != KEY_A and len(kid) == 16
    assert kid == EventLog(tmp_path).verify_chain()["key_id"]
    # a different key yields a different fingerprint
    assert key_id_of(KEY_B.encode("utf-8")) != kid


def test_no_key_material_in_the_resolved_context(tmp_path, monkeypatch):
    monkeypatch.setenv(EVENT_KEY_ENV_VAR, KEY_A)
    ctx = resolve_key(tmp_path)
    assert ctx.level == "keyed_env" and ctx.key == KEY_A.encode("utf-8")
    # the only public surface is the fingerprint
    assert ctx.key_id == key_id_of(KEY_A.encode("utf-8"))
    assert KEY_A not in json.dumps(
        {"level": ctx.level, "source": ctx.source, "key_id": ctx.key_id})


# --------------------------------------------------------------------------- #
# 7. level immutability, rotation, and the pin's disclosed limit
# --------------------------------------------------------------------------- #
def test_mixing_levels_in_one_log_is_a_break(tmp_path, monkeypatch):
    monkeypatch.setenv(EVENT_KEY_ENV_VAR, KEY_A)
    log = _seed(tmp_path, n=3)

    events = _read_events(tmp_path)
    forged = {"seq": 4, "ts": time.time(), "phase": "1", "kind": "probe",
              "payload": {}, "prev_hash": events[-1]["hash"],
              "hash_alg": HASH_ALG_HMAC, "key_id": "0" * 16}
    forged["hash"] = event_digest(forged, KEY_A.encode("utf-8"))
    # strip the keyed marker: an unkeyed event inside a keyed log
    forged.pop("hash_alg")
    forged.pop("key_id")
    forged["hash"] = event_hash(forged)
    _write_events(tmp_path, events + [forged])

    v = log.verify_chain()
    assert v["ok"] is False
    assert v["broken_at"] == 3
    assert "mixed keyed/unkeyed" in v["reason"]


def test_unsupported_hash_alg_is_a_break(tmp_path, monkeypatch):
    _no_key(monkeypatch)
    log = _seed(tmp_path, n=2)
    events = _read_events(tmp_path)
    events[0]["hash_alg"] = "sha512-truncated"      # invented algorithm
    _write_events(tmp_path, events)

    v = log.verify_chain()
    assert v["ok"] is False
    assert "unsupported hash_alg" in v["reason"]


def test_key_rotation_is_not_supported(tmp_path, monkeypatch):
    """Swapping the key mid-log is a break, by design (see the no-rotation
    note in state.py). This is the documented cost, not an accident."""
    monkeypatch.setenv(EVENT_KEY_ENV_VAR, KEY_A)
    log = _seed(tmp_path, n=3)
    monkeypatch.setenv(EVENT_KEY_ENV_VAR, KEY_B)     # "rotate"

    v = log.verify_chain()
    assert v["ok"] is False
    assert "key id mismatch" in v["reason"]
    assert v["log_keyed"] is True and v["keyed"] is False

    # and the run cannot quietly continue on the new key either: appending to
    # a log we cannot verify is refused rather than silently extending it
    with pytest.raises(EventChainError) as ei:
        log.emit("1", "after_rotation", {})
    assert KEY_B not in str(ei.value) and KEY_A not in str(ei.value)
    assert "refusing to append" in str(ei.value)
    assert len(_read_events(tmp_path)) == 3          # nothing was appended
    assert log.verify_chain()["ok"] is False


def test_keyed_log_without_the_key_is_not_reported_as_ok(tmp_path, monkeypatch):
    """Fail-closed: an unverifiable log is never waved through."""
    monkeypatch.setenv(EVENT_KEY_ENV_VAR, KEY_A)
    log = _seed(tmp_path, n=3)
    monkeypatch.delenv(EVENT_KEY_ENV_VAR, raising=False)

    v = EventLog(tmp_path).verify_chain()
    assert v["ok"] is False
    assert "no key material" in v["reason"]
    assert v["keyed"] is False and v["log_keyed"] is True
    assert v["key_source"] is None


def test_deleting_the_pin_is_the_disclosed_limit(tmp_path, monkeypatch):
    """Honest boundary: the pin is a speed bump, not a wall.

    Anyone who can delete files under .sciforge/ can delete the pin, and the
    downgrade rewrite then verifies. That is the residual risk of the keyed
    levels, stated rather than papered over -- HMAC still separates "can write
    the log" from "knows the key", it just cannot also make the pin
    undeletable.
    """
    monkeypatch.setenv(EVENT_KEY_ENV_VAR, KEY_A)
    log = _seed(tmp_path, n=4)
    pin = tmp_path / ".sciforge" / EVENT_LEVEL_FILENAME
    assert pin.exists()

    _recompute_chain_unkeyed(tmp_path)
    assert log.verify_chain()["ok"] is False      # pin catches it

    pin.unlink()                                   # attacker has write access
    monkeypatch.delenv(EVENT_KEY_ENV_VAR, raising=False)
    v = EventLog(tmp_path).verify_chain()
    assert v["ok"] is True                         # ...and now it does not
    assert v["keyed"] is False


def test_wiping_the_log_of_a_pinned_workspace_is_a_break(tmp_path, monkeypatch):
    """The cheapest attack: delete the log instead of rewriting it. The pin is
    only ever written alongside a keyed event, so "pin present, log empty" is
    a wipe -- and the pinless (old) design could not see it at all."""
    monkeypatch.setenv(EVENT_KEY_ENV_VAR, KEY_A)
    log = _seed(tmp_path, n=3)
    assert (tmp_path / ".sciforge" / EVENT_LEVEL_FILENAME).exists()

    _events_path(tmp_path).unlink()

    v = EventLog(tmp_path).verify_chain()
    assert v["ok"] is False, v
    assert "empty event log" in v["reason"]
    # the incremental path agrees, including replay(strict=True)
    fresh = EventLog(tmp_path)
    assert fresh.integrity()["ok"] is False
    with pytest.raises(EventChainError) as ei:
        fresh.replay(strict=True)
    assert "empty event log" in str(ei.value)
    # an unpinned workspace is unaffected: a genuinely fresh log is fine
    _no_key(monkeypatch)
    assert EventLog(tmp_path / "fresh").verify_chain()["ok"] is True
    assert EventLog(tmp_path / "fresh").replay(strict=True) == []


def test_pin_is_written_once_and_is_not_created_for_unkeyed_logs(
        tmp_path, monkeypatch):
    monkeypatch.setenv(EVENT_KEY_ENV_VAR, KEY_A)
    log = _seed(tmp_path, n=5)
    pin = tmp_path / ".sciforge" / EVENT_LEVEL_FILENAME
    first = pin.read_text()
    assert json.loads(first)["key_id"] == log.verify_chain()["key_id"]

    # a second EventLog over the same keyed log does not rewrite the pin
    EventLog(tmp_path).emit("1", "more", {})
    assert pin.read_text() == first

    # an unkeyed workspace never grows one
    _no_key(monkeypatch)
    _seed(tmp_path / "plain", n=2)
    assert not (tmp_path / "plain" / ".sciforge" / EVENT_LEVEL_FILENAME).exists()


# --------------------------------------------------------------------------- #
# 8. the write path under a key still holds together
# --------------------------------------------------------------------------- #
def test_two_instances_keep_a_keyed_chain_linked(tmp_path, monkeypatch):
    monkeypatch.setenv(EVENT_KEY_ENV_VAR, KEY_A)
    a, b = EventLog(tmp_path), EventLog(tmp_path)
    e1 = a.emit("0", "run_started", {})
    e2 = b.emit("1", "x", {})
    e3 = a.emit("2", "y", {})
    assert [e1["seq"], e2["seq"], e3["seq"]] == [1, 2, 3]
    assert e2["prev_hash"] == e1["hash"] and e3["prev_hash"] == e2["hash"]
    v = EventLog(tmp_path).verify_chain()
    assert v["ok"] is True and v["keyed"] is True
    assert v["total"] == 3


def test_keyed_log_survives_a_torn_tail(tmp_path, monkeypatch):
    monkeypatch.setenv(EVENT_KEY_ENV_VAR, KEY_A)
    log = _seed(tmp_path, n=2)
    with open(_events_path(tmp_path), "a", encoding="utf-8") as f:
        f.write('{"seq": 3, "ts": 1.0, "phase": "0", "kind": "half')
    assert [e["kind"] for e in log.replay()] == ["probe", "probe"]
    assert log.verify_chain()["ok"] is True

    ev = log.emit("0", "after_torn", {})
    assert ev["seq"] == 3
    assert log.verify_chain()["ok"] is True


@pytest.mark.skipif(sys.platform == "win32", reason="flock is POSIX-only")
def test_concurrent_writers_keep_a_keyed_chain_intact(tmp_path, monkeypatch):
    """The cross-process flock path must behave identically under a key."""
    monkeypatch.setenv(EVENT_KEY_ENV_VAR, KEY_A)
    EventLog(tmp_path).emit("0", "run_started", {"run_id": "X"})

    child = (
        "import sys, os\n"
        "sys.path.insert(0, sys.argv[2])\n"
        "from sciforge.state import EventLog\n"
        "from pathlib import Path\n"
        "log = EventLog(Path(sys.argv[1]))\n"
        "for i in range(int(sys.argv[3])):\n"
        "    log.emit('1', 'burst', {'i': i, 'pid': os.getpid()})\n"
    )
    procs = [subprocess.Popen(
        [sys.executable, "-c", child, str(tmp_path), str(REPO / "kernel"), "10"],
        stdout=subprocess.PIPE, stderr=subprocess.PIPE) for _ in range(3)]
    for p in procs:
        out, err = p.communicate(timeout=180)
        assert p.returncode == 0, err.decode()[-800:]

    log = EventLog(tmp_path)
    events = log.replay()
    v = log.verify_chain()
    assert len(events) == 1 + 3 * 10
    assert v["ok"] is True, v
    assert v["keyed"] is True and v["key_level"] == "keyed_env"
    seqs = [e["seq"] for e in events]
    assert len(set(seqs)) == len(seqs)
    assert seqs == list(range(1, len(seqs) + 1))
    assert sum(1 for e in events if e["prev_hash"] == GENESIS_HASH) == 1
