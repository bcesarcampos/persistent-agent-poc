# Persistent research-watcher POC

Read-only proof of concept for a persistent research-watcher agent, built with the LangChain Deep Agents SDK and LangGraph, a SQLite checkpointer, and LangSmith traces, using the Anthropic API directly.

The point of this repository is to evaluate persistent-agent patterns: checkpoint and resume, scheduled runs that reuse prior results, file memory, evals, and cost. Those patterns may later inform the owner's separate cto-os system. This repository must never touch cto-os.

PR2 adds the minimal agent, the SQLite checkpointer, LangSmith tracing, and the cost guard. PR3 adds one local schedule tick, file memory under `data/memory/`, and the five resume tests. PR4 adds 20 offline eval fixtures, deterministic graders, `poc-agent report`, and a one-time read-only LangSmith cost query that CI does not run. Tests never call a model or the network.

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
evals/                  20 offline fixtures, graders, and the two prompt texts
scripts/                local crontab example and the one-time LangSmith cost query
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

The only model this POC will call is `claude-haiku-5-5` (a dated `claude-haiku-5-5-YYYYMMDD` snapshot is the same model). The price table also documents `claude-sonnet-5-5`, `claude-opus-5-5`, and `claude-fable-5-2`. Those ids are refused at startup until the owner approves a code change to the allowlist. Anthropic's model deprecations page lists `claude-opus-4-6` as active, not retired; this POC simply does not price or call it. Haiku is also refused when one worst-case call, at the input cap and `max_tokens`, is larger than the gap between the stop line and the ceiling.

## Cost guard

