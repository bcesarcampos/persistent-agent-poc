# Feature Specification: Project scaffold and CI

**Feature Branch**: `001-scaffold`

**Created**: 2026-12-14

**Status**: Implemented (as-built retro-spec)

**Input**: PR1, merged as pull request #2 at `0168d70`. Project scaffold and CI. No agent and no model call.

## Dependencies

None. This is the base milestone. `specs/002-agent-core` depends on it.

## User Scenarios & Testing *(mandatory)*

### User Story 1 - A reviewer can install and test the empty package (Priority: P1)

A reviewer clones the repository, installs the pinned toolchain, and runs lint and tests without an API key or a network call to a model.

**Why this priority**: Later milestones build on a CI-green, secret-free tree.

**Independent Test**: `uv sync --frozen`, `uv run ruff check .`, and `uv run pytest` succeed with no `.env`.

**Acceptance Scenarios**:

1. **Given** a clean checkout, **When** the reviewer runs the README install and test commands, **Then** ruff and pytest pass.
2. **Given** the scaffold tests, **When** they import `poc_agent`, **Then** they do not load a network client.

### User Story 2 - Secrets and local databases stay untracked (Priority: P2)

`.env.example` has names only. `.env`, `data/`, and SQLite checkpoint files are gitignored. CI scans full history with gitleaks and has `contents: read`.

**Why this priority**: The constitution forbids secrets in the repository.

**Independent Test**: `tests/test_smoke.py` checks ignore rules, toolchain pins, and the CI workflow text.

**Acceptance Scenarios**:

1. **Given** `.env.example`, **When** a reviewer reads it, **Then** API key values are empty.
2. **Given** the CI workflow, **When** gitleaks runs, **Then** it uses the CLI against full history and does not call the GitHub pulls API.

### Edge Cases

- Importing the package must not construct an agent.
- CI must not receive API keys.

## Requirements *(mandatory)*

### Functional Requirements

- **FR-001**: The repository contains a Python 3.11 package `poc_agent` version `0.1.0`, built with hatchling `1.33.0` and locked with uv `0.13.15`.
- **FR-002**: CI runs ruff, pytest, and gitleaks on pull requests. Actions are pinned by commit SHA. Permissions are `contents: read`. `persist-credentials` is false.
- **FR-003**: Tests do not call a model or the network.
- **FR-004**: `.env.example` lists names and non-secret defaults only.
- **FR-005**: Placeholder docs exist for evals, scripts, skills, instructions, and `docs/decision-report.md`. They do not implement those milestones.

### Key Entities

- **Toolchain pin**: uv, hatchling, and GitHub Action SHAs recorded in `pyproject.toml` and `.github/workflows/ci.yml`.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: On main at `0168d70`, `uv run pytest` and `uv run ruff check .` pass with no API keys.
- **SC-002**: `tests/test_smoke.py` covers import isolation, gitignore, toolchain pins, and the read-only CI workflow.

## Out of Scope

- Agent logic, checkpoints, tracing, and the cost guard (`specs/002-agent-core`).
- Scheduling, file memory, and resume-suite tests (`specs/003-scheduling-memory`).
- Evals and the cost report (`specs/004-evals-cost-report`).
- The completed decision report (`specs/005-decision-report`).

## Assumptions

- As-built: this spec describes what merged. It is not a request to recreate the scaffold.
