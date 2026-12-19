# Local coach · PRD-004 and PRD-005

[Import and update history](COACH_HISTORY.md) · [Dashboard and timing trials](COACH_WEB.md)

The coach reads a versioned local ledger. It never changes a training plan or calls a calendar service. Running the commands below with a dedicated ledger leaves the default athlete record untouched. Use the project Python environment from the repo root.

## Try it on a separate ledger

The week-one Monday below is illustrative. Choose the actual start Monday before importing an undated plan into the default ledger.

```powershell
python -m triplan coach --ledger data/coach/demo.sqlite3 import-plan training_plans/level0_hybrid_20w_daily.csv --plan-id demo --first-date 2026-12-14
python -m triplan coach --ledger data/coach/demo.sqlite3 today
python -m triplan coach --ledger data/coach/demo.sqlite3 week --json
python -m triplan coach --ledger data/coach/demo.sqlite3 review
```

Omit `--ledger` for the private default at `data/coach/ledger.sqlite3`. Local dates default to America/Chicago. Supply `--timezone Europe/Paris` before the subcommand for another IANA zone. Inputs are available from import time. A dated CSV can supply Date, Session_ID, Start_At (offset required), Timezone, Anchor and Brick_Run_Min alongside Sport, Code, Duration_min and Description. Keep explicit session IDs stable across plan edits. For undated CSVs, changes to the date or code generate new IDs. A plan import is a whole revision. Review historical comparisons against the appropriate revision.

## Daily use

- Enter an optional morning observation with `python -m triplan coach check-in --stress 3 --no-illness`. A correction replaces that day's form. Blank fields stay unknown. Reported concerns suspend suggestions. No diagnosis is made.
- Use `python -m triplan coach today`. Live readiness uses the existing Garmin file reader. Historical `--as-of 2026-12-17` means end of that local day, bounded by now. For an exact cutoff pass an offset-aware ISO timestamp. Historical reports exclude unversioned wellness files. Reconstructed training history is unsuitable for prospective forecasting.
- Import a completed activity via `python -m triplan coach import-fit PATH.fit`, optionally appending `--session-id ID` to link a specific session. Alternatively use `import-actuals PATH.json` for a normalized ActualsStore. Use a single source per activity. Different IDs can produce ambiguous records. Suspected duplicate rides require reconciliation. Missing uploads never confirm a miss.
- Log a result with `python -m triplan coach outcome ID --date YYYY-MM-DD --effort 6 --status completed`. Other statuses are shortened and confirmed_missed. Record a completion reason or override with `--reason` or `--override`. Use `review` for recent outcomes and `week` for the next seven days. The trailing windows exclude today. Margins use recorded activity only, rounded two-day peaks and the current athlete profile. Missing loads can overstate them.
- Use `export` only in a private terminal. It prints the event history. `delete-feedback --check-in YYYY-MM-DD` or `delete-feedback --outcome ID` deletes all versions for that key. Separately generated exports and replay manifests are independent private copies.

## Weekly review and performance history

Run `python -m triplan coach web` for the loopback dashboard or `python -m triplan coach review --json` for the full report. Current readiness prefers imported wellness whenever available. Refresh the cache and run sync-history to pick up changes. Historical reports only use observations available by the selected cutoff.

Optional plan columns include Phase, Race, Anchor, Purpose, Selection_reason and Constraints. Use true for race and anchor flags. These are annotations from the selected plan. Without recorded evidence the coach leaves the selection reason unknown. A small load margin cannot establish which solver rule selected a workout.

Monday review uses the previous local Monday through Sunday and the remaining marked priorities this week. It counts unknown and confirmed missed separately. The 7, 30 and 84 day windows end yesterday. Their weekly averages divide total logged minutes by elapsed weeks, including gaps. Read them alongside upload coverage. A replaced plan can change historical adherence counts.

Trends group FIT records by sport, recorder, sub-sport, 15-minute duration band and 20-watt mean power band. Running requires Stryd developer power. Efficiency uses normalized power divided by mean heart rate. Decoupling reports the percentage drop in efficiency between halves. Estimated lifting maxima come from the lifting export, grouped by exercise and equipment. The JSON includes daily medians for each group seen on at least two dates. Text shows six recent series. These are descriptive comparisons. Recorder identity alone cannot establish the power sensor, conditions or position.

After a manually verified test, log its date with e.g. `python -m triplan coach test-date bike 2026-12-01 --position aero --protocol two-point`. Use upright for road testing or running for run. Only cycling accepts mlss. This records test age from the stated date without changing CP. EXP-018 and EXP-020 still require independent benchmarks before interpreting trends or adding prompts.

## Pause and resume

```powershell
python -m triplan coach control pause --until 2027-01-04 --reason travel
python -m triplan coach week
python -m triplan coach control review --revision REVISION --reason reviewed
python -m triplan coach control resume --revision REVISION --reason ready
```

Use the revision printed by the report. Pause expiry is local midnight. Break is indefinite. Switch selects a recorded revision with `--revision`. Reject and undo record local decisions. A fresh review is required for resume. These controls govern the coach only. They do not govern separate sync scripts.

## Opt-in pilot and validation

`python -m triplan coach today --pilot` opens the keyboard pilot. T, W and R navigate. C opens the check-in. Confirming a form saves it to the selected ledger. On a demo ledger, compare plain CLI and pilot using ten matched scenarios (missing plan, date gap, rest, unresolved upload, scheduled session, reduced readiness, completed day, pain, illness and break). Alternate order per pair. Start timing when each report appears and stop after saving. Record the intended action before revealing the expected answer. Retain the pilot only after 10/10 correct actions, a lower median than CLI and a median below 20 seconds. Automated tests check the displayed actions. Human timings are outstanding.

## Offline study

```powershell
python scripts/replay_coach.py --audit --workers 6
python scripts/replay_coach.py --experiment EXP-011 --repeats 5
```

The audit parses the archive and writes a private `data/coach/replay.json`. Regenerate it after new evidence. EXP-011 accepts an optional `data/coach/daily_load.json` list of date, run_strain, run_tss and verified_complete values. Never fill gaps as rest. EXP-012 regenerates eight simulated seasons and can take substantial time. EXP-013 and EXP-014 screen evidence only. EXP-015 also tests synthetic steps on copies of recorder-level means. See the [experiment ledger](experiments/INDEX.md) for decisions and limitations. No experiment activates a policy.
