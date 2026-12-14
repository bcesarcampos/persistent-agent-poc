# Tasks: Scheduling, file memory, and resume tests

**Input**: `specs/003-scheduling-memory/spec.md` and `plan.md`

**Prerequisites**: `specs/002-agent-core` is merged on main. Constitution `.specify/memory/constitution.md`.

**Tests**: required. Write each test so it fails before the production change it names. Tests use `tests/fakes.py` and a fake feed opener. No network and no real model.

**Organization**: Test tasks come before the production edit in the same story.

## Phase 1: Ledger trigger rows (blocking)

**Purpose**: The 90% metric and the later cost report need a place to count reuses. No model call in this phase.

- [x] T001 Write a failing test in `tests/test_schedule.py` that opens a `Ledger` and asserts a `schedule_triggers` insert round-trips `reused`, `paid`, `content_hash`, and `output_path`
- [x] T002 Add `schedule_triggers` and `record_trigger` / `list_triggers` to `src/poc_agent/ledger.py` so T001 passes. Do not change the `calls` total query

**Checkpoint**: Existing `tests/test_guard.py` still passes. Trigger rows do not affect `total_usd()`.

## Phase 2: User Story 2 - Hash before any model call (Priority: P1)

**Goal**: SHA-256 of the `fetch_feed` text decides equality. No model import on the hash path.

**Independent Test**: Hash tests pass with the fake opener and never instantiate `ScriptedChatModel`.

- [x] T003 [US2] Write failing tests in `tests/test_schedule.py` for stable SHA-256, one-byte difference, and "hash uses the `fetch_feed` return string"
- [x] T004 [US2] Implement `content_hash` in `src/poc_agent/schedule.py` using `hashlib.sha256` and `fetch_feed`. T003 passes. The module must not import `langchain_anthropic` or `deepagents`

## Phase 3: User Story 1 - Reuse on an unchanged tick (Priority: P1)

**Goal**: 9 of 10 identical triggers reuse. A changed body pays once.

**Independent Test**: `tests/test_schedule.py` counts scripted-model invocations and ledger `calls` rows.

- [x] T005 [P] [US1] Write a failing test: first tick with a scripted model records one paid trigger; nine following ticks with the same opener bytes call the model zero additional times and record `reused=1`
- [x] T006 [P] [US1] Write a failing test: after a snapshot, one changed feed body causes one new model call; the next identical tick reuses
- [x] T007 [P] [US1] Write a failing test: a reuse tick does not increase `Ledger.call_count()`, and the model factory is not called
- [x] T008 [US1] Implement `tick` in `src/poc_agent/schedule.py`: compare hashes, reuse or call `run_thread`, record the trigger. T005–T007 pass
- [x] T009 [US1] Add `poc-agent schedule --once --thread` in `src/poc_agent/cli.py`. A CLI test in `tests/test_schedule.py` asserts exit 0 and `reused=true` on the second invocation with a fake model injected the same way `tests/test_cli.py` injects one
- [x] T010 [US1] Write a failing test, then implement the fetch-failure path: a failed `fetch_feed` records `reused=0` and `paid=0`, does not call the model, writes a local failure log under `data/schedule.log`, leaves the previous snapshot unchanged, and is not a reuse. A later tick with a successful opener may fetch again
- [x] T020 [US1] Set `SCHEDULE_TZ = "America/Sao_Paulo"` and `SCHEDULE_CRON = "0 8 * * *"` in `src/poc_agent/schedule.py`. Test both constants. Document the local crontab (`CRON_TZ=America/Sao_Paulo`, `0 8 * * *`, `poc-agent schedule --once`) in `scripts/README.md`. Do not add a GitHub Actions `schedule:`. Tests do not sleep until 08:00

**Checkpoint**: The 10-trigger test shows a reuse rate of at least 0.90. Unchanged ticks after the first never call the model.

## Phase 4: User Story 3 - File memory across threads (Priority: P2)

**Goal**: Memory stores reported source URLs. A later summary omits them and does not mark them as previously reported. The model gains no write tool.

**Independent Test**: `tests/test_memory.py` with two thread ids and the fake opener.

- [x] T011 [US3] Write a failing test that a paid tick creates `data/memory/reported.json` with `source_urls`, feed hashes, summary, and `thread_id`
- [x] T012 [US3] Write a failing test that a second thread's written summary omits the first thread's source URLs and does not contain "previously reported", while `reported.json` still lists those URLs. Offered tools are still only `read_public_feed`
- [x] T013 [US3] Implement `src/poc_agent/memory.py` and call it from the paid path in `src/poc_agent/agent.py` (after `run_thread` returns, before the process exits). The note tells the model to omit stored URLs. The harness then strips those URLs from the summary it writes and does not insert a previously-reported label
- [x] T014 [US3] Assert the memory path is under `POC_DATA_DIR` and that `data/` remains gitignored (extend `tests/test_memory.py`, do not weaken `tests/test_smoke.py`)

## Phase 5: User Story 4 - Five resume points (Priority: P1)

**Goal**: 5 of 5 interruptions resume without repeating ledger rows for completed model calls.

**Independent Test**: `tests/test_resume.py` is the evidence. `tests/test_checkpoint.py` still passes.

- [x] T015 [US4] Write five failing tests in `tests/test_resume.py`, one per point in spec User Story 4. Each snapshots `calls` rows at the interrupt and asserts they are unchanged after resume, with new rows only for model calls that had not completed
- [x] T016 [US4] Drive the tests through `build_agent`, `open_checkpointer`, `interrupt_on`, and LangGraph resume (`Command`), using node interrupts discovered from the compiled graph. Do not add a production test-hook that calls the model
- [x] T017 [US4] Keep each new model call on resume inside `CostGuardMiddleware` (assert the middleware name the way `tests/test_checkpoint.py` does)

**Checkpoint**: 5 tests pass. The ledger shows no duplicate paid step. No test opens a socket.

## Phase 6: Regression

- [x] T018 Run the full suite (`uv run pytest`) and ruff (`uv run ruff check .`). Fix failures caused by this milestone only
- [x] T019 Confirm `.github/workflows/ci.yml` has no `schedule:` key and was not edited

## Dependencies & Execution Order

### Phase Dependencies

- Phase 1 blocks Phase 3 (reuse rows).
- Phase 2 blocks Phase 3 (hash compare).
- Phase 3 blocks Phase 4 (memory is written on the paid path `tick` calls).
- Phase 5 can start after Phase 1 is not required; it depends only on PR2's checkpointer and ledger. It may proceed in parallel with Phases 2–4, but the implementation PR should land it in this same milestone.
- Phase 6 is last.

### User Story Dependencies

- **US2** before **US1** (reuse compares hashes).
- **US1** before **US3** (memory is written when a tick pays).
- **US4** depends on PR2, not on the scheduler. It is still part of this milestone's acceptance.

### Explicit milestone dependency

`specs/004-evals-cost-report` implementation waits until this milestone is merged. Its cost report reads `schedule_triggers` and the resume tests.

## Implementation Strategy

1. Failing ledger test, then the table.
2. Failing hash tests, then `content_hash`.
3. Failing reuse tests, then `tick` and the CLI.
4. Failing memory tests, then the JSON file.
5. Failing resume tests, then wire them to the existing checkpointer.
6. Full pytest. Do not add a GitHub Actions schedule. The daily 08:00 America/Sao_Paulo cadence is the local crontab in T020.

## Notes

- Do not call `ChatAnthropic` from tests or from the reuse branch.
- Do not raise the ceiling, the stop ratio, or the allowlist.
- Do not write outside `data/` for memory, triggers, or checkpoints.
