# Decision report

Status: placeholder. PR5 completes this report on December 30, 2026.

## Question

Which persistent-agent patterns from this proof of concept are worth carrying forward, and under what limits?

## Patterns in scope

- Checkpoint and resume
- Scheduled runs that reuse prior results
- File memory
- Offline evals
- Cost

This repository does not change the owner's separate cto-os system. Any later use of these patterns happens in that system on its own.

## Evidence

| Criterion | Target | Result | Evidence |
| --- | --- | --- | --- |
| Resume after forced interruption | 5/5 without redoing paid steps | TBD | |
| Scheduled run reuses the previous result | >= 90% of test triggers | TBD | |
| Eval regression | None across 2 prompt or model changes | TBD | |
| Total spend | Under US$50 | TBD | |
| External writes | Zero (read-only agent) | TBD | |

## Cost

Ceiling: US$50 (`POC_COST_CEILING_USD`). PR2 adds the cost guard: track spend via LangSmith, and stop runs and alert before the ceiling.

| Item | USD |
| --- | --- |
| Observed total | TBD |
| Ceiling | 50 |

## Decision

TBD.

## Follow-ups

TBD.
