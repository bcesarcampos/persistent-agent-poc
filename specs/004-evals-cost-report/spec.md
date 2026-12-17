# Feature Specification: Offline evals and cost report

**Feature Branch**: `004-evals-cost-report`

**Created**: 2026-12-14

**Status**: Draft

**Input**: PR4 from the POC plan (28–29 December 2026). An offline eval suite with fixed fixtures and graders that shows no regression across two prompt or model changes, and a cost report from the ledger and LangSmith (spend per run, total versus US$50, scheduled-run reuse rate, resume results). Any live eval run needs the owner's approval and stays under the cost guard.

## Dependencies

Depends on `specs/003-scheduling-memory` for `schedule_triggers` (reuse rate) and for the 5/5 resume tests whose results this report cites. Depends on `specs/002-agent-core` for the ledger, reconciliations, and the guard. `003` depends on `002`, which depends on `specs/001-scaffold`.

Do not start this implementation until `003` is merged. `specs/005-decision-report` depends on this spec: the decision report quotes this report and these eval results.

## User Scenarios & Testing *(mandatory)*

### User Story 1 - Fixed offline cases do not regress across two changes (Priority: P1)

The owner has a fixed set of cases. Each case has feed texts, the summary the watcher produced for a baseline prompt and the baseline model fixture, and two variants: one prompt change and one model-output change. Graders score every variant without calling a model or the network. Neither change makes a passing grade fail.

**Why this priority**: The README criterion is no eval regression across 2 prompt or model changes.

**Independent Test**: `tests/test_evals.py` loads the committed fixtures and runs the graders. It does not import `ChatAnthropic` and does not open a socket. One extra negative fixture, not counted as one of the two changes, drops a required source URL and must fail its grader, so a silent always-pass grader cannot satisfy the suite.

**Acceptance Scenarios**:

1. **Given** the baseline fixtures, **When** graders run, **Then** every baseline case passes every grader that the case declares.
2. **Given** the prompt-change variant of each case, **When** graders run, **Then** no grader that passed on the baseline fails on the variant.
3. **Given** the model-output variant of each case, **When** graders run, **Then** no grader that passed on the baseline fails on the variant.
4. **Given** the negative fixture whose summary omits a required source URL, **When** graders run, **Then** the citation grader fails that fixture.
5. **Given** the suite, **When** pytest collects it, **Then** it makes no HTTP request and no model call.

### User Story 2 - A local cost report covers spend, reuse, and resume (Priority: P1)

The owner runs one command and reads: spend for each invocation, the total against the US$50 ceiling, the reuse rate of scheduled ticks, and the resume results. The command reads the local ledger (and the local resume evidence file when the resume tests have written one). It does not call a model. It does not need an API key to print the ledger sections.

**Why this priority**: PR5 has to cite these numbers. They must be producible offline from the records PR2 and PR3 already store.

**Independent Test**: `tests/test_report.py` builds a ledger with two invocations, a mix of reused and paid trigger rows, and a small resume-results file. The report text contains the per-run amounts, the total, `ceiling_usd=50.00000000` (or the configured ceiling, which cannot exceed 50), the reuse fraction, and 5 resume lines. No network.

**Acceptance Scenarios**:

1. **Given** ledger calls for two invocation ids, **When** the report runs, **Then** each invocation's spend is printed and the total matches `Ledger.total_usd()`.
2. **Given** 1 paid trigger and 9 reused triggers, **When** the report runs, **Then** the reuse rate is 0.90 (9/10).
3. **Given** a resume evidence file with 5 passing points, **When** the report runs, **Then** the report lists 5/5 and does not claim a repeated paid step.
4. **Given** an empty ledger, **When** the report runs, **Then** it prints zero spend and does not call a model.

### User Story 3 - The operator runs one read-only LangSmith query; CI does not (Priority: P2)

LangSmith numbers in the cost report come from one live read-only query. The operator runs that query once with Bruno's `LANGSMITH_API_KEY` taken from the environment. The script reads the key from the environment only, never logs or prints it, and writes the result into the cost report. CI and pytest mock or skip that call. They do not contact LangSmith. The eval dataset is not uploaded.

**Why this priority**: The report needs LangSmith's own figures, and CI must not receive the key or call the API.

**Independent Test**: `tests/test_langsmith_query.py` injects a fake client and a sentinel key. The sentinel is absent from stdout, stderr, and the written report. With the variable unset, the script exits without calling the client. `tests/test_evals.py` does not load `langsmith`.

**Acceptance Scenarios**:

1. **Given** CI, **When** pytest runs, **Then** it does not call Anthropic or LangSmith. The query script is exercised with a fake client only.
2. **Given** the operator runs the query script once with `LANGSMITH_API_KEY` set in the environment, **When** it finishes, **Then** the cost report contains the LangSmith figures and the key appears in neither the output nor the logs.
3. **Given** the fixture directory, **When** the milestone is reviewed, **Then** the dataset is only `evals/fixtures/` and nothing uploads those files to LangSmith.

### Edge Cases

