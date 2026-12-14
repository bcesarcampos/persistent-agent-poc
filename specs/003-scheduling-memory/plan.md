# Implementation Plan: Scheduling, file memory, and resume tests

**Branch**: `003-scheduling-memory` | **Date**: 2026-12-14 | **Spec**: [spec.md](spec.md)

**Input**: Feature specification from `specs/003-scheduling-memory/spec.md`

## Summary

Add a single-tick entry point on the existing CLI. Before any model call, hash the feed texts already returned by `fetch_feed`. If the hashes match the last snapshot, record a reuse and return the previous summary path. Otherwise call `run_thread`, which already applies the cost guard. Persist cross-thread memory as JSON under `data/memory/`. Extend resume tests to five interruption points against the existing SQLite checkpointer and the ledger `calls` table.

No new third-party dependency. No GitHub Actions changes. No live network in tests.

## Technical Context

**Language/Version**: Python 3.11+ (same as `pyproject.toml`)

**Primary Dependencies**: the PR2 set already on main (`deepagents`, `langgraph`, `langgraph-checkpoint-sqlite`, `langchain`, `langchain-anthropic`, `langsmith`). Do not add a package.

**Storage**: existing `data/cost_ledger.sqlite` plus a new `schedule_triggers` table; new `data/memory/reported.json`; existing `data/checkpoints.sqlite` and `data/runs/`

**Testing**: pytest with `tests/fakes.py` (`ScriptedChatModel`) and the feed `opener` argument. `LANGSMITH_TRACING` stays unset.

**Target Platform**: local CLI, invocable by the machine's cron. Not GitHub Actions.

**Project Type**: single package CLI

**Performance Goals**: a reuse tick does zero model calls. The hash is SHA-256 of a body already capped at 12,000 characters.

**Constraints**: constitution in `.specify/memory/constitution.md`. Guard on every model call. Haiku 5.5 only. Ceiling US$50. Tests never open a socket. `data/` stays gitignored.

**Scale/Scope**: one user, one schedule id `research-watcher`, the two feeds in `PUBLIC_FEEDS`

## Constitution Check

*GATE: must pass before implementation. Re-check when the implementation PR opens.*

- Read-only: the tick uses `fetch_feed` (GET, no redirects). Memory is written by harness code to `data/`, not by a model tool. No new external client.
- Secrets: no new environment variables for keys. A schedule argument is not a secret.
- Offline tests: opener and scripted model only. The 10-trigger test and the 5 resume tests must not import `ChatAnthropic`.
- Guard: the reuse branch returns before `build_agent`. The paid branch calls `run_thread`, which already checks the guard. Do not call `ChatAnthropic` from the new module.
- Haiku-only: no new model id. The scripted model in tests is not an allowlist change.
- Delivery: this is implementation PR3 only, after this spec PR merges. Owner merges. CI workflow files are untouched, so no scheduled workflow is added.
- Cadence (FR-011): once a day at 08:00 America/Sao_Paulo (BRT), cron `0 8 * * *` with `CRON_TZ=America/Sao_Paulo`. The CLI runs one tick; it does not sleep until 08:00.
- Already reported (FR-012): omit the source from the new summary. Do not add a "previously reported" marker. Keep the URL in file memory.
- Failed fetch (FR-013): skip the model, log the failure, leave the snapshot unchanged, retry on the next scheduled run. Do not treat the failure as a change and do not record a reuse.

## Project Structure

### Documentation (this feature)

```text
specs/003-scheduling-memory/
├── spec.md
├── plan.md
└── tasks.md
```

The data model is in this plan. A separate `research.md` is not required: the design uses the modules already on main.

### Source Code (repository root)

```text
src/poc_agent/schedule.py    # tick, hash, snapshot compare (new)
src/poc_agent/memory.py      # read/write data/memory/reported.json (new)
src/poc_agent/ledger.py      # add schedule_triggers; keep calls as they are
src/poc_agent/cli.py         # add `schedule` subcommand
src/poc_agent/agent.py       # call memory write after a paid run_thread; no tool changes
tests/test_schedule.py       # reuse rate, hash, no model on reuse (new)
tests/test_memory.py         # cross-thread memory (new)
tests/test_resume.py         # 5 interruption points (new)
```

`tests/test_checkpoint.py` stays as the PR2 regression. `tests/test_resume.py` is the 5/5 evidence.

**Structure Decision**: New modules next to the existing package. The CLI remains `poc-agent`. Cron runs `poc-agent schedule --once`. Tests call `schedule.tick` directly so they do not sleep.

