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

### User Story 3 - A live eval or a live LangSmith refresh needs the owner (Priority: P2)

Anything that calls Anthropic, or that contacts LangSmith at report time or eval time, runs only after the owner approves that run. Every model call in that run goes through the existing cost guard. CI never does it.

**Why this priority**: The constitution forbids unapproved spend and forbids secrets in CI.

**Independent Test**: The offline suite's tests assert they do not read `ANTHROPIC_API_KEY` and do not construct a LangSmith client. There is no CI step that runs a live eval.

**Acceptance Scenarios**:

1. **Given** CI, **When** pytest runs, **Then** it does not call Anthropic or LangSmith.
2. **Given** the owner has not approved a live run, **When** an operator looks for a live-eval command, **Then** the default `report` and `evals` test path stay offline.
3. **Given** the owner approves a live eval, **When** it calls the model, **Then** the call uses `claude-haiku-5-5` and the cost guard, and it stops at the 90% line.

### Edge Cases

- A case with a feed error must say the feed failed and must not invent items from that feed.
- A summary that cites a URL that was not in the fixture fails the citation grader.
- Reuse rate with zero triggers prints `reuse_rate=unavailable` rather than dividing by zero.
- Missing resume evidence prints `resume_results=unavailable` rather than inventing 5/5.
- LangSmith reconciliation rows already in the ledger can be printed without a network call. A fresh API query is the live path in User Story 3.
- The ceiling printed is the configured ceiling, and configuration still rejects a ceiling above 50.

## Requirements *(mandatory)*

### Functional Requirements

- **FR-001**: The suite is fixed fixtures plus deterministic graders. Graders are string and URL checks. They do not call a model.
- **FR-002**: The case count is at least 15 and at most 30, which is the README range. This spec fixes the count at 20 so the task list is concrete. The negative control fixture is additional and is not one of the 20.
- **FR-003**: Each of the 20 cases has a baseline summary, a prompt-change summary, and a model-output-change summary, all stored in git under `evals/fixtures/`. The feed texts are stored in the fixture. Tests do not fetch them.
- **FR-004**: Graders are: (G1) every successful feed's `source_url` appears in the summary; (G2) every URL in the summary is one of those source URLs; (G3) a declared feed error is acknowledged and that feed's absent body is not cited as a source; (G4) the summary is non-empty; (G5) each declared `must_mention` snippet appears.
- **FR-005**: "No regression" means no grader that passed on the baseline fails on the prompt-change variant or on the model-output variant. A failure that stays a failure is not a new regression. An improvement is allowed. The negative fixture must fail G1.
- **FR-006**: How the README's "2 prompt or model changes" is counted is [NEEDS CLARIFICATION: this spec uses one prompt-fixture change and one model-output-fixture change. Confirm if the owner wants any two changes, two prompt changes, or two model changes instead.]
- **FR-007**: The model-output variant is a committed fixture. It is not a live call to a non-allowlisted model. A live model swap still requires an owner-approved allowlist change (constitution: Haiku 5.5 only).
- **FR-008**: `poc-agent report` prints per-invocation spend, total spend, ceiling, remaining, warn and stop lines, reuse rate from `schedule_triggers`, and resume results. It does not call a model.
- **FR-009**: Resume results come from `data/resume_results.json` written by `tests/test_resume.py` (gitignored, under `POC_DATA_DIR`). When the file is absent the report says unavailable. The committed proof remains the pytest file and, in PR5, the quoted CI result.
- **FR-010**: Whether the LangSmith column is only the ledger's stored reconciliation rows, or the report must call the LangSmith API, is [NEEDS CLARIFICATION: a stored-row report is offline and matches the ledger as source of truth. An API query at report time needs `LANGSMITH_API_KEY`, is not run in CI, and needs the owner's approval.]
- **FR-011**: Whether PR4 uploads the fixtures to a LangSmith dataset is [NEEDS CLARIFICATION: the README names a LangSmith dataset. An upload is an external write and needs the owner's approval and `LANGSMITH_API_KEY`. The offline suite's dataset is the fixture directory either way.]
- **FR-012**: A live eval run is a separate, owner-approved invocation. It uses the cost guard and Haiku 5.5. It is not a pytest test and not a CI job.
- **FR-013**: `poc-agent cost` keeps its current fields so PR2 tests stay valid. `poc-agent report` is the new command and includes those facts plus reuse and resume.

### Key Entities

- **Eval case**: id, feed texts, feed errors, `must_mention` snippets, baseline summary, prompt-variant summary, model-variant summary.
- **Grade**: pass or fail per grader per summary.
- **Cost report**: text on stdout from the ledger and local evidence files.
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
- Any change to cto-os.
- Calling Sonnet, Opus, Fable, or any id outside the Haiku 5.5 allowlist.
- A live eval or a LangSmith upload inside CI.
- Rewriting the scheduler or the checkpointer.
- Raising the ceiling or weakening the guard.
- A hosted eval service.

## Assumptions

- 20 cases is inside the README's 15–30 range. FR-002 states that count so implementation does not pick another number inside the range.
- "Model change" in the offline suite is a second summary fixture labeled with a model id. It does not call that model.
- The prompt change is a second instructions text stored on the case, not an edit to `instructions.md` required for the grader (the implementation may also show the two texts in `evals/prompts/`). The grader scores summaries, not the prompt file itself.
- Stored LangSmith reconciliation rows may be printed as "last reconciled LangSmith cost" without resolving FR-010. The report must label them as stored rows, not as a live query, until FR-010 is answered.
- This milestone does not upload a dataset until FR-011 is answered. Local fixtures are enough for the offline acceptance tests.
