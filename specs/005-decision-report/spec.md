# Feature Specification: Decision report

**Feature Branch**: `005-decision-report`

**Created**: 2026-12-14

**Status**: Draft

**Input**: PR5, due 30 December 2026. Fill `docs/decision-report.md` with evidence for each README success criterion and a go/no-go recommendation on adopting this stack for cto-os. This POC does not change cto-os.

## Dependencies

Depends on `specs/004-evals-cost-report` (eval results and `poc-agent report`) and on `specs/003-scheduling-memory` (90% reuse and 5/5 resume). Those depend on `specs/002-agent-core` and `specs/001-scaffold`.

Do not write the recommendation until 003 and 004 are merged and their tests have run. The placeholder already in `docs/decision-report.md` stays until this implementation PR.

## User Scenarios & Testing *(mandatory)*

### User Story 1 - Each success criterion has evidence (Priority: P1)

On 30 December 2026 the owner opens `docs/decision-report.md` and sees every README success criterion with a result and a pointer to the evidence. The criteria are fixed. The report does not replace them with a softer bar.

**Why this priority**: The POC's point is the evidence, not a new feature.

**Independent Test**: `tests/test_decision_report.py` reads the markdown and checks that each criterion heading or table row is present, that none of the result cells are still `TBD`, and that each row cites a concrete evidence path. The test does not call a model or the network. Until this implementation PR, the placeholder still says TBD, so this test is part of PR5, not of the spec PR.

**Acceptance Scenarios**:

1. **Given** the finished report, **When** a reviewer reads the evidence table, **Then** it has a row for each of: 5/5 resume without repeated paid steps, at least 90% scheduled reuse, no eval regression across 2 prompt or model changes, total spend under US$50, and zero external writes.
2. **Given** those rows, **When** the reviewer follows the evidence, **Then** resume points at `tests/test_resume.py`, reuse points at `tests/test_schedule.py`, evals point at `tests/test_evals.py`, spend points at the ledger report (a quoted `poc-agent report` excerpt), and external writes point at the read-only tool tests (`tests/test_tools.py`, `tests/test_checkpoint.py` offered-tools assertion).
3. **Given** the cost section, **When** the reviewer reads it, **Then** it shows the observed ledger total and the US$50 ceiling, and the total is strictly under 50.

### User Story 2 - A go/no-go recommendation on the stack for cto-os (Priority: P1)

The report gives a go or no-go for each pattern, plus an overall call on whether to adopt the stack for cto-os later. The patterns are checkpoint and resume, scheduled reuse, file memory, offline evals, and cost. An overall `go` requires at least one live run that Bruno approves, and the observed total must be under the US$50 ceiling. The recommendation does not include a patch, a link that writes to cto-os, or an edit outside this repository.

**Why this priority**: The README says the patterns may later inform cto-os, and that this repository must never touch cto-os.

**Independent Test**: The report contains one `go` or `no-go` line per pattern, one `Overall:` line, and the sentence that this POC did not modify cto-os. `tests/test_decision_report.py` asserts those strings. If the report's overall line is `go`, the same file must state that Bruno approved a live run and that the quoted total is under 50. A repo search in that test asserts this pull request's diff does not add a cto-os path or dependency.

**Acceptance Scenarios**:

1. **Given** mixed pattern results, **When** the owner reads the decision, **Then** each pattern has its own `go` or `no-go` and there is a separate overall call.
2. **Given** no live run Bruno has approved, or a total that is not under US$50, **When** the overall line is written, **Then** it is `no-go`.
3. **Given** the repository after the PR, **When** a reviewer looks for cto-os edits, **Then** there are none.
4. **Given** the report's follow-ups, **When** they mention cto-os, **Then** they are notes for a later, separate effort, not tasks performed here.

### Edge Cases

