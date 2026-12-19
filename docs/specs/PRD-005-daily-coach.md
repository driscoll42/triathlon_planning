---
id: PRD-005
type: prd
domain: mpc
title: "Daily coach"
status: IN_PROGRESS
created_at: 2026-12-19
updated_at: 2026-12-19
supersedes: []
depends_on: ["PRD-004"]
affects_services: []
one_liner: "Import local history and explain the training week."
---

# Engineering PRD: Daily coach (`PRD-005`)

## 1. Overview & Architectural Objective
Extend the private PRD-004 ledger and shared report with incremental history, local forms and evidence-backed reviews.

## 2. Problem Statement & Empirical Evidence
EXP-012 recovered 149 of 303 disruptions and exceeded the churn limit. Historical inventory lacked contemporaneous check-ins. Neither gap can be closed by assuming compliance.

## 3. Target Goals (Measurable Outcomes)
Repeat imports without duplicating loads. Reproduce frozen reports. Require all ten paired actions correct and median entry below 20 seconds per form.

## 4. Non-Goals (Strict Negative Scope — DO NOT TOUCH)
No automatic CP changes, new solver defaults, public endpoints or live calendar changes.

## 5. System Invariants & Guardrails (`docs/INVARIANTS.md`)
Keep personal data in ignored local storage. Use timezone-aware cutoffs, atomic updates and loopback-only serving. Preserve historical uncertainty and all Tier-0 rules.

## 6. Deterministic Technical Requirements & Tasks
- TASK-071/072 add import-history, sync-history and history-status under triplan coach.
- TASK-073/074 and TASK-069 compare local web and terminal feedback against the CLI.
- TASK-075/076 and TASK-079 extend review with session evidence, Monday summaries and descriptive trends.
- TASK-077 tests offline rescue. TASK-078 requires passing rescue and a merged adapter before connection.

## 7. Linked Empirical Experiments (If Applicable)
EXP-016 gates rescue. EXP-017 and EXP-019 gate reconstruction and matching changes. EXP-018 and EXP-020 gate interpretation and prompts.

## 8. Acceptance Gates (Definition of Done)
Run the coach and full test suites, check CLI and web on temporary ledgers, and sync lineage under 7,500 startup tokens. Keep human trials and failed or unscored studies open. Stop the web process and revert to a pre-import copy for rollback.

## 9. Open Questions (Halt Gate)
- [x] No pending design decision. Release gates remain explicit.
