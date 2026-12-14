# Tasks: Decision report

**Input**: `specs/005-decision-report/spec.md` and `plan.md`

**Prerequisites**: `specs/004-evals-cost-report` and `specs/003-scheduling-memory` merged. Their tests pass. Constitution applies.

**Tests**: the shape test is written first and must fail while `docs/decision-report.md` is still the placeholder.

## Phase 1: Failing shape test

- [ ] T001 Write `tests/test_decision_report.py` so it fails on the current placeholder: require the five targets, forbid `TBD` in the evidence table, and require `Recommendation: go` or `Recommendation: no-go`
- [ ] T002 Extend that test to fail if the file contains a non-empty `ANTHROPIC_API_KEY=` or `LANGSMITH_API_KEY=` assignment
- [ ] T003 Extend that test to read the repo tree and fail if a path named `cto-os` was added, or if `pyproject.toml` gained a cto-os dependency. The test only checks this repository

## Phase 2: User Story 1 - Fill the evidence (Priority: P1)

**Goal**: Five rows with measurements and pointers. No `TBD`.

**Independent Test**: T001's assertions about the table pass. The rest of the suite is unchanged.

- [ ] T004 [US1] Run `uv run pytest tests/test_resume.py tests/test_schedule.py tests/test_evals.py` and keep the pass counts for the report text. Do not skip failures
- [ ] T005 [US1] Run `uv run poc-agent report` and quote the total, ceiling, reuse rate, and resume lines. If the ledger is empty, quote zeros and write "no live call recorded"
- [ ] T006 [US1] Replace the placeholder body of `docs/decision-report.md` with the filled table, the cost section (observed total and ceiling 50), the commit SHA, and the date 30 December 2026. Result cells are `pass` or `fail` plus the measurement

## Phase 3: User Story 2 - Recommendation (Priority: P1)

**Goal**: One go/no-go line. No cto-os change.

**Independent Test**: T001 sees the recommendation line. T003 sees no cto-os path.

- [ ] T007 [US2] Set `Recommendation: go` only if all five rows pass. Otherwise set `Recommendation: no-go`. State that this is the holding rule while spec FR-006 is open, and copy FR-006 into Follow-ups
- [ ] T008 [US2] State whether a live call was recorded. Copy spec FR-007 into Follow-ups as open. Do not start a live call to change the recommendation
- [ ] T009 [US2] Write that cto-os was not modified and that a `go` would be carried out later, outside this repository

## Phase 4: Regression

- [ ] T010 Run `uv run ruff check .` and `uv run pytest` with no API keys
- [ ] T011 Re-read `docs/decision-report.md` for secrets, for a cto-os edit, and for any `TBD` left in the evidence table

## Dependencies & Execution Order

- Phase 1 before Phase 2 (the test fails on the placeholder).
- Phase 2 before Phase 3 (the recommendation depends on the five results).
- Phase 2 cannot start until PR3 and PR4 are merged. This spec PR does not perform Phase 2.
- Phase 4 last.

### Milestone order

`001` → `002` → `003` → `004` → `005`. This document is the last implementation milestone.

## Implementation Strategy

1. Land the failing test.
2. Collect pytest and `poc-agent report` output.
3. Fill the markdown from that output only.
4. Apply the holding rule for the recommendation.
5. Full pytest. Stop. Do not open cto-os.

## Notes

- Do not invent measurements that the commands did not print.
- Do not commit `data/` or a SQLite ledger.
- Do not merge the pull request.
