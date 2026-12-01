# Idea Discovery — Type-A Checks, Anti-Garbage Fields, Proximity & BA Protocol

> Progressive-disclosure reference for [`../SKILL.md`](../SKILL.md).

## 1. Anti-Repetition, Proximity Clustering & Cross-Run Meta-Critique

1. **Failed-Idea Persistence (`refine-logs/failed_ideas.json`)**: append `{id, description, reason}` whenever an idea fails (`FALSIFIED`, 6b toy `FAIL`, BA kill, novelty elimination). Run pure-stdlib TF-IDF cosine check before Round 1 expansion (`> 0.78` → reject as `duplicate_failed_idea`) and inject `[failed-ideas prompt injection]` priors.
2. **Surviving Candidate Proximity Clustering** (`kernel/sciforge/s2/ideas.py`): cluster surviving candidates using `proximity_clusters()` / `deduplicate_clusters(max_per_cluster=2)` so MCTS does not waste simulation slots on paraphrased variants of the same mechanism.
3. **Meta-Critique Consumption**: on Phase 2 loopback, read `.sciforge/audits/META_CRITIQUE.json` (if present in bundle `inputs_hint`) to avoid recurring failure modes across candidates.

## 2. Type-A Objective Hard Elimination vs Type-B Quality Sentencing

Never let subjective taste eliminate feasible options, and never waste LLM review calls on objectively impossible ideas:
- **Type-A (0 LLM cost, mechanical)**: require structured spec (`requires_gpu_gb`, `requires_packages`, `data_required`, `data_sources`, `code_snippet`) and check:
  1. Estimated VRAM (`requires_gpu_gb * 1.5`) ≤ available VRAM → else `type_a_gpu_oom_estimated`
  2. Data source reachability → else `type_a_missing_data_source`
  3. Dependency importability → else `type_a_missing_dependency`
  4. Code snippet AST syntax (`ast.parse`) → else `type_a_code_syntax_error`
  Any FAIL eliminates immediately in `MCTS_LOG.md` before Phase 2.5/3.
- **Type-B (LLM peer-review)**: only Type-A PASS ideas proceed to Phase 2.5 falsification & Phase 3 novelty/tournament.

## 3. Mandatory 6 Fields (Anti-Garbage Pre-MCTS Gate)

| Field | Required content | Reject signal |
|---|---|---|
| `insight` | New scientific insight produced | Generic / no mechanistic statement |
| `novelty_delta` | Concrete difference vs closest cited papers | Vague "improves baseline" |
| `falsifiable_claim` | Concrete outcome that would refute the idea | Unfalsifiable claim |
| `mechanism` | Causal chain explaining why it works | Black-box / no mechanism |
| `boundary` | Explicit failure regime/scale | Claims universality |
| `gap_anchor` | Verified `gap-id` from `GAP_REPORT.md` (or ≤2 `exploratory` slots) | Missing/invalid gap-id |

## 4. Backtracking-After (BA) Protocol (vs In-Phase Fallback)

- **In-Phase Fallback (`↻`)**: local failure (6b toy FAIL kills idea; compile warning) → adjacent phase, cap 3 rounds.
- **BA (Bounded 2 Rounds)**: triggered only when **experiments falsify a previously passing core claim**:
  1. `6c_full_FAIL_after_toy_PASS`
  2. `8_logic_FATAL_contradiction`
  3. `14_kill_argument_sustained`
- Record `.sciforge/audits/BA_EVENT.json` (`triggered_by`, `original_idea_id`, `failed_evidence`, `reason`):
  - **BA Round 1**: regenerate 8–12 candidates excluding `original_idea_id` and its DAG subtree.
  - **BA Round 2**: allow explicitly negating the failed assumption H and proposing an alternative mechanism.
  - Exhausted after 2 rounds → `BLOCKED + BA_EXHAUSTED` for human decision.

## 5. Step 3b: `IDEA_DAG_VISUAL.md` Mermaid Template

```mermaid
graph TD
    Q[Problem: {Q-id}] --> T[Idea 1: theoretical]
    Q --> C[Idea 2: computational]
    Q --> QL[Idea 3: qualitative]
    C --> T
    T --> M[MCTS promoted]
    QL --> E[Eliminated]
    M --> F[Final proposal]
```
