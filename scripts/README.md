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

`poc-agent schedule --once` fetches the configured feeds, hashes them, and reuses the previous summary when every hash matches. A changed feed runs the existing agent through the cost guard. A feed that fails to load is logged in `data/schedule.log`, skips the model, and is retried on the next run.

The cost report is a later milestone (`specs/004-evals-cost-report`). It is not in this directory yet.
