"""Skill packaging with frozen revisions (S14).

Lesson from ScienceDiscovery's progressive disclosure, adapted to our CLI (no UI):
- A skill package is addressed by (skill_id, revision, package_hash) — the hash
  locks SKILL.md + references at run start, so mid-run disk edits cannot change
  what the model reads (anti drift + replayability).
- The prompt stays light: pointer paths + hash, never full content inlined
  (matches our own methodology-and-context-contract).
- A writable extensions area is reserved (self-evolution output goes THERE,
  never into the frozen tree) — the substrate for S15.
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import time
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]


def _iter_package_files(skill_dir: Path):
    """All regular files inside `skill_dir`, excluding bytecode caches."""
    for p in sorted(skill_dir.rglob("*"), key=lambda q: q.relative_to(skill_dir).as_posix()):
        if not p.is_file():
            continue
        rel_parts = p.relative_to(skill_dir).parts
        if "__pycache__" in rel_parts or p.suffix == ".pyc":
            continue
        yield p


def package_hash(skill_dir: Path) -> str:
    """Deterministic hash over all staged files in a skill package (sorted order)."""
    h = hashlib.sha256()
    for p in _iter_package_files(skill_dir):
        h.update(p.relative_to(skill_dir).as_posix().encode("utf-8"))
        h.update(p.read_bytes())
    return h.hexdigest()[:16]


def stage(ws: Path, skill_paths: list[str]) -> dict:
    """Copy selected skill packages into the workspace's frozen snapshot.

    Returns manifest {skill_id: {revision, hash, path}}. Files staged 0444 (read-only).
    """
    snap = ws / ".sciforge" / "skills-snapshot"
    ext = ws / ".sciforge" / "skill-extensions"  # writable self-evolution area (S15)
    manifest: dict[str, dict] = {}
    for rel in skill_paths:
        src = (REPO_ROOT / rel)
        if not src.exists():
            continue
        skill_id = src.parent.name if src.name == "SKILL.md" else src.name
        dst_dir = snap / skill_id
        if dst_dir.exists():
            for existing in dst_dir.rglob("*"):
                if existing.is_file():
                    os.chmod(existing, 0o644)
        dst_dir.mkdir(parents=True, exist_ok=True)
        if src.is_dir():
            shutil.copytree(src, dst_dir, dirs_exist_ok=True)
        else:
            shutil.copy2(src, dst_dir / src.name)
            for sibling in ("references", "scripts"):
                sib_src = src.parent / sibling
                if src.name == "SKILL.md" and sib_src.is_dir():
                    sib_dst = dst_dir / sibling
                    if sib_dst.exists():
                        for existing_sib in sib_dst.rglob("*"):
                            if existing_sib.is_file():
                                os.chmod(existing_sib, 0o644)
                    shutil.copytree(
                        sib_src,
                        sib_dst,
                        dirs_exist_ok=True,
                        ignore=shutil.ignore_patterns("__pycache__", "*.pyc"),
                    )
        digest = package_hash(dst_dir)
        manifest[skill_id] = {"revision": digest, "package_hash": digest,
                              "source": rel, "staged_at": time.time()}
        for f in dst_dir.rglob("*"):
            if f.is_file():
                os.chmod(f, 0o444)  # frozen tree is read-only at host level too
    ext.mkdir(parents=True, exist_ok=True)
    (snap / "MANIFEST.json").write_text(json.dumps({
        "schema_version": "1.0",
        "repo_revision": _repo_revision(),
        "skills": manifest}, indent=2))
    return manifest


def verify(ws: Path, *, expected_manifest_hash: str | None = None) -> dict:
    """Re-hash the staged tree against MANIFEST: any edit/removal = integrity FAIL."""
    snap = ws / ".sciforge" / "skills-snapshot"
    mf = snap / "MANIFEST.json"
    if not mf.exists():
        if expected_manifest_hash:
            return {"integrity": "FAIL", "violations": [("MANIFEST.json", "missing")]}
        return {"integrity": "NOT_STAGED"}
    try:
        raw_bytes = mf.read_bytes()
    except OSError:
        return {"integrity": "FAIL", "violations": [("MANIFEST.json", "unreadable")]}
    if expected_manifest_hash:
        actual_hash = hashlib.sha256(raw_bytes).hexdigest()
        if actual_hash != expected_manifest_hash:
            return {"integrity": "FAIL", "violations": [("MANIFEST.json", "manifest_hash_mismatch")]}
    try:
        man = json.loads(raw_bytes.decode("utf-8"))
        skills_map = man["skills"]
        if not isinstance(skills_map, dict):
            raise ValueError("skills must be a dict")
    except (ValueError, KeyError, UnicodeDecodeError):
        return {"integrity": "FAIL", "violations": [("MANIFEST.json", "corrupt")]}
    bad = []
    for sid, info in skills_map.items():
        d = snap / sid
        if not d.exists():
            bad.append((sid, "missing"))
            continue
        if not isinstance(info, dict) or package_hash(d) != info.get("package_hash"):
            bad.append((sid, "hash_mismatch"))
    return {"integrity": "PASS" if not bad else "FAIL", "violations": bad}


def _repo_revision() -> str:
    try:
        return subprocess_rev()
    except Exception:
        return "unknown"


def subprocess_rev() -> str:
    import subprocess
    return subprocess.run(["git", "-C", str(REPO_ROOT), "rev-parse", "--short", "HEAD"],
                          capture_output=True, text=True, timeout=10).stdout.strip() or "unknown"