## Design

### Change detection

1. For each id in `PUBLIC_FEEDS`, call `fetch_feed(feed_id, opener=opener)`.
2. If any `fetch_feed` raises or returns the tool error string (`Error: ...`), stop before hashing that failure as content and before the model. Append a local failure line under `data/schedule.log` (gitignored with `data/`) naming the feed id and the error text, not a secret. Record the trigger with `reused=0`, `paid=0`, and `detail` set to the same failure. Do not update the stored snapshot. The next `schedule --once` retries the fetch. This tick is not a content change and is not a reuse. The 90% fixture uses successful identical bodies, so this branch is not what produces the 90% number.
3. When every feed loaded, digest `hashlib.sha256(text.encode("utf-8")).hexdigest()` for each returned string.
4. Load the last snapshot for `research-watcher` from `schedule_triggers` (the latest row that stored a hash map and a summary path).
5. If a snapshot exists and every feed id matches, set `reused=1`, do not import or call the model, return the previous `output_path`.
6. Otherwise call `run_thread` with the existing settings, thread id, and opener. Then write memory and a trigger row with `reused=0` and `paid=1`.

### Ledger table

Add to the existing ledger database, created with `CREATE TABLE IF NOT EXISTS` beside the current tables:

`schedule_triggers (id, created_at, schedule_id, thread_id, content_hash, reused, paid, output_path, detail)`

`content_hash` is the SHA-256 of the canonical JSON object `{feed_id: digest}` with sorted keys. Per-feed digests are also stored in `detail` as JSON so a mismatch can be explained. Amounts are not invented: a reuse row has no companion `calls` row.

### File memory

`data/memory/reported.json` is a JSON list of objects:

- `thread_id`
- `created_at` (UTC ISO-8601)
- `feeds`: `{feed_id: sha256}`
- `source_urls`: list of URLs taken from `source_url:` lines in tool output (the feed URL the tool already prefixes)
- `summary`: the answer string
- `output_path`

The harness appends one object after a paid run. A later paid run tells the model, in a local note, to omit every stored `source_url` from the new summary and not to label those URLs as previously reported. After the model returns, the harness deletes those URLs from the summary text it writes, so a scripted answer that repeats an old URL still produces a report that omits it. The memory file keeps the URL. The note is local string assembly. It is not a new tool.

### Resume points

Use the existing `open_checkpointer` and `build_agent(..., interrupt_on=...)`. Point 1 is the PR2 interrupt on `read_public_feed` before any GET. Points 2–4 use LangGraph's interrupt before or after the model and tools nodes already present on the compiled graph (discover the node names from `agent.get_graph()` in the test; do not hard-code a node name that is not on the graph). Point 5 resumes point 1, interrupts again after one new model call, then resumes to the final scripted summary.

The scripted model returns a fixed sequence: tool call `arxiv`, tool call `hackernews`, then a final answer that cites both `source_url` values. The fake opener returns distinct bytes per feed id and records every GET.

Ledger check for each case: copy `calls` rows (cost string, token counts, invocation id) at the interruption; after resume, those rows are still present once each; new rows exist only for model calls the script had not yet returned.

### CLI

`poc-agent schedule --once --thread <id>` runs one tick. Optional `--job` matches `run`. Do not start a loop. `schedule.py` defines `SCHEDULE_TZ = "America/Sao_Paulo"` and `SCHEDULE_CRON = "0 8 * * *"`. The owner's crontab is `CRON_TZ=America/Sao_Paulo` and `0 8 * * *` invoking that `--once` command. Tests assert the two constants. They do not wait until 08:00.

### CI

Do not edit `.github/workflows/ci.yml`. If someone later proposes a scheduled workflow, that change needs the owner's approval and secrets the owner adds. It is not part of this implementation.

## Complexity Tracking

File memory instead of a LangGraph store: the README already says file memory under `data/`, and a store would be a new subsystem the constitution's single-package POC does not need. The checkpoint remains SQLite.

Skipping the model when a fetch fails is the owner's rule: log it, keep the old snapshot, and retry the next day at 08:00 America/Sao_Paulo. The 90% test does not use this branch.

## Constitution check after design

The paid path is `run_thread`. The reuse path and the failed-fetch path have no model call. Already-reported URLs are omitted from the new summary and stay in local memory. The daily run is local cron, not a GitHub Actions schedule. Tests use fakes. No workflow file changes. No secret names added. Haiku allowlist untouched. Gate passes.
