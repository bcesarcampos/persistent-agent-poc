# Feature Specification: Agent, checkpointer, tracing, and cost guard

**Feature Branch**: `002-agent-core`

**Created**: 2026-12-14

**Status**: Implemented (as-built retro-spec)

**Input**: PR2, merged as pull request #4 at `3d241ed`. Minimal read-only research watcher, SQLite checkpointer, LangSmith tracing, and the cost guard.

## Dependencies

Depends on `specs/001-scaffold` (package, CI, gitignore, `.env.example`). `specs/003-scheduling-memory` depends on this spec.

## User Scenarios & Testing *(mandatory)*

### User Story 1 - One read-only research turn (Priority: P1)

The owner runs `poc-agent run --thread <id>` with the default job (summarize recent news on persistent AI agents, with sources). The model may call `read_public_feed` for `arxiv` or `hackernews` only. The summary is written under `data/runs/<thread-id>/`.

**Why this priority**: This is the POC's only agent behavior on main today.

**Independent Test**: `tests/test_tools.py` and `tests/test_cli.py` use a fake opener and a scripted model. They assert GET-only, unknown ids do not fetch, and redirects are refused.

**Acceptance Scenarios**:

1. **Given** a scripted model and a fake opener, **When** `run_thread` finishes, **Then** a markdown summary is written and the process exits 0.
2. **Given** a feed id outside `PUBLIC_FEEDS`, **When** the tool runs, **Then** it returns an error and does not call the opener.
3. **Given** the compiled agent, **When** tests inspect offered tools, **Then** the only offered tool is `read_public_feed`.

### User Story 2 - The same thread resumes from SQLite (Priority: P1)

A later `poc-agent run --thread <id>` continues that checkpoint instead of starting blank. One forced interruption before `read_public_feed` resumes without replaying the model call that already completed.

**Why this priority**: Checkpoint and resume are the pattern PR3's 5/5 suite extends. PR2 proved one interruption.

**Independent Test**: `tests/test_checkpoint.py` interrupts on `read_public_feed`, then resumes with `Command`. The first scripted model is not called again. The ledger gains one row per completed model call (two after resume: the pre-interrupt call and the post-resume call).

**Acceptance Scenarios**:

1. **Given** an interrupt before the feed GET, **When** the thread resumes, **Then** the GET happens once and the first model object is not invoked again.

### User Story 3 - Spend cannot reach the ceiling (Priority: P1)

Every model call goes through the cost guard. The ceiling is US$50 and cannot be set higher. The stop line is 90% and cannot be set higher. The warn line is 75%. The ledger is the source of truth. `poc-agent cost` prints spend and does not call a model. `poc-agent smoke` is one short live call through the same guard; tests never make that live call.

**Why this priority**: The constitution makes the guard mandatory.

**Independent Test**: `tests/test_guard.py`, `tests/test_pricing.py`, `tests/test_config.py`, and `tests/test_cli.py` with a fake model.

**Acceptance Scenarios**:

1. **Given** spend at the stop line, **When** a model call is attempted, **Then** the guard raises, no model call is made, an alert file is written, and the CLI exits 2.
2. **Given** a model id other than `claude-haiku-5-5` (or a dated snapshot of it), **When** a run starts, **Then** it is refused.
3. **Given** no usage metadata, **When** the call is recorded, **Then** the ledger stores the worst-case estimate, not zero.

### User Story 4 - Tracing is opt-in and does not move the guard (Priority: P2)

When `LANGSMITH_TRACING=true`, each priced call adds `poc_cost_usd` on the run and the trace root. After the invocation the ledger compares its total with LangSmith. Tracing off does not construct a client. Status is `attached`, `reconciled`, `mismatch`, `pending`, `unavailable`, or `tracing_off`. A remote total of 0 or empty while the local cost is above 0 is `pending` after a short wait. `mismatch` is a non-zero remote total that differs by more than 0.000001 USD.

**Why this priority**: Traces are how the owner can compare the ledger later. They are not the guard.

**Independent Test**: `tests/test_tracing.py` uses fake run trees. No LangSmith network.

**Acceptance Scenarios**:

1. **Given** tracing is off, **When** a call is priced, **Then** no client is created and reconciliation status is `tracing_off`.

### Edge Cases

- Missing `ANTHROPIC_API_KEY` on a live run exits 1, after the ceiling check, so an over-budget run still alerts.
- An unsafe thread id (path characters) is rejected.
- A request whose character count exceeds `POC_MAX_INPUT_TOKENS` is refused before the call.
- Haiku payloads do not include `temperature`, `top_p`, or `top_k`.

## Requirements *(mandatory)*

### Functional Requirements

- **FR-001**: The agent is a Deep Agent (`deepagents==0.7.49`) with `langgraph-checkpoint-sqlite` keyed by `thread_id`.
- **FR-002**: The only offered tool is `read_public_feed` for the two configured https feeds. GET only. Redirects refused. Response body capped.
- **FR-003**: The cost guard runs before every model call and records every call in `data/cost_ledger.sqlite`.
- **FR-004**: Ceiling US$50, stop at 90%, warn at 75%, per-run cap default US$2. Values above the hard limits are configuration errors.
- **FR-005**: Allowlist is `claude-haiku-5-5` only, plus a dated snapshot of that id.
- **FR-006**: Tracing follows `LANGSMITH_TRACING` and never replaces the ledger.
- **FR-007**: Tests use fakes only. Pytest is started with `-p no:langsmith_plugin`.

### Key Entities

- **Settings**: environment only; see `.env.example`.
- **Ledger call**: thread, invocation, model, token counts, decimal USD string, estimated flag, optional LangSmith run id.
- **Checkpoint**: SQLite `checkpoints.sqlite` under `POC_DATA_DIR`.
- **Run summary**: `data/runs/<thread-id>/<utc-stamp>.md`.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: One scripted interruption resumes without replaying the completed model call (`tests/test_checkpoint.py`). The 5/5 suite is `specs/003-scheduling-memory`, not this milestone.
- **SC-002**: Guard tests show a stop before the model is called when spend is at the stop line.
- **SC-003**: `uv run pytest` passes with no API keys and no network.

## Out of Scope

- A scheduler, reuse of an unchanged result, and file memory across threads (`specs/003-scheduling-memory`).
- Five interruption points (PR2 has one).
- Offline evals, a LangSmith dataset, and the expanded cost report (`specs/004-evals-cost-report`).
- The filled decision report (`specs/005-decision-report`).
- Any live call from CI.

## Assumptions

- As-built from `main` at `3d241ed`. Prices in `src/poc_agent/pricing.py` are the table copied on 2026-12-14. This retro-spec does not restate every rate.
