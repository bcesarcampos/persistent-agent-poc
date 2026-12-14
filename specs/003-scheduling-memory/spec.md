# Feature Specification: Scheduling, file memory, and resume tests

**Feature Branch**: `003-scheduling-memory`

**Created**: 2026-12-14

**Status**: Draft

**Input**: PR3 from the POC plan (23–27 December 2026). A local scheduler or cron-style entry point that reuses the previous result when nothing changed, file memory of what was already reported, and 5/5 resume tests. All tests stay offline.

## Dependencies

Depends on `specs/002-agent-core` (agent, SQLite checkpointer, ledger, cost guard, feed GET). That spec depends on `specs/001-scaffold`.

`specs/004-evals-cost-report` depends on this spec. It needs the reuse records and the resume evidence this milestone stores. Do not start 004's implementation until this milestone is merged.

## User Scenarios & Testing *(mandatory)*

### User Story 1 - A scheduled tick reuses the previous result when the feeds are unchanged (Priority: P1)

The owner runs one cron-style tick of the research watcher, once a day at 08:00 America/Sao_Paulo (BRT). The tick fetches the configured feeds, hashes them, and, when every hash matches the last tick, returns the previous summary and does not call the model. When any hash differs, or there is no previous result, the tick runs the existing agent through the cost guard and stores the new hashes and summary. A feed that fails to load is not a change: the tick skips the model, logs the failure, and leaves the stored snapshot for the next day's run.

**Why this priority**: The README success criterion is that a scheduled run uses the previous result in at least 90% of test triggers. Reuse is also what keeps the US$50 ceiling intact.

**Independent Test**: A pytest calls the tick function 10 times with a fake opener that returns the same bytes every time. The first tick may call the scripted model. The next 9 must not. That is 9/10 triggers reused (90%). A second scenario changes one feed's bytes once and asserts exactly one new model invocation, then unchanged ticks reuse again.

**Acceptance Scenarios**:

1. **Given** no stored snapshot, **When** the first tick runs, **Then** the scripted model is called, a summary exists, and the feed hashes are stored.
2. **Given** a stored snapshot and identical feed bytes, **When** another tick runs, **Then** the command reports the previous summary, the model is not called, and the ledger's `calls` row count does not increase.
3. **Given** 1 paid tick and 9 later ticks with identical bytes, **When** the suite finishes, **Then** at least 9 of the 10 triggers reused the previous result.
4. **Given** identical bytes except one feed's body changes, **When** the next tick runs, **Then** the model is called once for that tick and the stored hashes update.
5. **Given** a tick that will reuse, **When** it runs, **Then** hashing finishes before any model object is constructed.
6. **Given** the schedule constants, **When** a test reads them, **Then** the timezone is `America/Sao_Paulo` and the cron expression is `0 8 * * *` (once a day at 08:00 BRT). The test does not wait for that clock time.
7. **Given** one configured feed fails to load, **When** the tick runs, **Then** the model is not called, the failure is logged locally, the previous snapshot is unchanged, and the trigger is not recorded as a reuse. The next tick may fetch again.

### User Story 2 - Change detection is a cheap hash before any model call (Priority: P1)

"Nothing changed" means the SHA-256 of each configured feed's fetched text equals the hash stored for that feed on the last tick of this schedule. The hash covers the exact string `fetch_feed` returns (the `source_url` line plus the truncated body). The model is not asked whether anything changed.

**Why this priority**: A model call used to decide "nothing changed" would defeat the cost criterion.

**Independent Test**: The fake opener records calls. On a reuse tick the opener may be called (the GET is the cheap check) and the scripted model must record zero new calls. The test asserts the hash function is the one specified below and that it does not import a model client.

**Acceptance Scenarios**:

1. **Given** two bodies that differ by one byte, **When** they are hashed, **Then** the digests differ and the tick is not a reuse.
2. **Given** the same body, **When** it is hashed twice, **Then** the digest is the same SHA-256 hex digest.
3. **Given** a reuse tick, **When** it completes, **Then** `ScriptedChatModel` was not invoked and `CostGuard.check_before_model_call` was not required for a call that did not happen.

