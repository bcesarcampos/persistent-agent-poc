# Persistent research-watcher POC

Read-only proof of concept for a persistent research-watcher agent, built with the LangChain Deep Agents SDK and LangGraph, a SQLite checkpointer, and LangSmith traces, using the Anthropic API directly.

The point of this repository is to evaluate persistent-agent patterns: checkpoint and resume, scheduled runs that reuse prior results, file memory, evals, and cost. Those patterns may later inform the owner's separate cto-os system. This repository must never touch cto-os.

PR2 adds the minimal agent, the SQLite checkpointer, LangSmith tracing, and the cost guard. Scheduling, file memory, and evals stay in later PRs. Tests never call a model or the network.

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
- Total spend stays under US$50. The cost guard tracks spend in a local ledger (token usage times a pinned Anthropic price table) and stops before 90% of the ceiling. When tracing is on, that cost is attached to the LangSmith run and compared with LangSmith's own total.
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
src/poc_agent/          agent, CLI, price table, cost guard
instructions.md         system prompt for the research watcher
skills/                 agent skills (empty until a later PR)
evals/                  LangSmith dataset and offline evals (PR4)
scripts/                schedule runner and cost report (later PRs)
docs/decision-report.md evidence report (PR5)
tests/                  local tests; no model or network calls
```

Checkpoint databases and the `data/` directory are gitignored. They stay on the machine that runs the agent.

## What the agent does

The example job is `summarize recent news on persistent AI agents with sources`.

`poc-agent run` builds a Deep Agent on Anthropic and checkpoints it with `langgraph-checkpoint-sqlite`, keyed by `--thread`. The same thread id on a later run continues that conversation. The only tool the model is offered is `read_public_feed`, which HTTP GETs one of two public feeds:

- `arxiv` — the arXiv API
- `hackernews` — the Hacker News Algolia API

The model passes a feed id, not a URL. The tool rejects any other id, sends `GET` only, and refuses redirects. Deep Agents' write, delete, and shell tools are not registered. The final summary is written under `data/runs/<thread-id>/`.

The default model is `claude-haiku-5-5` because this job is a short summary of two feeds and the ceiling is US$50. Set `ANTHROPIC_MODEL` to another id in the price table (for example `claude-sonnet-5-5`) to change it. An id that is not in the table is refused before any call.

## Cost guard

Spend is `token usage × src/poc_agent/pricing.py`. That table is the Claude API list price in USD per million tokens, copied from [Anthropic's pricing page](https://platform.claude.com/docs/en/about-claude/pricing) on 2026-12-14, for global routing at standard speed (no batch discount, fast mode, or US-only multiplier). Edit the `PRICES` dict to update it. A model missing from the dict fails closed.

Haiku 5.5, the default, is US$0.10 / US$0.50 per million input/output tokens up to 100,000 prompt tokens, and US$0.50 / US$2.50 above that. The pre-call estimate uses the higher rate when a model has one, plus 32,000 uncached input tokens and 2,048 output tokens. Live calls also set `max_tokens` to 2,048 and `max_retries` to 0 so a retry cannot add an unrecorded charge. If a response has no usage metadata, the ledger records the estimate instead of zero.

The ledger is `data/cost_ledger.sqlite`. Before each run and before each model call the guard reads it:

- At or above 75% of `POC_COST_CEILING_USD` (default 50, so US$37.50) it writes a warning alert and continues.
- At or above 90% (default US$45), or when the next call's estimate would reach 90%, it stops. The process exits with code 2.
- `POC_RUN_COST_CAP_USD` (default 2) is the same check for the current invocation only.

An alert is printed on stderr and written to `data/alerts/<timestamp>-<level>.json` (and `data/alerts/latest.json`) so an operator can relay it. The same row is stored in the ledger.

`poc-agent cost` prints spend, the ceiling, the warn and stop lines, the per-run cap, and the latest alert. It does not call a model. Its exit code is 0; the status field is `ok`, `warn`, or `stop`.

## LangSmith

Tracing uses environment variables only. It is on when `LANGSMITH_TRACING=true`. Any other value, including empty, leaves it off, and the agent still runs. `LANGSMITH_API_KEY` and `LANGSMITH_PROJECT` are read by the LangSmith SDK. This POC does not add another API key.

When tracing is on, each priced call adds `poc_cost_usd` to the current run. After the invocation the ledger compares that run's LangSmith `total_cost` with the local cost and stores the result (`attached`, `reconciled`, `mismatch`, or `unavailable`). The local ledger remains the source of truth for the guard. With tracing off the status is `tracing_off` and no client is created.

## Configuration

Copy `.env.example` to `.env` and fill in the two API keys. The example file has names and non-secret defaults only. Never commit `.env`.

| Variable | Role |
| --- | --- |
| `ANTHROPIC_API_KEY` | Anthropic API, used directly by the live agent |
| `ANTHROPIC_MODEL` | Claude model id. Default `claude-haiku-5-5` |
| `LANGSMITH_API_KEY` | LangSmith traces. Required only when tracing is on |
| `LANGSMITH_TRACING` | Set to `true` to export traces. Anything else leaves tracing off |
| `LANGSMITH_PROJECT` | LangSmith project name. Default `persistent-agent-poc` |
| `POC_COST_CEILING_USD` | Spend ceiling in US dollars. Default `50` |
| `POC_RUN_COST_CAP_USD` | Per-invocation cap in US dollars. Default `2` |
| `POC_COST_WARN_RATIO` | Warn at this fraction of the ceiling. Default `0.75` |
| `POC_COST_STOP_RATIO` | Stop at this fraction of the ceiling. Default `0.90` |
| `POC_DATA_DIR` | Local output, ledger, alerts, and checkpoints. Default `data` |

CI does not receive these values. Tests and lint do not call Anthropic, LangSmith, or any other network API.

## How to run

Requires Python 3.11 or newer and uv 0.13.15. CI installs that uv release and checks its SHA-256 checksum.

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install uv==0.13.15
uv sync --frozen
uv run ruff check .
uv run pytest
```

`uv sync` installs the pinned dependencies from `uv.lock`, including the dev tools (pytest and ruff). The project build uses `hatchling==1.33.0`. The tests pass without `.env`.

A live run loads `.env` from the current directory (existing environment variables win) and then calls Anthropic:

```bash
cp .env.example .env
# fill in ANTHROPIC_API_KEY; set LANGSMITH_TRACING=true and LANGSMITH_API_KEY to export traces
uv run poc-agent run --thread demo-1
uv run poc-agent cost
uv run poc-agent run --thread demo-1 --job "what changed since the last summary?"
```

`demo-1` is the checkpoint id. Running it again continues that thread. The summary path is printed as `output=`. A stop by the cost guard prints a `COST ALERT` on stderr, writes `data/alerts/latest.json`, and exits 2.