- A case with a feed error must say the feed failed and must not invent items from that feed.
- A summary that cites a URL that was not in the fixture fails the citation grader.
- Reuse rate with zero triggers prints `reuse_rate=unavailable` rather than dividing by zero.
- Missing resume evidence prints `resume_results=unavailable` rather than inventing 5/5.
- Until the operator has run the query once, the report's LangSmith section says the query has not been run. It does not substitute ledger reconciliation rows for that live result.
- The query script refuses to start when `LANGSMITH_API_KEY` is unset. It does not read the key from argv or from a committed file.
- The ceiling printed is the configured ceiling, and configuration still rejects a ceiling above 50.

## Requirements *(mandatory)*

### Functional Requirements

- **FR-001**: The suite is fixed fixtures plus deterministic graders. Graders are string and URL checks. They do not call a model.
- **FR-002**: The case count is at least 15 and at most 30, which is the README range. This spec fixes the count at 20 so the task list is concrete. The negative control fixture is additional and is not one of the 20.
- **FR-003**: Each of the 20 cases has a baseline summary, a prompt-change summary, and a model-output-change summary, all stored in git under `evals/fixtures/`. The feed texts are stored in the fixture. Tests do not fetch them.
- **FR-004**: Graders are: (G1) every successful feed's `source_url` appears in the summary; (G2) every URL in the summary is one of those source URLs; (G3) a declared feed error is acknowledged and that feed's absent body is not cited as a source; (G4) the summary is non-empty; (G5) each declared `must_mention` snippet appears.
- **FR-005**: "No regression" means no grader that passed on the baseline fails on the prompt-change variant or on the model-output variant. A failure that stays a failure is not a new regression. An improvement is allowed. The negative fixture must fail G1.
- **FR-006**: The two changes in the no-regression criterion are one prompt change and one model-output change. Each of the 20 cases has those two variants beside the baseline.
- **FR-007**: The model-output variant is a committed fixture. It is not a live call to a non-allowlisted model. A live model swap still requires an owner-approved allowlist change (constitution: Haiku 5.5 only).
- **FR-008**: `poc-agent report` prints per-invocation spend, total spend, ceiling, remaining, warn and stop lines, reuse rate from `schedule_triggers`, resume results, and the LangSmith figures written by the query script. The report command itself does not call a model and does not call LangSmith.
- **FR-009**: Resume results come from `data/resume_results.json` written by `tests/test_resume.py` (gitignored, under `POC_DATA_DIR`). When the file is absent the report says unavailable. The committed proof remains the pytest file and, in PR5, the quoted CI result.
- **FR-010**: LangSmith numbers in the cost report come from one live read-only LangSmith query. The operator runs it once. The script reads Bruno's `LANGSMITH_API_KEY` from the environment only, never logs or prints the key, and writes the result into the report. CI must not call LangSmith. Tests mock the client or skip the live call.
- **FR-011**: The eval dataset lives in the repo under `evals/fixtures/` only. This milestone does not upload it to LangSmith.
- **FR-012**: A live eval run is a separate, owner-approved invocation. It uses the cost guard and Haiku 5.5. It is not a pytest test and not a CI job.
- **FR-013**: `poc-agent cost` keeps its current fields so PR2 tests stay valid. `poc-agent report` is the new command and includes those facts plus reuse and resume.

### Key Entities

- **Eval case**: id, feed texts, feed errors, `must_mention` snippets, baseline summary, prompt-variant summary, model-variant summary.
- **Grade**: pass or fail per grader per summary.
- **Cost report**: text on stdout from the ledger, local evidence files, and the LangSmith result the operator's one query wrote.
- **LangSmith query result**: the read-only figures written once by `scripts/langsmith_cost_query.py`. The API key is not part of the result.
- **Reuse rate**: reused triggers divided by trigger rows from `schedule_triggers`.
- **Resume evidence**: five named points with pass/fail, written by the resume tests into `data/resume_results.json`.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: 20 cases, each with two variants, show zero grader regressions. The negative fixture fails G1.
- **SC-002**: The report's total equals the ledger total, and a 9/10 reuse fixture prints 0.90.
- **SC-003**: pytest for this milestone passes with no API keys and no network.
- **SC-004**: CI gains no secret and no live eval step.

## Out of Scope

- Filling the decision report (`specs/005-decision-report`), other than producing the artifacts it will quote.
- Any change to the owner's other systems.
- Calling Sonnet, Opus, Fable, or any id outside the Haiku 5.5 allowlist.
- A live eval or a LangSmith upload, in CI or as a dataset sync. The only LangSmith call in this milestone is the operator's one read-only query, and CI does not make it.
- Rewriting the scheduler or the checkpointer.
- Raising the ceiling or weakening the guard.
- A hosted eval service.

## Assumptions

- 20 cases is inside the README's 15–30 range. FR-002 states that count so implementation does not pick another number inside the range.
- "Model change" in the offline suite is a second summary fixture labeled with a model id. It does not call that model.
- The prompt change is a second instructions text stored on the case, not an edit to `instructions.md` required for the grader (the implementation may also show the two texts in `evals/prompts/`). The grader scores summaries, not the prompt file itself.
- Ledger reconciliation rows stay in the ledger for the guard. They are not the LangSmith numbers in this report. Those numbers are the one query the operator runs.
- The local ledger remains the source of truth for the cost guard. The query does not move the guard.
