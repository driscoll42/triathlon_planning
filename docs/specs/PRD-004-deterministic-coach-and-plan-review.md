---
id: PRD-004
type: prd
domain: mpc
title: "Deterministic coach and plan review"
status: IN_PROGRESS
created_at: 2026-12-19
updated_at: 2026-12-19
supersedes: []
depends_on: ["PRD-003", "ADR-005", "ADR-019", "ADR-017"]
affects_services: ["control", "cli"]
one_liner: "Explain the plan from actuals and preview safe repairs before any calendar change."
---

# PRD-004 · Deterministic coach and plan review

## 1. Overview & Architectural Objective

Answer three athlete questions locally. What do I do today? What changed since last week? If I missed a key workout, what can still fit? Release the first two as read-only CLI reports before offering repair previews. Keep the current plan authoritative.

## 2. Problem Statement & Empirical Evidence

The local *Deterministic Hybrid Coach Architecture* §§4–8 proposes a dashboard, automated reviews, new physiological models and verified exports together. Split delivery by what can be verified independently.

- EXP-005 found 6 duplicate rides in 2,020 files. EXP-006 reports 270 HRV nights. Neither establishes complete training days or paired subjective labels. Audit availability before fitting anything.
- PRD-003 supplies session and block diagnostics. Reuse those measures. The missing link is the exact plan version visible when the athlete acted.
- In control/mpc.py, reoptimize_remaining_week fixes days strictly before today. A Thursday morning ride completed before a Thursday afternoon check needs explicit protection. Test this before allowing a suggestion.
- EXP-007 supplies an eight-season regression matrix. Its feasibility results do not establish rescue quality or the research paper's latency estimates.

## 3. Target Goals (Measurable Outcomes)

Every recommendation traces to a plan version, dated observation or solver record. Identical snapshots produce identical normalized output. Zero silent writes, unsupported reason claims or edits to protected sessions. Target median morning interaction under 20 seconds in TASK-069.

## 4. Non-Goals (Strict Negative Scope — DO NOT TOUCH)

Defer background Monday/Thursday jobs, automatic 21-day publishing, chat, new CP/CSS estimates, heat conversions, fitted fitness curves and costly solver explanations. Revisit only with a documented decision the current report cannot answer and a separate validation plan. No diagnosis, symptom-based clearance or automatic training through reported illness or pain.

## 5. System Invariants & Guardrails (`docs/INVARIANTS.md`)

Use the existing profile, SPEC.md telemetry and manual thresholds, current carry-in, WeekModel and independent safety checks. Never relax an invariant for adherence. Keep private events in ignored local storage separate from the lineage DB. Store UTC instants, IANA zone and original local training date. Reject ambiguous local times until resolved. Keep offline replay network-free and within existing solve limits.

## 6. Deterministic Technical Requirements & Tasks

See [backlog](../BACKLOG.md#phase-5--deterministic-coach) for dependencies and test cases. [Local command guide](../COACH.md). CLI under src/triplan/cli.py with orchestration in src/triplan/control/coach.py. One versioned report feeds text, JSON and any later UI.

- [x] TASK-064–066 establish the dated evidence and feedback ledger.
- [x] TASK-067 ships Today and Week. Include action, planned steps, reason, observations with units and timestamps, uncertainty, and next check. Distinguish a measured margin from a proven cause. Missing evidence must be visible.
- [x] TASK-068 offline prototype only. EXP-012 rejected release. The experiment returns a proposed diff bound to input and plan revisions. Include preserved, moved, shortened and dropped sessions, load changes, solve status and gap. Invalidate on any changed input.
- [ ] TASK-069–070 evaluate the interface and staging adapter separately. Approval records local intent only. The offline handoff passed its fake-provider checks. The terminal pilot awaits timed athlete trials. A later release decision governs external writes.

Example acceptance case — Wednesday swim has no upload. Thursday shows “completion unknown” and requests reconciliation. After an explicit miss and pool closure, the preview explains the unavailable slot, preserves Saturday's anchor and Sunday rest, and offers a drop if no verified substitute fits.

## 7. Linked Empirical Experiments (If Applicable)

[EXP-011](../experiments/EXP-011.md) gates initialization changes. [EXP-012](../experiments/EXP-012.md) gates repair previews. EXP-013–015 independently gate further shadow research. A null result keeps the current policy. No experiment authorizes a production change.

## 8. Acceptance Gates (Definition of Done)

- [x] Fixture smoke tests `python -m triplan coach today --as-of 2026-12-17` and `python -m triplan coach week --as-of 2026-12-17` on the isolated example fixture agree on plan ID and unresolved swim. Verify no outbound calls or plan mutations.
- [x] Default pytest suite passed 536 tests on 2026-12-19. The isolated 155-session import and pause/review/resume smoke test left source CSVs untouched. Read-only checks cover unchanged ledger bytes. Use the existing planner without the coach subcommand for rollback. The offline prototype has no production solver hook.

## 9. Open Questions (Halt Gate)

- [x] The advisory scope can proceed independently. Data sufficiency, repair quality and interface value have explicit gates below in the backlog. External activation stays out of scope.
