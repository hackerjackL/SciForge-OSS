# Auto Review Loop — Difficulty Variants, Debate & Output Templates

> Detailed prompts, schemas, and round templates referenced by [SKILL.md](../SKILL.md).

## Phase A Output Format & Difficulty Variants (Hard / Nightmare)

**Output format:**

```text
## Self-Review Report — Round N/MAX_ROUNDS

### Score: X/10

### Verdict: ready / almost / not ready

### Critical Weaknesses (ranked by severity)
1. [Weakness] — [location] — [minimum fix]
2. ...

### Minor Issues
1. [Issue] — [location] — [suggested fix]

### Strengths
1. [Strength]
2. ...

### Self-Reviewer Notes
[Free-form commentary, suspicions, what to track next round]
```

**Key rule**: The agent must re-read the artifacts from scratch — do NOT rely on memory of having written them. If in doubt, re-read the source files.

##### Hard — Structured Self-Review + Reviewer Memory

Same as medium, but **prepend Reviewer Memory** to the self-review:

```text
## Self-Review Report — Round N/MAX_ROUNDS

### Reviewer Memory (persistent across rounds)
[Paste full contents of REVIEWER_MEMORY.md here]

IMPORTANT: You have memory from prior rounds. Check whether your
previous suspicions were genuinely addressed or merely sidestepped.
Be skeptical of convenient omissions in your own work.

### Score: X/10
### Verdict: ready / almost / not ready
### Critical Weaknesses (ranked by severity)
...
### Memory Update
List any new suspicions, unresolved concerns, or patterns to track.
```

##### Nightmare — Independent Re-Derivation

The agent independently re-derives the key claims from scratch, without looking at its own prior derivation scripts. Then compares the results.

**Prompt**: Same as hard, but add:
```
## Independent Re-Derivation
Before scoring, independently re-derive the key claim(s) from first principles.
Do NOT look at your prior derivation scripts. Write fresh SymPy code.
Then compare the new result with the original. Report ANY discrepancy.
```

**Key difference**: In nightmare mode, the agent cannot trust its own prior work — it must re-derive from scratch. This catches unconscious assumptions and hidden errors.


## Refinement, Memory, Debate & Documentation Phases (B.5 / B.6 / Checkpoint / C / D / E / E.5)

#### Phase B.5: Self-Reviewer Memory Update (hard + nightmare only)

**Skip entirely if self-review difficulty is `medium`.**

After parsing the assessment, update `REVIEWER_MEMORY.md` in the project root:

```markdown
# Reviewer Memory

## Round 1 — Score: X/10
- **Suspicion**: [what the reviewer flagged]
- **Unresolved**: [concerns not yet addressed]
- **Patterns**: [recurring issues the reviewer noticed]

## Round 2 — Score: X/10
- **Previous suspicions addressed?**: [yes/no for each, with reviewer's judgment]
- **New suspicions**: [...]
- **Unresolved**: [carried forward + new]
```

**Rules**:
- Append each round, never delete prior rounds (audit trail).
- If the reviewer's response includes a "Memory update" section, copy it verbatim.
- This file is passed back to the reviewer in the next round's Phase A — it is the reviewer's persistent memory.

#### Phase B.6: Self-Debate Protocol (hard + nightmare only)

**Skip entirely if self-review difficulty is `medium`.**

After the self-review assessment, the agent switches role to "defender" and gets a chance to **rebut** its own review points.

**Step 1 — Agent as Defender:**

For each weakness the self-review identified, the agent writes a structured response:

```markdown
### Rebuttal to Weakness #1: [title]
- **Accept / Partially Accept / Reject**
- **Argument**: [why this criticism might be invalid, already addressed, or based on a misunderstanding]
- **Evidence**: [point to specific SymPy script, numerical check, or prior round fixes]
```

Rules for the defense:
- Must be honest — do NOT fabricate evidence or misrepresent derivations.
- Can point out factual errors in the self-review (misread proof, wrong metric, etc.).
- Can argue a weakness is out of scope or would require unreasonable effort.
- Maximum 3 rebuttals per round (pick the most impactful to contest).

