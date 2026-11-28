"""Single source of truth: skill -> (verdict artifacts it writes, gate_all gates that verify it).

Consumed by tests/test_skill_selfcheck.py, which fails if a SKILL.md loses its
"Closed-Loop Self-Check" section or cites a gate/verdict that does not exist.
"""
MAP = {
    "meta-skills/domain-signature":  ([], ["validate_verdicts"]),
    "meta-skills/domain-learner":    ([], ["validate_verdicts"]),
    "meta-skills/idea-discovery":    ([], ["gap_gate", "rep_plan_present"]),
    "meta-skills/novelty-check":     ([], ["gap_gate", "idea_viability"]),
    "meta-skills/universal-retrieval": ([], ["gap_gate", "citation_relevance", "doi_gate"]),
    "meta-skills/dynamic-tooling":   ([], ["security_scan", "dep_gate"]),
    "meta-skills/dynamic-sandbox":   ([], ["security_scan", "dep_gate"]),
    "meta-skills/unified-plotting":  (["FIGURE_AUDITS.json"], ["figure_embedding", "figure_style"]),
    "support/adversarial-falsification": (["BLINDSPOT_CHECK.json"], ["validate_verdicts"]),
    "support/method-registry":       ([], ["registry_hash"]),
    "support/experiment-execution":  (["EXPERIMENT_MATRIX.json", "EVALUATION_PROTOCOL.json", "BUDGET_FLOOR.json"],
                                      ["security_scan", "dep_gate", "smoke_gate", "s2_ladder"]),
    "support/theory-derivation":     (["PROOF_AUDIT.json"], ["formal_verifier"]),
    "support/leakage-audit":         (["LEAKAGE_AUDIT.json"], ["validate_verdicts"]),
    "support/logic-verification":    (["LOGIC_VERIFICATION.json"], ["validate_verdicts"]),
    "support/invariant-check":       (["INVARIANT_CHECK.json"], ["inv_g1"]),
    "support/result-to-claim":       ([], ["claim_anchor", "s2_ablation", "arb_verify", "tdal_compute"]),
    "support/paper-writing":         (["PAPER_CLAIM_AUDIT.json", "LEAKAGE_SCRUB.json"],
                                      ["fantasy_gate", "idea_viability", "metric_unity", "claim_witness", "leakage_scan"]),
    "support/quality-gate":          (["QUALITY_GATE.json"], ["quality_gate"]),
    "support/paper-compile":         (["PAPER_COMPILE.json"], ["compile_audit"]),
    "support/auto-review-loop":      (["REVIEW_STATE.json", "REVIEW_LEDGER.json"], ["validate_verdicts", "review_gate"]),
    "support/kill-argument":         (["KILL_ARGUMENT.json"], ["validate_verdicts"]),
    "support/citation-audit":        (["CITATION_AUDIT.json"], ["citation_audit", "citation_support", "doi_gate"]),
    "support/publishability-score":  (["PUBLISHABILITY_SCORE.json"], ["fairness_gate", "submission_ready"]),
    "support/rebuttal":              ([], ["validate_verdicts"]),
}
HEADING = "## Closed-Loop Self-Check"