Spend is `token usage × src/poc_agent/pricing.py`. That table is the Claude API list price in USD per million tokens, copied from [Anthropic's pricing page](https://platform.claude.com/docs/en/about-claude/pricing) on 2026-12-14, for global routing at standard speed (no batch discount, fast mode, or US-only multiplier). Edit the `PRICES` dict to update it. A model missing from the dict fails closed.

Haiku 5.5 is US$0.10 / US$0.50 per million input/output tokens up to 100,000 prompt tokens, and US$0.50 / US$2.50 above that. Its 1-hour cache write is US$0.20 per million tokens on the lower tier and US$1 above 100,000. Before each call the guard prices a worst case of `POC_MAX_INPUT_TOKENS` input tokens (default 100,000) at that 1-hour cache-write rate, plus 2,048 output tokens (`max_tokens`) at the output rate. At the default cap that is about US$0.021. The higher tier is used only when the cap is over 100,000. The input count is one token per character and includes the system prompt and each tool's full JSON schema. A request over the cap is refused before the call. Live calls set `max_retries` to 0. Sampling parameters (`temperature`, `top_p`, `top_k`) are not sent. If a response has no usage metadata, the ledger records the worst case instead of zero. After a call is recorded, spend at or over the stop line aborts the run.

The ledger is `data/cost_ledger.sqlite`. Before each run and before each model call the guard reads it:

- At or above 75% of `POC_COST_CEILING_USD` (default 50, so US$37.50) it writes a warning alert and continues, unless the worst case would cross the stop line.
- At or above 90% (default US$45), or when the next call's worst case would reach 90%, it stops.
- `POC_RUN_COST_CAP_USD` (default 2) is the same worst-case check for the current invocation only.

`POC_COST_CEILING_USD` cannot be set above 50. `POC_COST_STOP_RATIO` cannot be set above 0.90. The warn ratio must stay below the stop ratio.

An alert is printed on stderr and written to `data/alerts/<timestamp>-<level>.json` (and `data/alerts/latest.json`) so an operator can relay it. The same row is stored in the ledger.

Exit codes:

| Code | Meaning |
| --- | --- |
| 0 | The command finished. `poc-agent cost` and `poc-agent report` always use 0 and print `status=ok`, `warn`, or `stop`. |
| 1 | Configuration or startup error: missing API key, unknown or non-allowlisted model, bad thread id, or a ceiling or ratio above the hard limit. |
| 2 | The cost guard stopped the run. A `COST ALERT` is on stderr and under `data/alerts/`. |
| 3 | A feed failed. `poc-agent schedule --once` logs `data/schedule.log`, skips the model, and prints the failure on stderr. `poc-agent run` prints each `Error:` tool result on stderr. Cron can treat any non-zero status as a failure. |

`poc-agent cost` prints spend, the ceiling, the warn and stop lines, the per-run cap, and the latest alert. It does not call a model. Deep Agents' summarization middleware is disabled so a summary cannot call the model outside the guard.

## LangSmith

Tracing uses environment variables only. It is on when `LANGSMITH_TRACING=true`. Any other value, including empty, leaves it off, and the agent still runs. `LANGSMITH_API_KEY` and `LANGSMITH_PROJECT` are read by the LangSmith SDK. This POC does not add another API key.

When tracing is on, each priced call adds its cost to `poc_cost_usd` on that run and on the trace root. The value accumulates; a later call does not replace the earlier total. After the invocation the ledger compares its invocation total with the root run's LangSmith `total_cost`, or with the sum of the child LLM runs when the root has no cost. The result is `attached`, `reconciled`, `mismatch`, or `unavailable`. The local ledger remains the source of truth for the guard. With tracing off the status is `tracing_off` and no client is created.

LangSmith figures in `poc-agent report` are not those reconciliation rows. They come from one read-only query a person runs once:

```bash
uv run python scripts/langsmith_cost_query.py
```

The script reads `LANGSMITH_API_KEY` from the environment and writes `data/langsmith_cost.json`. It does not print the key, upload `evals/fixtures/`, or create a dataset. CI does not run it. `poc-agent report` prints `langsmith=not_queried` until that file exists.

## Configuration

Copy `.env.example` to `.env` and fill in the two API keys. The example file has names and non-secret defaults only. Never commit `.env`.

| Variable | Role |
| --- | --- |
| `ANTHROPIC_API_KEY` | Anthropic API, used directly by the live agent |
| `ANTHROPIC_MODEL` | Claude model id. Default `claude-haiku-5-5` |
| `LANGSMITH_API_KEY` | LangSmith traces. Required only when tracing is on |
| `LANGSMITH_TRACING` | Set to `true` to export traces. Anything else leaves tracing off |
| `LANGSMITH_PROJECT` | LangSmith project name. Default `persistent-agent-poc` |
| `POC_COST_CEILING_USD` | Spend ceiling in US dollars. Default `50`. Values above 50 are rejected |
| `POC_RUN_COST_CAP_USD` | Per-invocation cap in US dollars. Default `2` |
| `POC_COST_WARN_RATIO` | Warn at this fraction of the ceiling. Default `0.75`. Must be below the stop ratio |
| `POC_COST_STOP_RATIO` | Stop at this fraction of the ceiling. Default `0.90`. Values above 0.90 are rejected |
| `POC_MAX_INPUT_TOKENS` | Per-call input cap. Default `100000`. The worst-case price uses this cap |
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
uv run poc-agent smoke
uv run poc-agent run --thread demo-1
uv run poc-agent cost
uv run poc-agent report
uv run poc-agent run --thread demo-1 --job "what changed since the last summary?"
uv run poc-agent schedule --once --thread demo-1
```

`poc-agent schedule --once` runs a single tick and exits. When the feed hashes match the last snapshot it prints `reused=true` and does not call the model. The daily 08:00 America/Sao_Paulo crontab is an example in `scripts/README.md`. This repository does not install that job and CI does not schedule it.

`poc-agent report` prints the local ledger, the reuse rate, resume evidence, and LangSmith figures when `data/langsmith_cost.json` exists. It does not call a model. The one-time query that writes that file is documented in `scripts/README.md`.

`poc-agent smoke` makes one short live completion (`Reply with the single word ok.`) through the same guard and ledger. It does not fetch feeds or resume a research thread. Use it to confirm the API key before a full run.

`demo-1` is the checkpoint id. Running it again continues that thread. The summary path is printed as `output=`. A stop by the cost guard prints a `COST ALERT` on stderr, writes `data/alerts/latest.json`, and exits 2. A failed feed exits 3.
