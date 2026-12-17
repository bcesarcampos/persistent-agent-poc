# Persistent research-watcher POC Constitution

This constitution records the rules already in force for `bcesarcampos/persistent-agent-poc`. Later specs, plans, and implementation pull requests must follow it. It does not add a new product scope.

The approved window is 17–30 December 2026. The repository evaluates persistent-agent patterns for the owner's information. It must never touch the owner's other systems.

## Core Principles

### I. Read-only agent

The agent is read-only. It does not write to Notion, calendars, finance systems, the owner's other systems, or any other external system. The only tool the model is offered is `read_public_feed`, which HTTP GETs a fixed list of public feeds. The model cannot pass a URL, a host, or an HTTP method. Redirects are refused. Deep Agents write, edit, delete, and shell tools are not registered, and the general-purpose subagent stays disabled.

Local files under `data/` (checkpoints, the cost ledger, alerts, run summaries, and later file memory) are agent state on the machine that runs the POC. They are not external writes. `data/` and SQLite databases stay gitignored.

Opt-in LangSmith tracing is telemetry. It is on only when `LANGSMITH_TRACING=true`. It is not an agent tool and it is not permission to upload datasets, post to other APIs, or schedule paid runs.

### II. No secrets in the repository

Secrets never enter git. `.env.example` lists variable names and non-secret defaults only. API key values stay empty there. `.env` is gitignored. CI does not receive `ANTHROPIC_API_KEY`, `LANGSMITH_API_KEY`, or any other secret. Tests and lint do not need those values. Gitleaks scans full git history in CI.

### III. Offline tests

Tests never call a network and never call a real model. Feed HTTP is replaced by a fake opener. The model is a scripted fake. LangSmith clients are not constructed when tracing is off. A test that needs a socket, a live API, or a credential is a failed test, not a skipped live test.

### IV. Cost ceiling and mandatory guard

The spend ceiling is US$50 (`POC_COST_CEILING_USD`). It cannot be configured above 50. The cost guard is mandatory for every model call, including the research agent, `poc-agent smoke`, and any later live eval the owner approves.

Before each call the guard prices a worst case and stops the run at or above 90% of the ceiling (`POC_COST_STOP_RATIO`, which cannot be set above 0.90), or when the worst case would reach that line. At or above 75% it warns and may continue only if the worst case stays under the stop line. A per-run cap (`POC_RUN_COST_CAP_USD`, default US$2) uses the same check for the current invocation. After a call is recorded, spend at or over the stop line aborts the run. Missing usage is billed as the worst case, not as zero.

The local ledger (`data/cost_ledger.sqlite`) is the source of truth for the guard. Spend is token usage times the pinned price table in `src/poc_agent/pricing.py`. An unknown model fails closed. Alerts go to stderr and `data/alerts/`.

A path that reuses a previous result must not call the model. Any path that does call the model must go through the guard. Summarization middleware stays disabled so a hidden model call cannot skip the guard.

### V. Haiku 5.5 only

The only model this POC calls is `claude-haiku-5-5`. A dated snapshot of that id (`claude-haiku-5-5-YYYYMMDD`) is the same model. Other ids in the price table (`claude-sonnet-5-5`, `claude-opus-5-5`, `claude-fable-5-2`) stay documented and are refused until the owner approves an allowlist change in a pull request. Sampling parameters are not sent.

## Success criteria

These are the README criteria. A later milestone does not replace them.

- Resume works in 5/5 forced interruptions without redoing paid steps.
- A scheduled run uses the previous result in at least 90% of test triggers.
- No eval regression across 2 prompt or model changes.
- Total spend stays under US$50. The guard stops runs before 90% of the ceiling.
- Zero writes to any external system. The agent is read-only.
- A final evidence report records the outcome in `docs/decision-report.md`.

## Delivery

### One implementation pull request per milestone

| Milestone | Spec | Implementation deliverable |
| --- | --- | --- |
| PR1 | `specs/001-scaffold` | Scaffold and CI (merged) |
| PR2 | `specs/002-agent-core` | Agent, SQLite checkpointer, LangSmith tracing, cost guard (merged) |
| PR3 | `specs/003-scheduling-memory` | Schedule, file memory, resume tests |
| PR4 | `specs/004-evals-cost-report` | Offline evals and cost report |
| PR5 | `specs/005-decision-report` | `docs/decision-report.md` on 30 December 2026 |

Implementation work is one pull request per milestone, in that order. `004` depends on `003`. `005` depends on `004` and `003`. Specs for every milestone may land together in a single spec-only pull request that contains no implementation code. That spec-only pull request is not one of the implementation milestones.

The owner merges. Agents open pull requests and do not merge them. Nobody pushes to `main` except through the owner's merge. No force-push. No GitHub settings changes. CI (`ruff`, `pytest`, `gitleaks`) must stay green. CI must not gain a schedule that spends money. A schedule in GitHub Actions needs the owner's approval and secrets the owner adds; this constitution does not approve that.

### Scope that does not grow

In scope: one user, this read-only research watcher, local checkpointing, file memory under `data/`, local scheduled runs, and offline evals in this repository.

Out of scope: writes to external systems, any change to the owner's other systems, more than one user, and new channels.

## Governance

This constitution overrides a spec or plan that conflicts with it. An amendment is a pull request the owner merges. Specs mark a genuine open question as `[NEEDS CLARIFICATION]` instead of inventing a rule.

`instructions.md` is the agent system prompt. It restates the read-only rule for the model. It does not override this constitution.

**Version**: 1.0.0 | **Ratified**: 2026-12-14 | **Last Amended**: 2026-12-14
