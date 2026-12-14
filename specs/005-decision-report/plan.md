# Implementation Plan: Decision report

**Branch**: `005-decision-report` | **Date**: 2026-12-14 | **Spec**: [spec.md](spec.md)

**Input**: Feature specification from `specs/005-decision-report/spec.md`

## Summary

After PR3 and PR4 are merged, fill `docs/decision-report.md` from their test results and from one offline `poc-agent report` run against the local ledger the owner already has (or against an empty ledger if no live run exists). Add one pytest that checks the report's shape. Do not call a model to produce the prose. Do not touch cto-os.

## Technical Context

**Language/Version**: Python 3.11+ for the shape test. The deliverable is markdown.

**Primary Dependencies**: none added

**Storage**: the report is committed. The ledger is not.

**Testing**: `tests/test_decision_report.py` reads the markdown file only

**Target Platform**: the repository document the owner reads on 30 December 2026

**Project Type**: documentation plus one offline test

**Performance Goals**: not applicable

**Constraints**: constitution. No secrets in the markdown. No external writes. No cto-os diff. No CI schedule. Haiku 5.5 and US$50 remain the limits the report judges, not limits the report changes.

**Scale/Scope**: one document, five rows, one recommendation

## Constitution Check

*GATE: must pass before the implementation PR is opened.*

- Read-only: the report describes the agent. Writing the markdown file is a repository edit in the implementation PR, not an agent tool write.
- Secrets: quote costs and test names only. Do not paste `.env` or keys.
- Offline tests: the new test reads a file.
- Guard and Haiku: unchanged. No new call is added to make the report look better.
- Delivery: this is implementation PR5, after PR4. Owner merges. Due date 30 December 2026 is the document's stated date, not a reason to skip CI.

FR-006 and FR-007 stay open. The holding rule in the spec assumptions is what the author uses if the owner has not answered: single `go` only when all five rows pass; single `no-go` if any row fails; say plainly whether a live call exists. Do not invent a per-pattern split as the official recommendation while FR-006 is open. The open question is copied into the report's follow-ups.

## Project Structure

### Documentation (this feature)

```text
specs/005-decision-report/
├── spec.md
├── plan.md
└── tasks.md

docs/decision-report.md          # filled in the implementation PR
tests/test_decision_report.py    # added in the implementation PR
```

### Source Code (repository root)

No new agent module. `src/poc_agent/` is not required to change. If a test import is needed, import nothing from the agent except what the file-read test already avoids.

**Structure Decision**: Keep the path the README already names: `docs/decision-report.md`. Do not create a second report.

## Design

### Table

Use the placeholder's columns: Criterion, Target, Result, Evidence.

| Criterion | Target | Evidence the result must cite |
| --- | --- | --- |
| Resume after forced interruption | 5/5 without redoing paid steps | `tests/test_resume.py` and the pytest summary (5 passed) |
| Scheduled run reuses the previous result | at least 90% of test triggers | `tests/test_schedule.py` (the 10-trigger case, 9 reuses) |
| Eval regression | none across 2 prompt or model changes | `tests/test_evals.py` (20 cases, zero regressions) |
| Total spend | under US$50 | quoted `poc-agent report` total and ceiling |
| External writes | zero | `tests/test_tools.py` and the offered-tool assertion in the checkpoint or resume tests |

Result cells are `pass (<measurement>)` or `fail (<measurement>)`.

### Recommendation section

One line: `Recommendation: go` or `Recommendation: no-go`.

The next paragraph names the stack (Deep Agents, LangGraph SQLite checkpointer, local cost guard, file memory, cron-style tick, offline evals) and states that adopting it, if the recommendation is go, happens later outside this repository. This POC did not modify cto-os.

### What the author runs

1. `uv run pytest` and record the counts for the resume, schedule, and eval tests.
2. `uv run poc-agent report` against `POC_DATA_DIR` if the owner has a local ledger. If the only ledger is empty, quote that report and say no live call was recorded.
3. Write the markdown from those outputs. Do not fabricate a non-zero spend.

### Test

`tests/test_decision_report.py`:

- file exists
- evidence table contains the five targets
- the evidence table has no `TBD`
- the file contains `Recommendation: go` or `Recommendation: no-go`
- the file contains `cto-os` only as the system that was not modified
- the file does not contain `ANTHROPIC_API_KEY=` with a non-empty value (the name may appear only to say keys are absent)

The test does not shell out to a model.

## Complexity Tracking

A holding rule for an unanswered go/no-go split is a documentation constraint, not a new subsystem. It keeps PR5 from inventing a per-pattern adoption plan the owner has not chosen.

## Constitution check after design

The only product change is the report and its shape test. No agent behavior, no spend, no cto-os, no secrets. Gate passes.
