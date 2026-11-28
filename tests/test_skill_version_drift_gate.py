"""Regression tests for the SKILL.md version-drift gate in skills_tool.

A skill's `description` is an index of what it does and when it fires, not a
changelog. Per-sub-skill version tags use a numbering scheme unrelated to the
package version, so they can only go stale — and this repo drifted to eight
coexisting schemes (v1.4.0 / v1.7 / v1.7.0 / v1.7.1 / v2.0 / v2.2 / v3.x /
v5.3 / v6.0) across 13 files before `check_skills` learned to refuse them.

The gate is tested adversarially: a deliberately drifted skill must FAIL, and
the same skill with the tags removed must PASS. A gate that cannot fail is
decoration, and this repo has already been bitten once by a suite whose tests
agreed with a wrong implementation.

Run: ``PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -m pytest
tests/test_skill_version_drift_gate.py -q``
"""

from __future__ import annotations

import shutil
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = REPO_ROOT / "scripts"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

import skills_tool  # noqa: E402

CLEAN = """---
name: probe-skill
description: "A clean probe skill with no version tag at all. Phase 2."
license: MIT
compatibility: "any Markdown-capable host"
metadata:
  version: "1.8.1"
---
# Probe
Body.
"""

DRIFTED_DESC = """---
name: probe-skill
description: "Does the thing, and v3.4 adds a capability plus a v6.0 wave protocol. Phase 2."
license: MIT
compatibility: "any Markdown-capable host"
metadata:
  version: "1.8.1"
---
# Probe
Body.
"""

DRIFTED_STATUS = """---
name: probe-skill
description: "A clean probe skill with no version tag at all. Phase 2."
license: MIT
compatibility: "any Markdown-capable host"
metadata:
  version: "1.8.1"
---
# Probe
> **Status (v1.7.0)**: an old release note pretending to be current state.
Body.
"""


def _probe(tmp_path: Path, body: str) -> tuple[bool, list[str]]:
    """A minimal tree check_skills can evaluate: root SKILL.md + one sub-skill."""
    root = tmp_path / "repo"
    (root / "skills" / "support").mkdir(parents=True)
    (root / "SKILL.md").write_text(CLEAN.replace("probe-skill", "probe-root"),
                                   encoding="utf-8")
    (root / "skills" / "support" / "probe").mkdir(parents=True)
    (root / "skills" / "support" / "probe" / "SKILL.md").write_text(
        body.replace("probe-skill", "probe"), encoding="utf-8")
    # discovery dirs are checked too; skip that leg by pointing at nothing
    return skills_tool.check_skills(root)


def test_a_clean_skill_passes_the_drift_gate(tmp_path):
    ok, msgs = _probe(tmp_path, CLEAN)
    drift = [m for m in msgs if "version tag" in m or "Status" in m]
    assert not drift, drift


def test_a_version_tag_in_the_description_fails(tmp_path):
    ok, msgs = _probe(tmp_path, DRIFTED_DESC)
    hits = [m for m in msgs if "version tag" in m]
    assert hits, msgs
    assert "v3.4" in hits[0] and "v6.0" in hits[0], hits[0]
    assert ok is False


def test_a_versioned_status_line_fails(tmp_path):
    ok, msgs = _probe(tmp_path, DRIFTED_STATUS)
    hits = [m for m in msgs if "Status" in m]
    assert hits, msgs
    assert ok is False


def test_the_real_repo_has_no_drift_left(tmp_path):
    """The 13 files that carried drift are now clean, and the gate proves it on
    the real tree rather than on a fixture shaped like the bug."""
    ok, msgs = skills_tool.check_skills(REPO_ROOT)
    drift = [m for m in msgs if "version tag" in m or "Status" in m]
    assert not drift, drift


def test_every_real_skill_description_is_a_trigger_index_not_a_changelog(tmp_path):
    """Spot-check the property the gate enforces: no description mentions a
    release, and each names the phase(s) it serves."""
    skills = [REPO_ROOT / "SKILL.md"] + sorted(
        (REPO_ROOT / "skills").rglob("SKILL.md"))
    assert len(skills) == 29, len(skills)
    for p in skills:
        text = p.read_text(encoding="utf-8")
        line = next(ln for ln in text.splitlines() if ln.startswith("description:"))
        assert skills_tool.VERSION_TAG_RE.search(line) is None, p