**Step 2 — Agent as Adjudicator:**

Switch back to "adjudicator" role and rule on each rebuttal:

```
- SUSTAINED (defense is valid, withdraw this weakness)
- OVERRULED (original criticism stands, explain why)
- PARTIALLY SUSTAINED (revise the weakness to a narrower scope)
```

Then update the score if any weaknesses were withdrawn.

**Step 3 — Update score and action items** based on the ruling:
- SUSTAINED weaknesses: remove from action items.
- OVERRULED: keep as-is.
- PARTIALLY SUSTAINED: revise scope.

Append the full debate transcript to `.sciforge/audits/AUTO_REVIEW.md` under the round's entry.

#### Human Checkpoint (if enabled)

**Skip this step entirely if `HUMAN_CHECKPOINT = false`.**

When `HUMAN_CHECKPOINT = true`, present the review results and wait for user input:

```text
Round N/MAX_ROUNDS review complete.

Score: X/10 — [verdict]
Top weaknesses:
1. [weakness 1]
2. [weakness 2]
3. [weakness 3]

Suggested fixes:
1. [fix 1]
2. [fix 2]
3. [fix 3]

Options:
- Reply "go" or "continue" → implement all suggested fixes
- Reply with custom instructions → implement your modifications instead
- Reply "skip 2" → skip fix #2, implement the rest
- Reply "stop" → end the loop, document current state
```

Wait for the user's response. Parse their input:
- **Approval** ("go", "continue", "ok", "proceed"): proceed to Phase C with all suggested fixes.
- **Custom instructions** (any other text): treat as additional / replacement guidance for Phase C. Merge with reviewer suggestions where appropriate.
- **Skip specific fixes** ("skip 1,3"): remove those fixes from the action list.
- **Stop** ("stop", "enough", "done"): terminate the loop, jump to Termination.

#### Phase C: Implement Fixes (if not stopping)

For each action item (highest priority first):
1. **Derivation changes**: Write / modify SymPy scripts, attempt the symbolic proof for a qualitative-only outcome.
2. **Run numerical sanity checks**: Deploy to sandbox (CPU, Python), parameter sweeps, counterexample searches.
3. **Analysis**: Run verification, collect results, update figures / tables.
4. **Documentation**: Update project notes and review document.

Prioritization rules:
- Skip fixes requiring excessive compute (flag for manual follow-up).
- Skip fixes requiring external data not available.
- Prefer reframing / analysis over new derivations when both address the concern.
- Always implement fidelity upgrades (cheap, high impact — e.g., attempt the symbolic proof for a numerical-only outcome).

#### Phase D: Wait for Results

If derivations/checks were launched:
- Monitor running SymPy scripts / sandbox jobs for completion.
- Collect results from `derivations/{problem_id}/`.
- **Derivation quality check** — verify the SymPy chain completed without gaps; verify numerical sanity checks used independent parameters.

#### Phase E: Document Round

Append to `.sciforge/audits/AUTO_REVIEW.md`:

```markdown
## Round N (timestamp)

### Assessment (Summary)
- Score: X/10
- Verdict: [ready/almost/not ready]
- Key criticisms: [bullet list]

### Self-Review Raw Response

<details>
<summary>Click to expand full self-review response</summary>

[Paste the COMPLETE raw self-review output here — verbatim, unedited.
This is the authoritative record. Do NOT truncate or paraphrase.]

</details>

### Self-Debate Transcript (hard + nightmare only)

<details>
<summary>Click to expand debate</summary>

**Defense Argument:**
[paste rebuttal]

**Adjudicator Ruling:**
[paste ruling — SUSTAINED / OVERRULED / PARTIALLY SUSTAINED for each]

**Score adjustment**: X/10 → Y/10

</details>

### Actions Taken
- [what was implemented/changed]

### Results
- [derivation outcomes, if any]

### Status
- [continuing to round N+1 / stopping]
- Difficulty: [medium/hard/nightmare]
```

