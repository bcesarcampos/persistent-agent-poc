# Tasks: Offline evals and cost report

**Input**: `specs/004-evals-cost-report/spec.md` and `plan.md`

**Prerequisites**: `specs/003-scheduling-memory` merged (trigger table and resume tests exist). Constitution applies.

**Tests**: required and written first. No network. No real model. No API keys.

## Phase 1: Graders (blocking)

- [x] T001 Write failing unit tests in `tests/test_evals.py` for G1–G5 using inline dicts (one pass and one fail each). Assert the test module does not import `anthropic`, `langsmith`, or `httpx`
- [x] T002 Implement `grade` in `evals/graders.py` so T001 passes. Standard library only

## Phase 2: User Story 1 - No regression across two variants (Priority: P1)

**Goal**: 20 committed cases, zero regressions, one negative control.

**Independent Test**: `uv run pytest tests/test_evals.py` with no `.env`.

- [x] T003 [US1] Write a failing test that loads `evals/fixtures/case-*.json`, requires exactly 20 files, and fails if any baseline-passing grader fails on `prompt_variant` or `model_variant`
- [x] T004 [US1] Write a failing test that `evals/fixtures/negative-missing-url.json` fails G1 and is not part of the 20
- [x] T005 [US1] Add `evals/prompts/baseline.md` and `evals/prompts/variant.md` and the 20 fixture files plus the negative fixture so T003 and T004 pass. Summaries are written by hand to satisfy the graders. Do not generate them with a model
- [x] T006 [US1] Record in the test docstring that the two changes are one prompt change and one model-output change, matching spec FR-006

**Checkpoint**: The regression test fails if a variant drops a source URL. The negative fixture proves G1 can fail.

## Phase 3: User Story 2 - Cost report (Priority: P1)

**Goal**: Spend per invocation, total versus the ceiling, reuse rate, resume lines. Offline.

**Independent Test**: `tests/test_report.py` with a temporary ledger.

- [x] T007 [US2] Write a failing test: two invocation ids with known decimal costs appear as separate lines and the total matches `Ledger.total_usd()`
- [x] T008 [US2] Write a failing test: 1 paid and 9 reused `schedule_triggers` rows print `reuse_rate=9/10`
- [x] T009 [US2] Write a failing test: zero triggers print `reuse_rate=unavailable`; a missing resume file prints `resume_results=unavailable`; a five-point file with `repeated_paid_steps` 0 prints 5 passing points
- [x] T010 [US2] Write a failing test: with `data/langsmith_cost.json` present, the report prints those figures as `source=langsmith_query`; with the file absent, it prints `langsmith=not_queried` and does not read ledger reconciliation rows as a substitute. `poc-agent report` does not construct a LangSmith client
- [x] T011 [US2] Implement `src/poc_agent/report.py` and `poc-agent report` in `src/poc_agent/cli.py`. Keep `poc-agent cost` output stable (`tests/test_cli.py` and `tests/test_guard.py` still pass)
- [x] T012 [US2] Extend `tests/test_resume.py` so a full 5/5 run writes `resume_results.json` under that test's data dir. The report test does not depend on running the resume tests first

**Checkpoint**: `poc-agent report` exits 0 without a model call. Reuse math uses PR3 rows only.

## Phase 4: User Story 3 - One LangSmith query, not in CI (Priority: P2)

- [x] T013 [US3] Write failing tests in `tests/test_langsmith_query.py`: a fake client records one read and the written JSON matches it; a sentinel `LANGSMITH_API_KEY` is absent from stdout, stderr, and `data/langsmith_cost.json`; an unset key exits non-zero and makes zero client calls. The tests must not call LangSmith
- [x] T014 [US3] Implement `scripts/langsmith_cost_query.py`. It reads `LANGSMITH_API_KEY` from the environment only, never logs or prints it, performs one read-only query, and writes `data/langsmith_cost.json` for `poc-agent report`. No dataset create or upload. The operator runs this once; CI does not
- [x] T015 [US3] Update `evals/README.md`: the dataset is `evals/fixtures/` only and is not uploaded to LangSmith. A live model eval still needs Bruno's approval, uses guarded `poc-agent run`, and is not part of pytest. Do not add an upload command or a GitHub Actions `schedule:`

## Phase 5: Regression

- [x] T016 Run `uv run ruff check .` and `uv run pytest` with no API keys
- [x] T017 Confirm `.github/workflows/ci.yml` is unchanged and still sets `LANGSMITH_TRACING` and `LANGSMITH_TEST_TRACKING` to false

## Dependencies & Execution Order

- Phase 1 before Phase 2.
- Phase 2 and Phase 3 can proceed in parallel after Phase 1 (the report does not import graders).
- Phase 3's resume-file task edits the PR3 test; do it after PR3 is merged so the test exists.
- Phase 4 after the modules exist.
- Phase 5 last.
- `specs/005-decision-report` waits until this milestone is merged and its pytest output and a sample report can be quoted.

## Implementation Strategy

1. Failing grader tests, then graders.
2. Failing suite test, then hand-written fixtures (no model).
3. Failing report tests, then the command.
4. Failing query tests, then the read-only script. CI keeps using the fake.
5. Full pytest. Stop. Do not upload fixtures to LangSmith and do not call Anthropic. Do not print `LANGSMITH_API_KEY`.

## Notes

- Do not put real API keys or trace URLs that embed secrets in fixtures.
- Do not change `PRICES` or the allowlist to make a "model change".
- Fixture summaries must be short and must not include copied copyrighted articles. A sentence that cites the fixture URL and repeats `must_mention` is enough.