- If a criterion failed, the result cell says `fail` and includes the count (for example `4/5` or `8/10`). The report must not leave the cell blank to soften a miss.
- If the ledger total is 0 because no live call was made, the spend row says the observed total is 0 and that 0 is under 50. The overall recommendation is still `no-go` until Bruno approves a live run.
- A pattern may be `go` while the overall call is `no-go`, and the reverse is not allowed for the overall line when the live-run or ceiling condition fails.
- The report must not paste API keys, `.env` values, or raw request headers.
- The due date is 30 December 2026. The report states that date and the git revision it describes.

## Requirements *(mandatory)*

### Functional Requirements

- **FR-001**: Replace the placeholder in `docs/decision-report.md`. Keep the question and the pattern list. Fill the evidence table. Remove `TBD` from result cells.
- **FR-002**: The five evidence rows are exactly the README success criteria: resume 5/5 without redoing paid steps; scheduled reuse at least 90% of test triggers; no eval regression across 2 prompt or model changes; total spend under US$50; zero external writes.
- **FR-003**: Each row names the test file or report excerpt that supports it and the measured result.
- **FR-004**: The cost section lists the observed total and the ceiling of 50. The observed total is the ledger total from `poc-agent report` at the time of the report, quoted as text. The SQLite file is not committed.
- **FR-005**: The decision is a go/no-go on adopting the stack for cto-os later. It is not an implementation in cto-os.
- **FR-006**: Mixed results produce a go or no-go for each pattern, plus an overall call. The patterns are checkpoint and resume, scheduled reuse, file memory, offline evals, and cost.
- **FR-007**: An overall `go` requires at least one live run that Bruno approves, and the observed total must be under the US$50 ceiling. Offline evidence alone, including a ledger total of zero, is not an overall `go`.
- **FR-008**: The report author does not start a live model call. A live run happens only when Bruno approves it, uses the cost guard and Haiku 5.5, counts toward the US$50 total, and is not part of CI. Without that approved run, the overall call is `no-go`.
- **FR-009**: The report records the commit it describes and the date 30 December 2026.
- **FR-010**: A test asserts the five evidence rows, a go or no-go for each pattern, an overall go or no-go, the absence of `TBD` in the evidence table, and that the diff adds no cto-os project path. If the overall line is `go`, the test also requires the report to name Bruno's approved live run and a total under 50.

### Key Entities

- **Evidence row**: criterion, target, result (`pass` or `fail` plus the measurement), evidence pointer.
- **Pattern call**: `go` or `no-go` for one of the five patterns.
- **Overall call**: `go` or `no-go` for the stack. `go` is allowed only after a Bruno-approved live run and only when total spend is under US$50.
- **Observed spend**: decimal USD from the ledger, not a guess.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: The evidence table has 5 filled rows and zero `TBD` result cells.
- **SC-002**: The report has five pattern calls and one overall call. An overall `go` appears only together with a Bruno-approved live run and a total under US$50.
- **SC-003**: The implementation PR does not modify cto-os and does not add a dependency on it.
- **SC-004**: `tests/test_decision_report.py` passes offline.

## Out of Scope

- Implementing scheduler, memory, evals, or the report command (those are 003 and 004).
- Any edit to the owner's cto-os repository, issue tracker, or deployment.
- A new channel, a second user, or an external write.
- Merging the pull request (the owner merges).
- Raising the cost ceiling or calling a model other than Haiku 5.5.
- Treating this spec PR as the decision. This spec PR does not fill the report.

## Assumptions

- "The stack" means Deep Agents, the LangGraph SQLite checkpointer, the local cost guard and ledger, file memory under `data/`, the cron-style tick, and the offline evals. It does not mean a hosted product.
- An overall `go` means Bruno may carry the stack into cto-os in later work that is not this POC. It is not permission for this repository to write to cto-os. A per-pattern `go` does not by itself authorize that later work; the overall call does.
- The spend row can still say the observed total is under 50 when the total is 0. That row is not the overall call. Overall `go` still needs Bruno's approved live run.