**Write `.sciforge/verdicts/REVIEW_STATE.json`** with current round, score, verdict, and any pending derivations.

**Append to `findings.md`** (when `COMPACT = true`): one-line entry per key finding this round:
```markdown
- [Round N] [positive/negative/unexpected]: [one-sentence finding] (fidelity: qualitative → numerical)
```

Increment round counter → go to Phase E.5.

#### Phase E.5: Write Review Ledger

After documenting each round, update `.sciforge/verdicts/REVIEW_LEDGER.json` (machine-readable verdict — it lives in the verdicts/ directory like every other machine-readable verdict, NOT in audits/). This is the authoritative machine-readable record for downstream skills (`/citation-audit`, `/paper-writing` Phase 0.5, external verifier `scripts/verifiers/verify_review_ledger.sh`).

**Format** (single JSON object, latest state overwrites — NOT a JSONL stream; the round history lives in `details.rounds[]`, schema: `schemas/REVIEW_LEDGER.schema.json`):

```json
{
  "audit_skill": "auto-review-loop",
  "verdict": "PASS",
  "reason_code": "score_above_threshold",
  "summary": "2 review rounds; final score 7 >= 6; loop finalized.",
  "generated_at": "2026-07-20T14:30:00Z",
  "details": {
    "rounds": [
      {
        "round": 1,
        "timestamp": "2026-07-20T14:30:00Z",
        "score": 5,
        "verdict": "almost",
        "phase": "documented",
        "key_criticisms": ["Missing symbolic proof for outcome O3", "No counterexample search for regime |λ|>1"],
        "action_items": ["Attempted SymPy proof for O3 (success)", "Ran counterexample sweep for |λ|>1 (none found)"],
        "statistical_gate": {"data_type": "synthetic", "status": "PASS"},
        "blockers_remaining": ["Full regime verification for |λ|>1"]
      },
      {
        "round": 2,
        "timestamp": "2026-07-20T15:10:00Z",
        "score": 7,
        "verdict": "ready",
        "phase": "finalized",
        "final_score": 7,
        "final_verdict": "ready",
        "total_rounds": 2
      }
    ]
  }
}
```

**Envelope fields**: `audit_skill` / top-level `verdict` (6-state: PASS/WARN/FAIL/NOT_APPLICABLE/BLOCKED/ERROR) / `reason_code` / `summary` / `generated_at` — rewritten at every update.

**Per-round fields** (each entry of `details.rounds[]`):
- `round` (int): round number (1-indexed)
- `timestamp` (string): ISO 8601 UTC
- `score` (number): reviewer score this round
- `verdict` (string): review-loop vocabulary `ready` / `almost` / `not_ready` (NOT the 6-state envelope vocabulary)
- `phase` (string): `documented` (work rounds) or `finalized` (the termination entry)
- `key_criticisms` (string[]): top reviewer concerns
- `action_items` (string[]): fixes implemented this round (documented rounds)
- `statistical_gate` (object, optional): `data_type` + gate status for empirical claims
- `blockers_remaining` (string[], optional): unresolved issues
- `fidelity_delta` (object, optional): fidelity level changes per outcome

At termination, append one final `details.rounds[]` entry with `phase: "finalized"` carrying `final_score`, `final_verdict`, and `total_rounds` (no `action_items` needed), and set the envelope's top-level `verdict`/`summary` accordingly.


## Structured Self-Review Template for Round 2+

For rounds 2+, the agent switches back to "senior reviewer" role and re-reads the updated artifacts:

```text
[Round N update]

Since your last self-review, the following fixes were implemented:
1. [Action 1]: [result]
2. [Action 2]: [result]
3. [Action 3]: [result]

Updated results table:
[paste fidelity levels per outcome]

Now, as senior reviewer, re-read the updated artifacts and re-assess:
1. Score this work 1-10 for a top venue
2. Were the remaining concerns from the previous round addressed?
3. Are there new weaknesses introduced by the fixes?
4. State clearly: is this READY for submission? Yes/No/Almost
```

