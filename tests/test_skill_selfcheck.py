"""Every non-trivial skill must carry an executable self-check that references real gates."""
from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "scripts"))
import gate_all  # noqa: E402
import validate_verdicts as vv  # noqa: E402
from _skill_selfcheck_map import HEADING, MAP  # noqa: E402


@pytest.mark.parametrize("key", sorted(MAP))
def test_skill_has_real_selfcheck(key):
    arts, gates = MAP[key]
    text = (REPO / "skills" / key / "SKILL.md").read_text(encoding="utf-8")
    assert HEADING in text, f"{key} lost its Closed-Loop Self-Check section"
    section = text.split(HEADING, 1)[1].split("\n## ", 1)[0]
    m = re.search(r"gate_all\.py <workspace> --only ([\w,]+)", section)
    assert m, f"{key}: no runnable gate_all command"
    cited = m.group(1).split(",")
    assert cited == list(dict.fromkeys(gates))
    for g in cited:
        assert g in gate_all.GATE_NAMES or g == "validate_verdicts", f"{key}: unknown gate {g}"
    for a in arts:
        assert a in vv.REGISTRY, f"{key}: {a} is not a registered verdict"
        assert a in section


def test_every_skill_is_verifiable_or_explicitly_exempt():
    exempt = {"orchestrator/auto-pipeline", "support/intake-triage", "support/experiment-ladder",
              "support/ablation-planner"}  # these carry their own dedicated scripts (tested elsewhere)
    on_disk = {str(p.parent.relative_to(REPO / "skills"))
               for p in (REPO / "skills").glob("*/*/SKILL.md")}
    missing = on_disk - set(MAP) - exempt
    assert not missing, f"skills with no verification contract: {sorted(missing)}"
    for e in exempt - {"orchestrator/auto-pipeline"}:
        body = (REPO / "skills" / e / "SKILL.md").read_text(encoding="utf-8")
        assert re.search(r"scripts/\w+\.py", body), f"{e} exempt but names no script"


def test_gate_all_only_accepts_every_cited_gate(tmp_path):
    names = sorted({g for _a, gs in MAP.values() for g in gs} - {"validate_verdicts"})
    r = subprocess.run([sys.executable, str(REPO / "scripts" / "gate_all.py"), "--list"],
                       capture_output=True, text=True)
    assert r.returncode == 0
    for n in names:
        assert n in r.stdout, n
