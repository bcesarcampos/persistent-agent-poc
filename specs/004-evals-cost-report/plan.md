# Implementation Plan: Offline evals and cost report

**Branch**: `004-evals-cost-report` | **Date**: 2026-12-14 | **Spec**: [spec.md](spec.md)

**Input**: Feature specification from `specs/004-evals-cost-report/spec.md`

## Summary

Commit 20 JSON fixtures and pure-Python graders under `evals/fixtures/`. The two changes are one prompt change and one model-output change. Pytest scores both and fails if a passing grade regresses. Add `poc-agent report` for the ledger, reuse rate, and resume results. LangSmith figures come from one read-only query the operator runs once via `scripts/langsmith_cost_query.py`, using `LANGSMITH_API_KEY` from the environment. The script never logs or prints the key and writes the result into the report. CI mocks that call and does not upload fixtures.

## Technical Context

**Language/Version**: Python 3.11+

**Primary Dependencies**: no new packages. Graders use the standard library. The report uses `Ledger` and `Settings`.

**Storage**: fixtures in git under `evals/fixtures/`. Ledger and `data/resume_results.json` stay gitignored.

**Testing**: pytest. No network. The LangSmith query is mocked. No `ChatAnthropic`.

**Target Platform**: local CLI and CI pytest

**Project Type**: single package plus an `evals/` data directory

**Performance Goals**: the whole offline suite runs inside the existing CI job without credentials

**Constraints**: constitution. Guard remains mandatory for any live call, and this plan adds no live call. Haiku 5.5 only. Ceiling US$50. Tests never call the network.

**Scale/Scope**: 20 cases, 5 graders, one prompt variant and one model-output variant each, one report command, one operator query script. One user. The operator runs the query once.

## Constitution Check

*GATE: must pass before implementation.*

- Read-only: graders do not fetch. The dataset is not uploaded. The LangSmith script issues one read and does not create or update LangSmith objects.
- Secrets: the query script reads `LANGSMITH_API_KEY` from the environment only. It never logs or prints the value. Tests use a sentinel and assert it is absent from output. CI does not receive the key.
- Offline tests: fixtures are files. Pytest mocks the LangSmith client or skips the live call. `tests/test_evals.py` does not load `langsmith`. A test must not open a socket to LangSmith.
- Guard: no new model call. The query is not a model call. The ledger stays the guard's source of truth.
- Haiku-only: fixture labels may name only `claude-haiku-5-5` for the baseline. The model-output variant is still a fixture; its label may be a second id only as text inside the JSON. The code must not call that id.
- Delivery: implementation is PR4, after PR3 merges. One pull request. Owner merges. Do not edit the CI workflow.

The two regression changes are one prompt change and one model-output change. LangSmith numbers are the operator's one query, not ledger reconciliation rows. Fixtures stay under `evals/fixtures/` and are not uploaded.

## Project Structure

### Documentation (this feature)

```text
specs/004-evals-cost-report/
├── spec.md
├── plan.md
└── tasks.md
```

### Source Code (repository root)

```text
evals/fixtures/case-01.json … case-20.json
evals/fixtures/negative-missing-url.json
evals/prompts/baseline.md
evals/prompts/variant.md          # the prompt change text, not wired to a live model
evals/graders.py                  # G1–G5, pure functions
src/poc_agent/report.py           # text report from Ledger plus the query result file
src/poc_agent/cli.py              # `report` subcommand; does not call LangSmith
scripts/langsmith_cost_query.py   # one read-only query; the operator runs it once
tests/test_evals.py
tests/test_report.py
tests/test_langsmith_query.py     # fake client; asserts the key is not printed
tests/test_resume.py              # PR3 file; extend it to write data/resume_results.json
```

`evals/README.md` is updated in the implementation PR to point at the fixtures. This spec PR does not implement them.

**Structure Decision**: Graders live in `evals/` so the dataset and the checks sit together. The report lives in the package because it is a CLI. Pytest adds `evals` via the existing `pythonpath = ["."]` setting in `pyproject.toml` (already true; do not change pytest config unless import fails, and prefer a package-relative import that does not need a config edit).

## Design

### Fixture shape

Each `case-NN.json` file:

```json
{
  "id": "case-01",
  "feeds": {
    "arxiv": "source_url: https://export.arxiv.org/api/query?...\n\n<body>",
    "hackernews": "source_url: https://hn.algolia.com/api/v1/search_by_date?...\n\n<body>"
  },
  "feed_errors": [],
  "must_mention": ["persistent agents"],
  "baseline": "<summary>",
  "prompt_variant": "<summary for the prompt change>",
  "model_variant": "<summary for the model-output change>"
}
```

