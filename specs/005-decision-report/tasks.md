# Tasks: Decision report

**Input**: `specs/005-decision-report/spec.md` and `plan.md`

**Prerequisites**: `specs/004-evals-cost-report` and `specs/003-scheduling-memory` merged. Their tests pass. Constitution applies.

**Tests**: the shape test is written first and must fail while `docs/decision-report.md` is still the placeholder.

## Phase 1: Failing shape test

- [ ] T001 Write `tests/test_decision_report.py` so it fails on the current placeholder: require the five targets, forbid `TBD` in the evidence table, require a go or no-go for each of the five patterns, and require one `Overall:` line
- [ ] T002 Extend that test to fail if the file contains a non-empty `ANTHROPIC_API_KEY=` or `LANGSMITH_API_KEY=` assignment
- [ ] T003 Extend that test to read the repo tree and fail if a path named `cto-os` was added, or if `pyproject.toml` gained a cto-os dependency. The test only checks this repository

## Phase 2: User Story 1 - Fill the evidence (Priority: P1)

**Goal**: Five rows with measurements and pointers. No `TBD`.

**Independent Test**: T001's assertions about the table pass. The rest of the suite is unchanged.

- [ ] T004 [US1] Run `uv run pytest tests/test_resume.py tests/test_schedule.py tests/test_evals.py` and keep the pass counts for the report text. Do not skip failures
- [ ] T005 [US1] Run `uv run poc-agent report` and quote the total, ceiling, reuse rate, and resume lines. If the ledger is empty, quote zeros and write "no live call recorded"
- [ ] T006 [US1] Replace the placeholder body of `docs/decision-report.md` with the filled table, the cost section (observed total and ceiling 50), the commit SHA, and the date 30 December 2026. Result cells are `pass` or `fail` plus the measurement

## Phase 3: User Story 2 - Recommendation (Priority: P1)

**Goal**: A go or no-go per pattern, plus an overall call. No cto-os change.

**Independent Test**: T001 sees five pattern lines and one overall line. T003 sees no cto-os path.

- [ ] T007 [US2] Write `Pattern:` go or no-go for checkpoint and resume, scheduled reuse, file memory, offline evals, and cost, from the evidence rows. Mixed rows stay mixed; do not collapse them into a single line
- [ ] T008 [US2] Write `Overall: go` only when the report records a live run Bruno approved and a total strictly under US$50. Otherwise write `Overall: no-go` and name the missing condition. Do not start a live call from this task
- [ ] T009 [US2] Write that cto-os was not modified and that an overall `go` would be carried out later, outside this repository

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
4. Write the per-pattern calls and the overall call. Overall `go` needs Bruno's approved live run and a total under US$50.
5. Full pytest. Stop. Do not open cto-os.

## Notes

- Do not invent measurements that the commands did not print.
- Do not commit `data/` or a SQLite ledger.
- Do not merge the pull request.
