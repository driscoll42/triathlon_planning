---
id: PRD-006
type: prd
domain: mpc
title: "Workout coaching notes"
status: IN_PROGRESS
created_at: 2026-12-19
updated_at: 2026-12-19
supersedes: []
depends_on: ["PRD-005"]
affects_services: []
one_liner: "Show the purpose and prescription of each workout."
---

# PRD-006 · TASK-081

## 1. Overview & Architectural Objective
Give the shared journal and CLI useful coaching context from the prescribed work.

## 2. Problem Statement & Empirical Evidence
The 40-minute STR_SM1_CORE demo shows four unknown fields and seven exercises in one paragraph.

## 3. Target Goals (Measurable Outcomes)
Keep all seven doses, rest, warm-up and cooldown visible and distinguish evidence from interpretation.

## 4. Non-Goals (Strict Negative Scope — DO NOT TOUCH)
No model calls, solver changes or modifications of stored plans.

## 5. System Invariants & Guardrails (`docs/INVARIANTS.md`)
Never fabricate reasons, change loads or override a hold.

## 6. Deterministic Technical Requirements & Tasks
Parse top-level separators only. Explain observed exercises, prior outcomes and plan annotations. Preserve raw input and explicit unknown selection evidence.

## 7. Linked Empirical Experiments (If Applicable)
A model comparison would require a separate study.

## 8. Acceptance Gates (Definition of Done)
Demo renders structured strength and useful coaching without reimport. Test malformed input, escaping, corrections and pauses.

## 9. Open Questions (Halt Gate)
- [x] No model requirement.
