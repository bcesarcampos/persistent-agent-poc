# Implementation Plan: Offline evals and cost report

**Branch**: `004-evals-cost-report` | **Date**: 2026-12-14 | **Spec**: [spec.md](spec.md)

**Input**: Feature specification from `specs/004-evals-cost-report/spec.md`

## Summary

Commit 20 JSON fixtures and pure-Python graders under `evals/`. Pytest scores the baseline and two variants and fails if a passing grade regresses. Add `poc-agent report`, which reads the existing ledger, the `schedule_triggers` table from PR3, and an optional local resume file. Leave live LangSmith calls and dataset upload unimplemented until the owner resolves the clarifications. Do not add those calls to CI.

## Technical Context

**Language/Version**: Python 3.11+

**Primary Dependencies**: no new packages. Graders use the standard library. The report uses `Ledger` and `Settings`.

**Storage**: fixtures in git under `evals/fixtures/`. Ledger and `data/resume_results.json` stay gitignored.

**Testing**: pytest. No network. No `ChatAnthropic`.

**Target Platform**: local CLI and CI pytest

**Project Type**: single package plus an `evals/` data directory

**Performance Goals**: the whole offline suite runs inside the existing CI job without credentials

**Constraints**: constitution. Guard remains mandatory for any live call, and this plan adds no live call. Haiku 5.5 only. Ceiling US$50. Tests never call the network.

**Scale/Scope**: 20 cases, 5 graders, 2 variants each, one report command. One user.

## Constitution Check

*GATE: must pass before implementation.*

- Read-only: graders do not fetch. The report does not POST. No dataset upload until FR-011 is answered by the owner.
- Secrets: tests and the default report do not read API keys. CI unchanged.
- Offline tests: fixtures are files. A test that patches sockets is unnecessary if the modules under test do not import clients. `tests/test_evals.py` asserts `anthropic`, `langsmith`, and `httpx` are not loaded, following the spirit of `tests/test_smoke.py`.
- Guard: no new model call. If a later owner-approved live command is added, it must call `CostGuard.check_before_model_call` and `record_model_call`. This plan does not add that command.
- Haiku-only: fixture labels may name only `claude-haiku-5-5` for the baseline. The model-output variant is still a fixture; its label may be a second id only as text inside the JSON. The code must not call that id.
- Delivery: implementation is PR4, after PR3 merges. One pull request. Owner merges. Do not edit the CI workflow except if a test path needs nothing from it (it should not).

FR-006, FR-010, and FR-011 stay open. The plan below implements the offline reading that does not require them: one prompt variant, one model-output variant, stored reconciliation rows labeled as stored, and no upload.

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
src/poc_agent/report.py           # text report from Ledger
src/poc_agent/cli.py              # `report` subcommand
tests/test_evals.py
tests/test_report.py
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
- `langsmith=<status> stored_cost_usd=<amount or none>` from `latest_reconciliation`, labeled `source=ledger`

Do not construct a LangSmith client in `render`. That waits on FR-010.

`poc-agent report` calls `render` and exits 0 even when status is `stop`, matching `poc-agent cost`. It does not call the model.

### Resume file

PR3's `tests/test_resume.py` gains a helper that writes `data/resume_results.json` in the test's `tmp_path` (the `POC_DATA_DIR` the test already uses). The report test writes its own file. Production code does not invent resume results. The implementation PR only teaches the test to emit the file the report knows how to read.

Suggested JSON: `{"points": [{"name": "before-first-get", "passed": true, "repeated_paid_steps": 0}, ...]}` with the five names from spec 003 User Story 4. `repeated_paid_steps` must be 0 for a pass.

### Live path

No `poc-agent eval-live` command in this milestone. Document in `evals/README.md` that a live run needs the owner's approval, uses `poc-agent run` (already guarded), and is not part of pytest. That satisfies FR-012 without a new spend path.

### CI

No workflow edits. Pytest will collect `tests/test_evals.py` and `tests/test_report.py` on the existing job.

## Complexity Tracking

No new dependency and no live client. The two-variant fixture is larger than a single golden file because the success criterion needs two changes. That is the requirement, not an extra subsystem.

Leaving LangSmith upload out until FR-011 is answered avoids an external write the constitution does not allow on the agent's behalf.

## Constitution check after design

Offline graders, offline report, no CI secrets, no new model call, Haiku allowlist unchanged, PR4 only after PR3. Gate passes for the specified offline scope. The three clarifications are not implemented as guesses.
