# Scripts

This directory documents how to run the research watcher on a local clock. The repository does not install a cron job, a launchd job, or a GitHub Actions schedule.

The process entry point is one tick. Cron holds the clock. The tick does not sleep until 08:00.

Constants in `src/poc_agent/schedule.py`:

- `SCHEDULE_TZ = "America/Sao_Paulo"`
- `SCHEDULE_CRON = "0 8 * * *"` (once a day at 08:00 BRT)

Example crontab. Replace the path. Do not commit secrets into the crontab file if you keep it in this repo; the API key stays in the ignored `.env` next to the checkout.

```cron
CRON_TZ=America/Sao_Paulo
0 8 * * * cd /path/to/persistent-agent-poc && uv run poc-agent schedule --once --thread research-watcher
```

`poc-agent schedule --once` fetches the configured feeds, hashes them, and reuses the previous summary when every hash matches. A changed feed runs the existing agent through the cost guard. A feed that fails to load is logged in `data/schedule.log`, skips the model, prints the failure on stderr, and exits 3 so cron can flag it. The next run fetches again. A cost-guard stop still exits 2. `poc-agent run` exits 3 when `read_public_feed` returns an `Error:` result.

## Cost report

`poc-agent report` reads the local ledger, `data/resume_results.json` when the resume tests have written one, and `data/langsmith_cost.json` when the query below has been run. It does not call a model and it does not call LangSmith. Until the query file exists, the report prints `langsmith=not_queried`. It does not fill that section from ledger reconciliation rows.

LangSmith figures come from one read-only query. A person runs it once. CI does not run it, and pytest mocks the client. The command takes no arguments. `LANGSMITH_API_KEY` is read from the environment (or the gitignored `.env`) and is never printed. `LANGSMITH_PROJECT` selects the project (default `persistent-agent-poc`).

```bash
uv run python scripts/langsmith_cost_query.py
uv run poc-agent report
```

The script performs one `read_project` call with project stats and writes `data/langsmith_cost.json` under `POC_DATA_DIR` (default `data/`). That file is gitignored. The script does not create a LangSmith dataset and does not upload `evals/fixtures/`.
