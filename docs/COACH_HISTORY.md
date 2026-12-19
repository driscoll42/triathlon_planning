# Local coach history

The importer reads local exports only. Refresh the Garmin cache through your existing workflow first. Run from the repository root in the project environment. The default ledger is `data/coach/ledger.sqlite3`. For a trial, supply `--ledger data/coach/trial.sqlite3` before the command name on every invocation.

## Onboard

```powershell
python -m triplan coach --timezone America/Chicago import-history --workers 4
python -m triplan coach --timezone America/Chicago import-history --apply --workers 4
python -m triplan coach history-status
python -m triplan coach review
```

The first command previews the import without creating or writing the ledger. Check the dates, conflicts and exclusions before applying. Both commands parse the source files, which can take minutes for a large archive. A single worker is the default.

Use `--data-dir PATH` after `import-history` or `sync-history` to point to a different data directory with the same layout. Use one athlete and one source tree per ledger.

| Source below the data directory | What the coach retains |
| --- | --- |
| `garmin/activities/fit_files/` and `fit_files/` | Completed FIT observations, device, local date and loads calculated with the profile in effect at import. |
| `garmin/wellness/` | Nightly HRV, resting heart rate and sleep score by Garmin calendar date from the three summary JSON exports. |
| `lifting/parsed_lifting_history.json` | Working sets and exercises by date, for trend review. A lifting log alone supplies no session duration or verified daily load. |

Imports are marked reconstructed and only available from the actual import timestamp. Original upload times and historical thresholds are unknown. Store the ledger and its exports privately. The ledger retains prior revisions and relative source names. Deleting a file from the cache does not erase its ledger history.

## Daily use

```powershell
python -m triplan coach sync-history --dry-run
python -m triplan coach sync-history
python -m triplan coach sync-history --daily
```

Choose the second command for a single update or the third for a foreground loop. The loop runs immediately, waits 24 hours after success and retries import errors after 15 minutes. Leave the terminal open. Ctrl+C stops the loop. It installs no scheduler, fetches no remote data and makes no calendar changes. Run one importer at a time.

The importer rescans the cache, skips unchanged FIT content and compares daily values so late uploads and corrections can be included. It retains the original local dates for unchanged records. Use the relevant timezone for new FIT imports. Corrected files with changed timestamps should replace the original file at the same path. Same-sport FIT starts under 300 seconds apart use the existing device priority. Conflicting values for a single daily key are withheld. Existing ambiguous plan matches stay in review.

## Read the status

- `last_success` records the last committed batch. Failed transactions preserve the previous records and checkpoint. Individual invalid observations can be excluded from a successful batch.
- `changed` counts inserted or revised history entries, including duplicate classifications. Repeating the same batch updates the checkpoint without duplicating loads.
- `accepted` counts usable source entries in this scan before FIT deduplication. `records` counts current retained observations after deduplication. `excluded`, `parse_errors`, `duplicates` and `conflicts` explain missing evidence. Parse errors are a subset of exclusions.
- `stale_sync` means the last successful scan was over 48 hours ago or is absent. A source is flagged stale if absent or its latest retained observation is over two local days old or unknown. This is a reminder to check coverage, especially for intermittent sources such as lifting.
- `unobserved_days` counts gaps between the first and last observation. No missing day is inferred to be rest. EXP-017 and EXP-019 remain gated on independently verified evidence.
