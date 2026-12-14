# Persistent research-watcher POC

Read-only proof of concept for a persistent research-watcher agent, built with the LangChain Deep Agents SDK and LangGraph, a SQLite checkpointer, and LangSmith traces, using the Anthropic API directly.

The point of this repository is to evaluate persistent-agent patterns: checkpoint and resume, scheduled runs that reuse prior results, file memory, evals, and cost. Those patterns may later inform the owner's separate cto-os system. This repository must never touch cto-os.

PR1 is the project scaffold and CI. Agent logic arrives in PR2. Nothing here calls a model.

## Approved window

December 17–30, 2026.

| Milestone | Dates | Deliverable |
| --- | --- | --- |
| PR1 | Dec 17 | Project scaffold and CI |
| PR2 | Dec 18–22 | Minimal agent, SQLite checkpointer, LangSmith traces, and cost guard |
| PR3 | Dec 23–27 | Recurring schedule, file memory, and resume tests |
| PR4 | Dec 28–29 | LangSmith dataset (15–30 cases), offline evals, and cost report |
| PR5 | Dec 30 | `docs/decision-report.md` |

## Success criteria

- Resume works in 5/5 forced interruptions without redoing paid steps.
- A scheduled run uses the previous result in at least 90% of test triggers.
- No eval regression across 2 prompt or model changes.
- Total spend stays under US$50. The cost guard, planned for PR2, tracks spend via LangSmith. A budget check stops runs and alerts before the ceiling.
- Zero writes to any external system. The agent is read-only.
- A final evidence report records the outcome (`docs/decision-report.md`, PR5).

## Scope

In scope:

- One user.
- A read-only research watcher.
- Local checkpointing (SQLite), file memory under `data/`, scheduled runs, and offline evals in this repository.

Out of scope:

- Writes to Notion, calendars, finance systems, cto-os, or any other external system.
- Any change to the owner's separate cto-os system.
- More than one user.
- New channels.

## Layout

```text
src/poc_agent/          package (no agent logic until PR2)
instructions.md         agent instructions (placeholder until PR2)
skills/                 agent skills (empty)
evals/                  LangSmith dataset and offline evals (PR4)
scripts/                schedule runner and cost report (later PRs)
docs/decision-report.md evidence report (PR5)
tests/                  local tests; no model or network calls
```

Checkpoint databases (`*.sqlite`, `*.sqlite3`, `*.db`) and their SQLite sidecars (`-wal`, `-shm`, `-journal`) are gitignored, along with `data/`. They stay on the machine that runs the agent.

## Configuration

Copy the variable names from `.env.example` into `.env`. Values for the API keys stay empty in the example file. Never commit `.env`.

| Variable | Role |
| --- | --- |
| `ANTHROPIC_API_KEY` | Anthropic API, used directly by the agent in PR2 |
| `LANGSMITH_API_KEY` | LangSmith traces, dataset, and spend |
| `LANGSMITH_TRACING` | Turn LangSmith tracing on |
| `LANGSMITH_PROJECT` | LangSmith project name |
| `POC_COST_CEILING_USD` | Spend ceiling in US dollars. Default `50` |

CI does not receive these values. Tests and lint do not call Anthropic, LangSmith, or any other network API.

## How to run

Requires Python 3.11 or newer and uv 0.13.15. CI installs that uv release and checks its SHA-256 checksum.

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install uv==0.13.15
uv sync --frozen
cp .env.example .env
uv run ruff check .
uv run pytest
```

`uv sync` installs the pinned dependencies from `uv.lock`, including the dev tools (pytest and ruff). The project build uses `hatchling==1.33.0`. `.env` is only needed once the agent exists (PR2). The scaffold tests pass without it.
