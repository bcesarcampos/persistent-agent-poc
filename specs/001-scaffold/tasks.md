# Tasks: Project scaffold and CI

**Input**: As-built tasks for PR1. All of these merged before this spec PR. Do not redo them.

**Prerequisites**: none

**Tests**: included; they shipped with the scaffold

## Phase 1: Setup

- [x] T001 Add `pyproject.toml`, `uv.lock`, and `src/poc_agent/__init__.py` (`0.1.0`, hatchling `1.33.0`, uv `0.13.15`)
- [x] T002 Add `.gitignore` for `.env`, `data/`, and SQLite databases and sidecars
- [x] T003 Add `.env.example` with names and non-secret defaults only

## Phase 2: CI and smoke tests

- [x] T004 [US1] Add `tests/test_smoke.py` (import isolation, gitignore, pins, CI text)
- [x] T005 [US1] Add `.github/workflows/ci.yml` with ruff, pytest, and gitleaks CLI (full history, no pulls API)
- [x] T006 [US2] Pin `actions/checkout` and `astral-sh/setup-uv` by commit SHA; `permissions: contents: read`

## Phase 3: Placeholders

- [x] T007 Add placeholder `instructions.md`, `docs/decision-report.md`, `evals/README.md`, `scripts/README.md`, and `skills/README.md`
- [x] T008 Document the install and the milestone table in `README.md`

## Dependencies & Execution Order

Completed in PR #2 (`0168d70`) and the scaffold commits it merged. `specs/002-agent-core` started after this.