Feed texts are the strings `fetch_feed` would have returned, including the `source_url` line, so G1 and G2 can parse URLs the same way the tool formats them. Authors copy URLs from `PUBLIC_FEEDS` or use fixture-local https URLs. They do not fetch at test time.

The negative fixture has the same feeds and a baseline that omits one `source_url`. It has no variants. The test expects G1 to fail and does not include it in the regression count.

### Graders

`evals/graders.py` exposes `grade(case, summary) -> dict[str, bool]`. URL detection is a conservative `https://` scan, not a model. G2 fails if the summary contains an `https://` URL that is not a `source_url` in a successful feed. G3 applies only when `feed_errors` is non-empty: the summary must contain the feed id and a failure word already used by the tool (`Error`), and must not contain a `must_mention` snippet tagged on that errored feed (put those snippets on the feed error object, not in the global list).

Regression: for each case, for each grader key, if baseline is true and a variant is false, fail the test with the case id and grader name.

### Report

`report.render(settings, ledger, resume_path) -> str` keeps the keys from `cost_report` and adds:

- one `invocation=<id> spent_usd=<amount> calls=<n>` line per invocation id in `calls`
- `reuse_rate=<reused>/<total>` or `reuse_rate=unavailable` when there are no trigger rows
- `resume=<point> pass=<true|false>` for each object in the JSON file, or `resume_results=unavailable`
- `langsmith_total_usd=<amount>` from `data/langsmith_cost.json` when the operator's query has written it, labeled `source=langsmith_query`. If that file is absent, print `langsmith=not_queried`. Do not fill this line from ledger reconciliation rows.

`render` does not construct a LangSmith client. The client lives only in `scripts/langsmith_cost_query.py`.

`poc-agent report` calls `render` and exits 0 even when status is `stop`, matching `poc-agent cost`. It does not call the model.

### Resume file

PR3's `tests/test_resume.py` gains a helper that writes `data/resume_results.json` in the test's `tmp_path` (the `POC_DATA_DIR` the test already uses). The report test writes its own file. Production code does not invent resume results. The implementation PR only teaches the test to emit the file the report knows how to read.

Suggested JSON: `{"points": [{"name": "before-first-get", "passed": true, "repeated_paid_steps": 0}, ...]}` with the five names from spec 003 User Story 4. `repeated_paid_steps` must be 0 for a pass.

### LangSmith query

`scripts/langsmith_cost_query.py`:

- Reads `LANGSMITH_API_KEY` with `os.environ` only. Missing key: exit 1, message names the variable, and no client is constructed.
- Does not accept the key as an argument. Does not write the key into `data/langsmith_cost.json`, stdout, stderr, or a log.
- Performs one read-only LangSmith query for project spend. It does not create a dataset, upload fixtures, or post runs.
- Writes `data/langsmith_cost.json` (under `POC_DATA_DIR`, gitignored) with the totals and `source=langsmith_query`. `poc-agent report` includes that file.
- The operator runs this script once. CI does not run it against LangSmith.

Tests pass a fake client into the query function and a sentinel string as the key. They assert the sentinel is absent from captured stdout, stderr, and the JSON file. They assert the unset-key path makes zero client calls. They do not skip a live network test; the live call is not part of pytest.

### Dataset

`evals/fixtures/` is the only dataset. `evals/README.md` says the files are not uploaded to LangSmith. No upload function is added.

### Live eval

No `poc-agent eval-live` command in this milestone. A live model run still needs Bruno's approval, uses `poc-agent run` (already guarded), and is not part of pytest.

### CI

No workflow edits. Pytest collects `tests/test_evals.py`, `tests/test_report.py`, and `tests/test_langsmith_query.py` on the existing job. The job does not set `LANGSMITH_API_KEY` and does not call LangSmith.

## Complexity Tracking

The query script is a separate entry point so `poc-agent report` and CI stay offline. The two-variant fixture is one prompt change and one model-output change, which is the no-regression pair the owner chose.

The dataset stays in git. An upload would be an external write the constitution does not allow.

## Constitution check after design

Offline graders, report command does not call LangSmith, CI does not call LangSmith, the key is never printed, no dataset upload, no new model call, Haiku allowlist unchanged, PR4 only after PR3. The one live read is the operator's run, not an agent tool and not a test. Gate passes. The constitution does not need an amendment: tests still never call the network, CI still has no API key, and the query does not write to LangSmith.
