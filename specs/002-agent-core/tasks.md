# Tasks: Agent, checkpointer, tracing, and cost guard

**Input**: As-built tasks for PR2. Merged in pull request #4 at `3d241ed`. Do not redo them.

**Prerequisites**: `specs/001-scaffold` merged

**Tests**: shipped; they use fakes and do not call the network

## Phase 1: Configuration and prices

- [x] T001 Add `Settings` in `src/poc_agent/config.py` (ceiling max 50, stop ratio max 0.90, warn below stop)
- [x] T002 Add the price table and Haiku-only allowlist in `src/poc_agent/pricing.py`
- [x] T003 Extend `.env.example` with the PR2 variable names and non-secret defaults

## Phase 2: Ledger, guard, feeds

- [x] T004 [US3] Add `Ledger` in `src/poc_agent/ledger.py` (calls, alerts, reconciliations, decimal totals)
- [x] T005 [US3] Add `CostGuard` in `src/poc_agent/guard.py` (worst case, warn, stop, per-run cap, alert files)
- [x] T006 [US1] Add `fetch_feed` / `read_public_feed` in `src/poc_agent/feeds.py` (GET, no redirects, id allowlist)

## Phase 3: Agent and CLI

- [x] T007 [US1] Add `build_agent` and `run_thread` in `src/poc_agent/agent.py` with `SqliteSaver` and `CostGuardMiddleware`
- [x] T008 [US1] Hide mutating tools and disable summarization middleware
- [x] T009 [US1] Add `poc-agent run`, `cost`, and `smoke` in `src/poc_agent/cli.py`
- [x] T010 [US4] Add LangSmith attach and reconcile in `src/poc_agent/tracing.py`
- [x] T011 Replace the instructions placeholder in `instructions.md` with the read-only research prompt

## Phase 4: Tests (shipped with the implementation)

- [x] T012 [US1] Feed tests in `tests/test_tools.py`
- [x] T013 [US2] One interruption resume test in `tests/test_checkpoint.py`
- [x] T014 [US3] Guard, pricing, config, sampling, and CLI tests
- [x] T015 [US4] Tracing tests in `tests/test_tracing.py` with no live client

## Dependencies & Execution Order

Completed after `specs/001-scaffold`. `specs/003-scheduling-memory` is the next implementation milestone and must use this package as it exists, including the ledger and the guard.
