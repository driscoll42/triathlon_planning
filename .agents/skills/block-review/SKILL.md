---
name: block-review
description: >-
  Run a multi-agent weekly (7-day) or 4-week (28-day) mesocycle training audit
  using 4 dedicated sport specialists (Run Analyst, Bike Analyst, Swim Analyst,
  Strength Analyst) in parallel followed by a Cross-Sport MPC Synthesizer. Use
  whenever the user asks for a weekly review, 4-week block review, mesocycle
  audit, or multi-sport trend analysis.
---

# Multi-Sport Block Review Skill (Weekly / 4-Week Mesocycle)

Orchestrates a parallel 4-specialist review (`Run`, `Bike`, `Swim`, `Strength`) over deterministic telemetry extracted by `triplan.io.workout_review`, followed by a cross-sport MPC & safety synthesis.

## How to Run

Pick the first option your harness supports: A needs a `run_workflow` tool, B needs `invoke_subagent`, and C works in any agent (Claude Code, Codex, others).

### Option A — Dynamic Workflow (Preferred)
Call `run_workflow` pointing at [scripts/block_review_workflow.py](./scripts/block_review_workflow.py):
- **Weekly review (7 days):**
  `ScriptPath`: `<repo_root>/.agents/skills/block-review/scripts/block_review_workflow.py`
  `Args`: `{"days": 7, "date": "<YYYY-MM-DD>"}` (optional: `"current_week"`, `"last_test_week"`, `"record": false`)
- **4-week mesocycle review (28 days):**
  `Args`: `{"days": 28, "date": "<YYYY-MM-DD>"}`

The workflow:
1. Runs `python -m triplan.io.workout_review` once to build the deduplicated block JSON brief.
2. Fans out 4 specialist agents concurrently (`parallel`) using the role briefs in `agents/`:
   - [Run Analyst](./agents/run_analyst.md)
   - [Bike Analyst](./agents/bike_analyst.md)
   - [Swim Analyst](./agents/swim_analyst.md)
   - [Strength Analyst](./agents/strength_analyst.md)
3. Synthesizes all 4 reports alongside `cross_sport_summary` (80/20 polarity, 48h peaks, `HEUR-004`, `ADR-011` CP retests, Garmin readiness).

### Option B — Direct Subagent Invocation (Fallback)
If launching specialists manually via `invoke_subagent`, first run:
```bash
python -m triplan.io.workout_review --days 7 --date <YYYY-MM-DD> --format json
```
Then pass each sport slice + the matching `agents/<sport>_analyst.md` prompt to an `invoke_subagent` (`research` or `self`) call, and synthesize the returned JSON findings against `docs/INVARIANTS.md`.

### Option C — Any Other Harness
1. Run the extractor once, as in Option B (`--days 28` for a mesocycle review). Never re-derive its numbers by hand.
2. Give each specialist its rubric from `agents/` plus only these parts of the JSON brief:

   | Specialist | Brief keys (all also get `window`) |
   |---|---|
   | Run | `thresholds.run_cp`, `sports.Run`, `cross_sport_summary.cp_retest_evaluation.Run`, `cross_sport_summary.deadlift_run_collisions` |
   | Bike | `thresholds.bike_cp`, `sports.Bike`, `cross_sport_summary.cp_retest_evaluation.Bike` |
   | Swim | `thresholds.swim_css`, `sports.Swim` |
   | Strength | `sports.Strength`, `cross_sport_summary.deadlift_run_collisions` |

3. If your harness has a subagent tool and permits its use here, run the four specialists in parallel. Otherwise work through the four rubrics yourself, one at a time, finishing each report before starting the next.
4. Each report states `sport`, `status` (`nominal`, `watch`, `action_required` or `no_data`), `key_metrics`, `findings` and `recommendations`.
5. Synthesize the four reports with `cross_sport_summary` against `docs/INVARIANTS.md`: 80/20 polarity, 48h peaks, `HEUR-004` collisions, readiness `alpha_d` and `ADR-011` CP retests. Cite only numbers present in the brief.