### User Story 3 - File memory of what was already reported, across threads (Priority: P2)

After a paid tick, the harness writes a local memory of what was reported: feed id, content hash, `source_url` values present in the tool output, the summary text, the thread id, and the time. A later tick on a different `thread_id` can read that memory. The model still has no write tool. The harness writes the file under `data/` after the run.

**Why this priority**: The README lists file memory under `data/` as an in-scope pattern. Checkpoint state is per thread; this memory is the cross-thread record.

**Independent Test**: Run a paid tick on thread `alpha` with the fake opener. Run another paid tick on thread `beta` whose feed bytes differ (so it must not reuse) and whose scripted answer repeats `alpha`'s source URL. The written summary for `beta` does not contain that URL and does not label it as previously reported. Memory on disk still contains it. No network.

**Acceptance Scenarios**:

1. **Given** a completed paid tick, **When** the process exits, **Then** `data/memory/reported.json` (under `POC_DATA_DIR`) contains that tick's source URLs, hashes, and summary.
2. **Given** memory from thread `alpha`, **When** thread `beta` writes a new summary, **Then** every source URL already stored is omitted from that summary. The summary does not add a "previously reported" line for those URLs.
3. **Given** the compiled agent, **When** tools are listed, **Then** the model still is not offered a write, edit, delete, or shell tool.

### User Story 4 - Five forced interruptions resume without repeating paid steps (Priority: P1)

Five scripted runs each stop at a different point. Resuming each one does not repeat a model call that the ledger already recorded for a completed step. The check is the ledger, not a log line.

**Why this priority**: The README criterion is 5/5. PR2 covers one interruption (before the first feed tool runs). This story adds the other points and makes the ledger the proof.

**Independent Test**: `tests/test_resume.py` runs five cases with `ScriptedChatModel`, the fake opener, and the existing SQLite checkpointer. After each resume, the number of `calls` rows equals the number of model invocations that had not already completed, and the pre-interruption rows are unchanged (same model, same token counts, same cost strings).

The five points:

1. After the model requests the first feed and before that GET runs.
2. After the first feed result is in the checkpoint and before the next model call.
3. After the model requests the second feed and before that GET runs.
4. After both feed results are in the checkpoint and before the summary model call.
5. On the same thread, a second interruption after resume has completed exactly one additional model call, then a further resume to the summary.

**Acceptance Scenarios**:

1. **Given** each of the five points, **When** the run is forced to stop and then resumed, **Then** model calls that already have ledger rows are not executed again.
2. **Given** all five cases, **When** the file finishes, **Then** 5 of 5 have resumed without a repeated paid step.
3. **Given** a resume that still needs a new model call, **When** that call happens, **Then** it goes through the cost guard and appends one new ledger row.

### Edge Cases

- The first tick has nothing to reuse. It is allowed to call the model. It counts as a trigger that did not reuse.
- A reuse tick still performs the feed GETs (or the fake opener). Those GETs are not model spend.
- Reuse must not write a new positive-cost `calls` row.
- Thread ids still use `validate_thread_id`.
- An over-budget paid tick still stops with exit code 2 and does not call the model. A reuse tick does not consult the model even if spend is under the ceiling.
- Tests never use the real arXiv or Hacker News hosts. They pass the existing `opener` injection.
- No GitHub Actions workflow is added to fire this tick. The daily 08:00 America/Sao_Paulo run is a local crontab, not CI.
- A failed feed load does not count toward the 90% reuse numerator. It is also not a paid change.

## Requirements *(mandatory)*

### Functional Requirements

