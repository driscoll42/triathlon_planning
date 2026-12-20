---
id: ADR-039
type: adr
domain: integrations
title: "TrainingPeaks calendar live writes require explicit opt-in"
status: ACTIVE # PROPOSED | ACTIVE | SUPERSEDED | DEPRECATED
created_at: 2026-12-20
supersedes: []        # e.g., ["ADR-001", "EXP-002"] -> Automatically marks those nodes SUPERSEDED in SQLite!
validated_by: []      # e.g., ["EXP-005"]
affects_services: []  # e.g., ["core", "db"]
one_liner: "TrainingPeaks calendar writes stay off unless --push AND TRIPLAN_TP_LIVE_WRITES=1; dry run is default; never call the live API in tests."
---

# `ADR-039`: TrainingPeaks calendar live writes require explicit opt-in

## 1. Context & Problem
TASK-087 adds a manual plan-export path (`scripts/sync_plan_to_tp.py`) that POSTs/PUTs planned workouts to the athlete's TrainingPeaks calendar using a private, cookie-authenticated API. TASK-078 requires live writes to stay disabled pending a separate release decision, and the user has not authorized them. A bare `--push` flag is too easy to run by habit or by an agent.

## 2. Considered Alternatives
1. **CLI flag only (Rejected):** `--push` alone is one keystroke from a live calendar mutation and does not protect library callers.
2. **Ship without any write path (Rejected):** Loses the reviewed, tested implementation; the gate achieves the same safety.
3. **Two-key opt-in enforced in the library (ADOPTED):** `--push` plus environment variable `TRIPLAN_TP_LIVE_WRITES=1`.

## 3. Decision & Production Invariant
- **Target Component / Path:** `src/triplan/io/trainingpeaks.py` (`require_live_calendar_writes`, `_calendar_write_with_retry`, `sync_plan_week_to_calendar`) and `scripts/sync_plan_to_tp.py`.
- **Locked Parameters / Contract:** Dry run is the default and makes no network calls. Any POST/PUT, and any live sync (including its read calls), raises `LiveWritesDisabledError` unless `TRIPLAN_TP_LIVE_WRITES` is exactly `1`. The CLI exits 2 with a clear message. Completed calendar workouts are never overwritten, even with `--force`.
- **Enforcement Mechanism:** `tests/test_tp_calendar_sync.py` (mocked HTTP only; gate, dry-run, idempotency, 429 backoff, partial failure, auth abort).

## 4. Empirical Evidence & Validation Lineage
- **Validated By:** Mocked-HTTP unit tests; no live API call has been made.
- **Supersedes:** None. Separate from TASK-078 (coach-rescue handoff via the TASK-070 fake); this ADR does not release live writes for that path.

## 5. Consequences & Trade-Offs
- **Positive:** Accidental live writes are impossible without a deliberate per-run environment opt-in.
- **Negative / Operational Cost:** One extra step when the owner does want a live push; the private API shapes (athlete ID, `workoutDay` format) remain unverified against the real service.
- **When to Revisit:** At the TASK-078 release decision or if TrainingPeaks offers an official API.
