# Persistent research-watcher POC

A read-only research agent. It fetches two public feeds, summarizes them with the sources it actually read, and can resume the same conversation later. It is built with the LangChain Deep Agents SDK, a LangGraph SQLite checkpointer, and LangSmith tracing. Model calls go to the Anthropic API. The only model this process will call is Claude Haiku (`claude-haiku-5-5`). A local cost guard prices each call from a pinned Anthropic table and stops a run before spend can reach 90% of a US$50 ceiling.

The proof of concept exercises five patterns: checkpoint and resume, a scheduled run that reuses the previous result, file memory, offline evals, and cost tracking. It makes no writes to any external or production system, including the owner's other systems. The model is offered one tool, `read_public_feed`, which HTTP GETs a fixed list of public feeds. It cannot pass a URL, a host, or an HTTP method.

## Status

Work is spec-driven. Specs 001–004 are implemented. Spec 005, the decision report, is still a placeholder.

| Spec | What landed | Status |
| --- | --- | --- |
| [001 scaffold](specs/001-scaffold/spec.md) | Package layout, pinned toolchain, and CI | Done |
| [002 agent core](specs/002-agent-core/spec.md) | Deep Agent, SQLite checkpointer, LangSmith tracing, cost guard | Done |
| [003 scheduling and memory](specs/003-scheduling-memory/spec.md) | One local schedule tick, file memory, five resume tests | Done |
| [004 evals and cost report](specs/004-evals-cost-report/spec.md) | 20 offline fixtures, graders, and `poc-agent report` | Done. The dataset is only the files in `evals/fixtures/`. Nothing uploads them to LangSmith. |
| [005 decision report](specs/005-decision-report/spec.md) | Evidence and a go or no-go in `docs/decision-report.md` | Pending |

## Quick start

