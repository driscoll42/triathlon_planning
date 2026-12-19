# Local training journal

Start with the [demo ledger](COACH.md) or use your default ledger by omitting the ledger argument.

```powershell
python -m triplan coach --ledger data/coach/demo.sqlite3 web --port 8765
```

Open [the journal](http://127.0.0.1:8765/) on the same device. Stop it with Ctrl+C. It adapts to phone widths and only listens on loopback. It has no user authentication. Use a private computer and keep the port off public networks. Other local users and processes can reach it while it runs.

- **Today** shows the CLI action and readiness. Open Morning check-in to enter any known fields. Reporting illness, pain or worsening stiffness pauses suggestions. The hold appears after saving. A manual pause remains in effect until cleared through the CLI.
- **Week** shows the next seven dates including today. Missing plan rows leave a gap. Rest must be explicit.
- **Review** shows Monday summaries, trends, trailing windows and the previous seven days. Open Workout outcome here or on Today. For doubles, use the matching session card. Edits prefill the latest entry. Blank fields save as unknown. Reload after a stale form warning. Each save records its submission time. For an earlier date the exact observation time stays unknown.
- **Season** groups dated sessions by imported Phase. Add Race and Anchor columns with true flags to mark key dates. The journal only shows explicit markers. Gaps cover missing dates between the earliest and latest plan rows.

The journal uses the CLI report and ledger, with no plan or calendar actions. Use [coach commands](COACH.md) to manage controls and delete saved feedback.

## Reading the workout

On Today, Week and Review, recognized workouts show their focus alongside the prescription. Strength exercises appear in order with the recorded sets, reps, loads and rest. The coach preserves commas inside parentheses. Unstructured text stays intact if parsing is uncertain.

“Why this session?” explains recognizable work and provides a cue to reflect on. The following day comes from the plan. A previous effort comes from the last resolved occurrence of the same code and sport. Expand “Plan and activity evidence” for the revision, recorded selection reason and constraints. A missing solver rationale stays unknown. A hold suppresses the coaching cue.

## Timing study

Use separate disposable ledgers for each interface and start every pair from identical data. Prepare one sheet each for pilot, morning and outcome, replacing the group and file name below.

```powershell
python scripts/coach_trials.py morning data/coach/morning.csv
python scripts/coach_trials.py morning data/coach/morning.csv --score
```

Between commands, follow the 20 rows in order. Use plain CLI as the baseline. For the pilot, use the terminal procedure in [COACH.md](COACH.md). For the web forms, start with Today open, or Review for a prior session. Start the stopwatch at the scenario cue, stop at save confirmation, and verify the intended record and resulting action. Enter elapsed seconds in human_seconds and 1 for correct or 0 for incorrect. Alternate which interface goes first as listed. The candidate must be correct on all ten and have a median below 20 seconds. The pilot also needs to beat the CLI median. Keep human timings separate from automated validation.

Automated checks exercise HTTP form submission, corrections, local date handling, stale edits, pause behavior and missing data. The same synthetic Today fixture was inspected in Chrome at 390 and 1200 pixels wide. No athlete timing has been recorded.
