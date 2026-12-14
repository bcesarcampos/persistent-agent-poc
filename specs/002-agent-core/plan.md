# Implementation Plan: Agent, checkpointer, tracing, and cost guard

**Branch**: `002-agent-core` | **Date**: 2026-12-14 | **Spec**: [spec.md](spec.md)

**Input**: As-built retro-plan for PR2 at `3d241ed`. Already merged. Do not re-implement.

## Summary

PR2 added a read-only Deep Agent, a SQLite checkpointer, a local cost ledger and guard, and optional LangSmith cost reconciliation. Tests inject `ScriptedChatModel` and a fake feed opener.

## Technical Context

**Language/Version**: Python 3.11+

**Primary Dependencies**: `deepagents==0.7.49`, `langgraph==1.3.3`, `langgraph-checkpoint-sqlite==3.2.0`, `langchain==1.6.0`, `langchain-anthropic==1.9.1`, `langsmith==0.16.12`

**Storage**: SQLite checkpoint and `data/cost_ledger.sqlite` (gitignored)

**Testing**: pytest, `tests/fakes.py`, no network

**Target Platform**: local CLI (`poc-agent`)

**Project Type**: single package

**Performance Goals**: not applicable

**Constraints**: Haiku 5.5 only; ceiling US$50; stop at 90%; guard on every model call; `max_retries=0`; `max_tokens=2048`; no sampling parameters; summarization middleware excluded

**Scale/Scope**: one user, two public feeds, one thread id per conversation

## Constitution Check

*GATE: passed on the merged tree.*

- Read-only: filesystem middleware is constructed with `read_file` only, then the harness profile hides it and the mutating tools. Feeds are GET-only.
- Secrets: keys come from the environment. Tests do not set real keys.
- Offline tests: scripted model and fake opener. Tracing tests do not build a client when tracing is off.
- Guard: `CostGuardMiddleware.wrap_model_call` checks before the handler and records after it. `run_thread` also checks before building the live model.
- Haiku-only: `ensure_model_allowed` refuses every other priced id.
- Delivery: one pull request (#4), owner merged.

## Project Structure

### Documentation (this feature)

```text
specs/002-agent-core/
├── spec.md
├── plan.md
└── tasks.md
```

### Source Code (repository root)

```text
src/poc_agent/agent.py      # build_agent, run_thread, smoke_call, checkpointer
src/poc_agent/cli.py        # run, cost, smoke
src/poc_agent/config.py     # Settings, thread id, ceilings
src/poc_agent/feeds.py      # PUBLIC_FEEDS, fetch_feed, read_public_feed
src/poc_agent/guard.py      # CostGuard, alerts, poc-agent cost text
src/poc_agent/ledger.py     # calls, alerts, reconciliations
src/poc_agent/pricing.py    # price table and allowlist
src/poc_agent/tracing.py    # attach cost, reconcile
instructions.md             # system prompt
tests/fakes.py
tests/test_checkpoint.py
tests/test_cli.py
tests/test_config.py
tests/test_guard.py
tests/test_pricing.py
tests/test_sampling.py
tests/test_tools.py
tests/test_tracing.py
```

**Structure Decision**: Keep the single package. The CLI entry is `poc-agent = poc_agent.cli:main`. Later milestones add modules beside these files; they do not replace the guard or the feed allowlist.

## Complexity Tracking

The harness profile plus `tools=["read_file"]` is two layers on purpose: the library requires a read tool to exist, and the profile hides it from the model. Recorded in `agent.py`. No further work in this spec.