Requires Python 3.11 or newer and [uv](https://docs.astral.sh/uv/) 0.13.15. CI installs that uv release and checks its SHA-256 checksum. `uv sync --frozen` installs the pinned dependencies from `uv.lock`, including pytest and ruff. The build backend is `hatchling==1.33.0`.

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install uv==0.13.15
uv sync --frozen
uv run ruff check .
uv run pytest
```

Tests pass without `.env`. They do not call a model or the network.

A live run loads `.env` from the current directory. Variables already set in the environment win. Copy the example, fill in the keys locally, and do not commit `.env`.

```bash
cp .env.example .env
uv run poc-agent smoke
uv run poc-agent run --thread demo-1
uv run poc-agent cost
uv run poc-agent report
uv run poc-agent run --thread demo-1 --job "what changed since the last summary?"
uv run poc-agent schedule --once --thread demo-1
```

`demo-1` is the checkpoint id. Running it again continues that thread. The summary path is printed as `output=`.

## Commands

| Command | What it does |
| --- | --- |
| `poc-agent run --thread <id>` | Run or resume one research thread on Anthropic. Optional `--job` replaces the default summary request. |
| `poc-agent cost` | Print local spend against the ceiling, including `latest_reconciliation`. Does not call a model. |
| `poc-agent smoke` | One short live completion (`Reply with the single word ok.`) through the same guard and ledger. Does not fetch feeds. |
| `poc-agent schedule --once --thread <id>` | One tick, then exit. When every feed hash matches the last snapshot, it prints `reused=true` and does not call the model. The arXiv hash ignores the feed-level Atom `<updated>` timestamp, which changes on every fetch. An `<updated>` inside an `<entry>` still counts. |
| `poc-agent report` | Print per-invocation spend, the reuse rate, resume evidence, and LangSmith figures when `data/langsmith_cost.json` exists. Does not call a model or LangSmith. |

`poc-agent schedule` requires `--once`. The example daily crontab (08:00 America/Sao_Paulo) is in `scripts/README.md`. This repository does not install that job, and CI does not schedule it.

LangSmith totals in the report come from one read-only query, run by hand:

```bash
uv run python scripts/langsmith_cost_query.py
```

The script reads `LANGSMITH_API_KEY` from the environment, writes `data/langsmith_cost.json`, and does not print the key. It does not create a dataset or upload `evals/fixtures/`. CI does not run it. Until that file exists, `poc-agent report` prints `langsmith=not_queried`.

Exit codes:

| Code | Meaning |
| --- | --- |
| 0 | The command finished. `poc-agent cost` and `poc-agent report` always use 0 and print `status=ok`, `warn`, or `stop`. |
| 1 | Configuration or startup error: missing API key, unknown or non-allowlisted model, bad thread id, or a ceiling or ratio above the hard limit. |
| 2 | The guard stopped the run. A dollar-spend stop prints `COST ALERT`. An input-size cap stop prints `INPUT CAP ALERT`. Both are on stderr and under `data/alerts/`. |
| 3 | A feed failed. `poc-agent schedule --once` logs `data/schedule.log`, skips the model, and prints the failure on stderr. `poc-agent run` prints each `Error:` tool result on stderr. |

## Configuration

`.env.example` lists names and non-secret defaults only. Never commit `.env`.

| Variable | Role |
| --- | --- |
| `ANTHROPIC_API_KEY` | Anthropic API, used directly by the live agent |
| `ANTHROPIC_MODEL` | Claude model id. Default `claude-haiku-5-5` |
| `LANGSMITH_API_KEY` | LangSmith traces, and the one-time cost query. Required only when tracing is on, or when running that query |
| `LANGSMITH_TRACING` | Set to `true` to export traces. Anything else leaves tracing off |
| `LANGSMITH_PROJECT` | LangSmith project name. Default `persistent-agent-poc` |
| `POC_COST_CEILING_USD` | Spend ceiling in US dollars. Default `50`. Values above 50 are rejected |
| `POC_RUN_COST_CAP_USD` | Per-invocation cap in US dollars. Default `2` |
| `POC_COST_WARN_RATIO` | Warn at this fraction of the ceiling. Default `0.75`. Must be below the stop ratio |
| `POC_COST_STOP_RATIO` | Stop at this fraction of the ceiling. Default `0.90`. Values above 0.90 are rejected |
| `POC_MAX_INPUT_TOKENS` | Per-call input cap. Default `100000`. The worst-case price uses this cap |
| `POC_MAX_OUTPUT_TOKENS` | Per-call output cap (`max_tokens`). Default `8192`. Values above 128000 are rejected. Thinking tokens count toward it. The worst-case price uses this cap |
| `POC_DATA_DIR` | Local output, ledger, alerts, and checkpoints. Default `data` |

CI does not receive these values.

## What the agent does

The default job is `summarize recent news on persistent AI agents with sources`.

`poc-agent run` checkpoints the Deep Agent with `langgraph-checkpoint-sqlite`, keyed by `--thread`. The same thread id on a later run continues that conversation. `read_public_feed` accepts a feed id, not a URL:

- `arxiv` — the arXiv API
- `hackernews` — the Hacker News Algolia API

The tool sends `GET` only and refuses redirects. Deep Agents' write, delete, and shell tools are not registered. The summary is written under `data/runs/<thread-id>/`. File memory of sources already reported lives in `data/memory/reported.json`, which is shared across threads. Checkpoint databases and the `data/` directory are gitignored.

A shared thread keeps its checkpoint, so a later tick can resume. Before each model call, turns older than the latest user message are compacted to that user text and the visible summary, with a note that those summaries followed live `read_public_feed` calls whose tool bodies were omitted for the context budget. Raw feed bodies and thinking blocks from those earlier turns are not sent again. The prior-turn window is sized against the turn's opening user message only, so every model call in that tick sends the same history prefix and thinking signatures from earlier calls stay valid. Compacted history plus that opening message stays at or below three fifths of `POC_MAX_INPUT_TOKENS`. Later tool bodies on the same turn can make the prepared request larger than that history budget; the request still has to stay under the input cap. Reported sources stay in the memory file.

Each feed is reduced to the fields a summary needs before that cap. An arXiv entry keeps its title, dates, authors, abstract link, and summary. A Hacker News hit keeps its title, story URL, `objectID`, author, points, comment count, time, and story text. Highlight markup and the feed-level arXiv `<updated>` timestamp are not sent. The per-feed cap is 20,000 characters, so two feeds stay well under the 100,000 input-token cap. Item links from the fetch that the summary did not place inline are appended under a labeled heading.

The only model id that can run is `claude-haiku-5-5`. A dated snapshot (`claude-haiku-5-5-YYYYMMDD`) is the same model. The price table also documents `claude-sonnet-5-5`, `claude-opus-5-5`, and `claude-fable-5-2`. Those ids are refused at startup until the allowlist in code is changed. Haiku is also refused when one worst-case call, at the input cap and `max_tokens`, is larger than the gap between the stop line and the ceiling.

## Cost guard

Spend is token usage times the table in `src/poc_agent/pricing.py`. That table is the Claude API list price in USD per million tokens, copied from [Anthropic's pricing page](https://platform.claude.com/docs/en/about-claude/pricing) on 2026-12-14, for global routing at standard speed (no batch discount, fast mode, or US-only multiplier). A model missing from the dict fails closed.

Haiku 5.5 is US$0.10 / US$0.50 per million input/output tokens up to 100,000 prompt tokens, and US$0.50 / US$2.50 above that. Its 1-hour cache write is US$0.20 per million tokens on the lower tier and US$1 above 100,000. Before each call the guard prices a worst case of `POC_MAX_INPUT_TOKENS` input tokens (default 100,000) at that 1-hour cache-write rate, plus `POC_MAX_OUTPUT_TOKENS` output tokens (default 8,192, the live `max_tokens`) at the output rate. At the default caps that is about US$0.024. The higher tier is used only when the input cap is over 100,000. The input count is one token per character and includes the system prompt and each tool's full JSON schema. Thinking-block signatures are not part of that count: they are authenticators, and counting them as one token per character stopped a cheap multi-tick run. Thinking text is still counted. A request over the cap is refused before the call and labeled `INPUT CAP ALERT`, which is separate from a `COST ALERT` dollar-spend stop. Live calls set `max_retries` to 0. Sampling parameters (`temperature`, `top_p`, `top_k`) are not sent. If a response has no usage metadata, the ledger records the worst case instead of zero. After a call is recorded, spend at or over the stop line aborts the run. Adaptive thinking on Haiku 5.5 counts toward `max_tokens`, which is why the output cap is 8,192 rather than 2,048.

The ledger is `data/cost_ledger.sqlite`. Before each run and before each model call the guard reads it:

- At or above 75% of `POC_COST_CEILING_USD` (default 50, so US$37.50) it writes a warning alert and continues, unless the worst case would cross the stop line.
- At or above 90% (default US$45), or when the next call's worst case would reach 90%, it stops.
- `POC_RUN_COST_CAP_USD` (default 2) is the same worst-case check for the current invocation only.

`POC_COST_CEILING_USD` cannot be set above 50. `POC_COST_STOP_RATIO` cannot be set above 0.90. The warn ratio must stay below the stop ratio.

An alert is printed on stderr and written to `data/alerts/<timestamp>-<level>.json` and `data/alerts/latest.json`. The same row is stored in the ledger. Deep Agents' summarization middleware is disabled so a summary cannot call the model outside the guard.

`poc-agent cost` prints spend, the ceiling, the warn and stop lines, the per-run cap, the latest alert, and `latest_reconciliation`. `poc-agent report` includes that same block. `pending` means LangSmith has not priced the run yet.

## LangSmith

Tracing uses environment variables only. It is on when `LANGSMITH_TRACING=true`. Any other value, including empty, leaves it off, and the agent still runs. `LANGSMITH_API_KEY` and `LANGSMITH_PROJECT` are read by the LangSmith SDK. This POC does not add another API key.

When tracing is on, each priced call adds its cost to `poc_cost_usd` on that run and on the trace root. The value accumulates; a later call does not replace the earlier total. After the invocation the ledger compares its invocation total with the root run's LangSmith `total_cost`, read with `Client.runs.retrieve`, or with the sum of the child LLM runs when the root has no cost. LangSmith often still reports that total as 0 for a few seconds. While the local cost is above 0 and the remote cost is 0 or missing, the comparison waits with backoff up to `POC_RECONCILE_MAX_WAIT_SECONDS` (default 30). If the cost is still not ready, the status is `pending`. `mismatch` means LangSmith returned a non-zero total that differs from the ledger by more than 0.000001 USD. Other results are `attached`, `reconciled`, or `unavailable`. The local ledger remains the source of truth for the guard. With tracing off the status is `tracing_off` and no client is created.

Those reconciliation rows are not the LangSmith section of `poc-agent report`. That section reads `data/langsmith_cost.json` from the one-time query above.

## Tests and CI

GitHub Actions runs three jobs on pull requests and on pushes to `main`: `ruff`, `pytest`, and `gitleaks`. Pytest sets `LANGSMITH_TRACING` and `LANGSMITH_TEST_TRACKING` to `false`. Tests replace feed HTTP and the model with fakes. They do not call Anthropic, LangSmith, or any other network API, and CI has no API keys. Gitleaks scans the full git history.

The offline eval suite is `tests/test_evals.py`. It scores 20 committed cases with deterministic graders. The 20 inputs are distinct, so one copied situation cannot hide a regression. Spec 004 fixed that count inside a 15–30 range. Each case has a baseline summary, one prompt-change summary, and one model-output summary. A grader that passes on the baseline must still pass on both variants. The negative fixture is extra and is expected to fail. Nothing in `evals/` is uploaded.

## Specs

Specs, plans, and task lists are under `specs/`. They were created with GitHub Spec Kit (`specify-cli` 1.5.0). The project rules are in `.specify/memory/constitution.md`. Cursor skills for the same workflow live in `.cursor/skills/`. `specs/README.md` records how the kit was initialized. The agent's system prompt is `instructions.md`.

## Layout

```text
src/poc_agent/          agent, CLI, price table, cost guard, report
instructions.md         system prompt for the research watcher
skills/                 placeholder; no agent skills yet
evals/                  20 offline fixtures, graders, and the two prompt texts
scripts/                local crontab example and the one-time LangSmith cost query
docs/decision-report.md decision report (spec 005, still a placeholder)
tests/                  local tests; no model or network calls
specs/                  spec-kit specs 001–005
```

## Goals

These are the outcomes spec 005 will judge. The report itself is not written yet.

- Resume works in 5/5 forced interruptions without redoing paid steps.
- A scheduled run uses the previous result in at least 90% of test triggers.
- No eval regression across 2 prompt or model changes.
- Total spend stays under US$50. The cost guard stops before 90% of the ceiling.
- Zero writes to any external system.
- `docs/decision-report.md` records the evidence.

## License

Released under the MIT License. See [LICENSE](LICENSE). Copyright (c) 2026 Bruno Campos.
