---
id: PRD-007
type: prd
domain: mpc
title: "Training progress dashboard"
status: ACTIVE
created_at: 2026-12-19
updated_at: 2026-12-19
supersedes: []
depends_on: ["PRD-005"]
affects_services: ["coach"]
one_liner: "Compare recorded weeks and revisit consistent training with chart guidance."
---

# Training progress (TASK-085)

## 1. Overview
Explore training history in the local journal.

## 2. Problem Statement
Review provides trailing totals but lacks a visual comparison between weeks.

## 3. Target Goals
Add a read-only Progress view to the loopback journal with 4, 8 and 12 week
windows, a historical shortcut and chart interpretations.

## 4. Non-Goals
No change to plan, readiness or thresholds.

## 5. System Invariants
Use records available
now, grouped by activity date through a completed Sunday. Separate volume,
frequency, scored endurance load, zone coverage and repeated observations.
Keep unknown days visible. Exclude duplicate rides.

## 6. Deterministic Technical Requirements
Use reconciled activities in coach_progress.py and rank weeks by distinct days.
Preserve pauses, script-free rendering and ledger isolation.

## 7. Linked Empirical Experiments
EXP-017 and EXP-018 still gate reconstruction and performance inference.

## 8. Acceptance Gates
Verify date boundaries, sparse records, comparisons, escaping and local HTTP
behavior with pytest. Check narrow and wide layouts against imported history.
