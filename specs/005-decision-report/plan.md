# Implementation Plan: Decision report

**Branch**: `005-decision-report` | **Date**: 2026-12-14 | **Spec**: [spec.md](spec.md)

**Input**: Feature specification from `specs/005-decision-report/spec.md`

## Summary

After PR3 and PR4 are merged, fill `docs/decision-report.md` from their test results, from `poc-agent report`, and from the LangSmith query result if the operator has run it. Add one pytest that checks the report's shape. Write a go or no-go for each pattern and an overall call. Overall `go` is allowed only when Bruno has approved at least one live run and the quoted total is under US$50. Do not call a model to produce the prose. Do not touch the owner's other systems.

## Technical Context

**Language/Version**: Python 3.11+ for the shape test. The deliverable is markdown.

**Primary Dependencies**: none added

**Storage**: the report is committed. The ledger is not.

**Testing**: `tests/test_decision_report.py` reads the markdown file only

**Target Platform**: the repository document the owner reads on 30 December 2026

**Project Type**: documentation plus one offline test

**Performance Goals**: not applicable

**Constraints**: constitution. No secrets in the markdown. No external writes. No diff against the owner's other systems. No CI schedule. Haiku 5.5 and US$50 remain the limits the report judges, not limits the report changes.

**Scale/Scope**: one document, five rows, one recommendation

## Constitution Check

*GATE: must pass before the implementation PR is opened.*

- Read-only: the report describes the agent. Writing the markdown file is a repository edit in the implementation PR, not an agent tool write.
- Secrets: quote costs and test names only. Do not paste `.env` or keys.
- Offline tests: the new test reads a file.
- Guard and Haiku: unchanged. No new call is added to make the report look better.
- Delivery: this is implementation PR5, after PR4. Owner merges. Due date 30 December 2026 is the document's stated date, not a reason to skip CI.

Mixed results are a go or no-go per pattern plus an overall call. Overall `go` requires a live run Bruno approves and a total under US$50. If either condition is missing, write `Overall: no-go` and say which condition failed. Do not start that live run from the report task.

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

One line per pattern, then the overall call:

```text
Pattern: checkpoint and resume — go
Pattern: scheduled reuse — go
Pattern: file memory — no-go
Pattern: offline evals — go
Pattern: cost — go
Overall: no-go
```

The example shows the shape, not a predicted result. Each line is `go` or `no-go` from the evidence row for that pattern. `Overall: go` is written only when the report also records a live run Bruno approved and a total strictly under US$50. Otherwise `Overall: no-go`.

The next paragraph names the stack (Deep Agents, LangGraph SQLite checkpointer, local cost guard, file memory, the daily 08:00 America/Sao_Paulo tick, offline evals) and states that adopting it, if the overall call is go, happens later outside this repository. This POC did not modify the owner's other systems.

### What the author runs

1. `uv run pytest` and record the counts for the resume, schedule, and eval tests.
2. `uv run poc-agent report` against `POC_DATA_DIR` if the owner has a local ledger. If the only ledger is empty, quote that report. A zero total is still under 50 and is not an overall `go`.
3. Record whether Bruno approved a live run. If he did not, the overall call is `no-go`. Do not start a live run while writing the report.
4. Write the markdown from those outputs. Do not fabricate a non-zero spend or an approved live run.

### Test

`tests/test_decision_report.py`:

- file exists
- evidence table contains the five targets
- the evidence table has no `TBD`
- the file contains the five `Pattern:` lines and one `Overall: go` or `Overall: no-go` line
- if the overall line is `go`, the file also names Bruno's approved live run and a total under 50
- the file names the owner's other systems only as systems that were not modified
- the file does not contain `ANTHROPIC_API_KEY=` with a non-empty value (the name may appear only to say keys are absent)

The test does not shell out to a model.

## Complexity Tracking

Per-pattern calls plus an overall call is the decision the owner asked for. The overall `go` gate (approved live run, total under US$50) stops an offline-only report from recommending adoption.

## Constitution check after design

The only product change is the report and its shape test. No agent behavior, no spend started by the report, no edits to the owner's other systems, no secrets. An overall `go` still depends on a live run Bruno approves under the existing ceiling. Gate passes. The constitution does not need an amendment.