- **FR-001**: A cron-style entry point runs exactly one tick per invocation. Tests call that same function. A long-running daemon is not required.
- **FR-002**: The tick hashes every configured feed with SHA-256 (hex, UTF-8 of the `fetch_feed` return string) before it constructs a model or calls the agent.
- **FR-003**: When every feed hash matches the stored snapshot and a previous summary exists, the tick reuses that summary, does not call a model, and records the trigger as reused.
- **FR-004**: When every feed loads and any hash differs, or every feed loads and no snapshot exists, the tick calls the existing `run_thread` path so the cost guard still wraps every model call. A failed load is not a hash mismatch.
- **FR-005**: Each trigger is stored locally (schedule id, time, combined hash, reused flag, summary path). The store is the ledger database under `data/`, in a new table, not a new service.
- **FR-006**: The acceptance fixture is 10 triggers with unchanged bodies after the first. At least 9 of 10 reuse the previous result. Unchanged bodies after a snapshot exists must all reuse (the 90% bar is the fixture; the implementation does not get to skip reuse on an unchanged feed).
- **FR-007**: File memory of reported items is written by the harness under `data/memory/` and is readable on a later thread. The model is not given a file-write tool.
- **FR-008**: Five forced interruptions at the points listed in User Story 4 resume without repeating a paid step. The ledger's `calls` rows are the verification.
- **FR-009**: Tests stay offline: fake opener, scripted model, no sockets.
- **FR-010**: This milestone must not add a GitHub Actions schedule. A CI schedule that spends money is out of scope until the owner approves it and the owner adds any secrets. This spec does not approve that, and CI must not gain secrets.
- **FR-011**: The schedule is once a day at 08:00 America/Sao_Paulo (BRT). The cron expression is `0 8 * * *` with timezone `America/Sao_Paulo`. The process entry point remains one tick (`poc-agent schedule --once`). Cron holds the clock. Tests assert the timezone and expression and do not sleep until 08:00.
- **FR-012**: A source the agent already reported is left out of the new report. It is omitted, not marked as previously reported. Memory still stores the source URL so a later tick can omit it.
- **FR-013**: If a feed fails to load during change detection, the tick skips the model call, logs the failure locally, does not treat the failure as a change, and does not replace the stored snapshot. The next scheduled run retries the fetch.

### Key Entities

- **Schedule tick**: one invocation of the cron-style entry point. There is one schedule, `research-watcher`, and one user.
- **Feed snapshot**: map of feed id to SHA-256 hex for the last tick that stored a summary.
- **Trigger record**: whether that tick reused, the hash, and the summary path. This is what the 90% metric counts.
- **Reported memory**: cross-thread file under `data/memory/` with source URLs, hashes, summary text, and thread id.
- **Resume case**: one of the five interruption points, checked against ledger `calls` rows.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: In the 10-trigger unchanged-feed test, at least 90% of triggers reuse the previous result (9 of 10), and none of those 9 call the model.
- **SC-002**: A one-byte feed change causes a new paid tick, and the following unchanged tick reuses again.
- **SC-003**: 5 of 5 interruption cases resume with no repeated paid ledger rows.
- **SC-004**: `uv run pytest` still passes with no API keys and no network.

## Out of Scope

- Offline eval fixtures, graders, and the expanded cost report (`specs/004-evals-cost-report`).
- Filling `docs/decision-report.md` (`specs/005-decision-report`).
- A GitHub Actions cron, workflow_dispatch paid run, or any CI job that calls Anthropic or LangSmith.
- Live model calls inside tests.
- Writes to Notion, calendars, finance systems, cto-os, or any other external system.
- New channels, more than one user, or more feeds.
- Changing the model allowlist, the US$50 ceiling, or the 90% stop line.
- A hosted scheduler, a queue, or a web service.
- LangGraph's store as a new dependency. Memory is a file under `data/` because the README already places file memory there. The plan records that choice.

## Assumptions

- One schedule id is enough for one user and one watcher.
- "At least 90% of test triggers" is measured on the 10-trigger fixture in FR-006. The production clock is the daily 08:00 America/Sao_Paulo cron in FR-011.
- The existing per-thread checkpoint remains the resume mechanism. File memory does not replace it.
- Reuse returns the previous summary path. It does not invent a new answer.
