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

The report ends with a recommendation on whether the owner should adopt this stack (Deep Agents, LangGraph SQLite checkpointer, the local guard, file memory, offline evals) when later work happens in cto-os. The recommendation does not include a patch, a link that writes to cto-os, or an edit outside this repository.

**Why this priority**: The README says the patterns may later inform cto-os, and that this repository must never touch cto-os.

**Independent Test**: The report contains the literal recommendation `go` or `no-go`, a short reason tied to the five rows, and the sentence that this POC did not modify cto-os. `tests/test_decision_report.py` asserts those strings. A repo search in that test asserts this pull request's diff does not add a cto-os path or dependency.

**Acceptance Scenarios**:

1. **Given** the finished report, **When** the owner reads the decision, **Then** it is `go` or `no-go` and it names the stack being judged.
2. **Given** the repository after the PR, **When** a reviewer looks for cto-os edits, **Then** there are none.
3. **Given** the report's follow-ups, **When** they mention cto-os, **Then** they are notes for a later, separate effort, not tasks performed here.

### Edge Cases

- If a criterion failed, the result cell says `fail` and includes the count (for example `4/5` or `8/10`). The report must not leave the cell blank to soften a miss.
- If the ledger total is 0 because no live call was made, the spend row says the observed total is 0 and that 0 is under 50. It also says whether any live call happened.
- The report must not paste API keys, `.env` values, or raw request headers.
- The due date is 30 December 2026. The report states that date and the git revision it describes.

## Requirements *(mandatory)*

### Functional Requirements

- **FR-001**: Replace the placeholder in `docs/decision-report.md`. Keep the question and the pattern list. Fill the evidence table. Remove `TBD` from result cells.
- **FR-002**: The five evidence rows are exactly the README success criteria: resume 5/5 without redoing paid steps; scheduled reuse at least 90% of test triggers; no eval regression across 2 prompt or model changes; total spend under US$50; zero external writes.
- **FR-003**: Each row names the test file or report excerpt that supports it and the measured result.
- **FR-004**: The cost section lists the observed total and the ceiling of 50. The observed total is the ledger total from `poc-agent report` at the time of the report, quoted as text. The SQLite file is not committed.
- **FR-005**: The decision is a go/no-go recommendation on adopting the stack for cto-os later. It is not an implementation in cto-os.
- **FR-006**: If some criteria pass and some fail, the recommendation shape is [NEEDS CLARIFICATION: a single no-go, or a per-pattern go/no-go that can adopt checkpointing while rejecting another pattern?]
- **FR-007**: Whether `go` requires at least one owner-approved live run is [NEEDS CLARIFICATION: offline evidence plus a ledger total under US$50, including a total of zero, meets the written spend criterion. The owner may still require a live sample before a go.]
- **FR-008**: No new live model call is made solely to decorate the report. If the owner wants a live sample, that run is approved by the owner, uses the cost guard and Haiku 5.5, and is not part of CI.
- **FR-009**: The report records the commit it describes and the date 30 December 2026.
- **FR-010**: A test asserts the five rows, a `go` or `no-go` line, the absence of `TBD` in the evidence table, and that the diff adds no cto-os project path.

### Key Entities

- **Evidence row**: criterion, target, result (`pass` or `fail` plus the measurement), evidence pointer.
- **Recommendation**: `go` or `no-go`, the stack it applies to, and the limits (read-only, US$50, Haiku 5.5, one user).
- **Observed spend**: decimal USD from the ledger, not a guess.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: The evidence table has 5 filled rows and zero `TBD` result cells.
- **SC-002**: The recommendation line is `go` or `no-go`.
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
- A `go` means the owner may carry those patterns into cto-os in later work that is not this POC. It is not permission for this repository to write to cto-os.
- Until FR-006 is answered, the implementation PR still includes one recommendation line. If the owner has not answered, the report uses a single `no-go` when any criterion fails and a single `go` only when all five pass, and it repeats FR-006 as an open note so a per-pattern split is not invented as the decision. That holding rule is also written in the plan.
- Until FR-007 is answered, a zero ledger does not by itself block filling the spend row (the row can say pass on "under US$50" and "no live call recorded"). It must not be written as `go` if the owner has said a live sample is required. If the owner has not said, the recommendation follows the holding rule in the previous assumption and the report states that no live call was recorded.
