# Implementation Plan: Project scaffold and CI

**Branch**: `001-scaffold` | **Date**: 2026-12-14 | **Spec**: [spec.md](spec.md)

**Input**: As-built retro-plan for PR1. Already merged. Do not re-implement.

## Summary

PR1 added the package layout, the locked Python toolchain, read-only CI (ruff, pytest, gitleaks), and secret-free configuration names. No agent code shipped.

## Technical Context

**Language/Version**: Python 3.11+

**Primary Dependencies**: none at runtime in PR1 (dev: pytest 9.2.0, ruff 0.17.7)

**Storage**: none (gitignore ready for later SQLite and `data/`)

**Testing**: pytest, no network

**Target Platform**: local Linux and GitHub Actions `ubuntu-latest`

**Project Type**: CLI package scaffold

**Performance Goals**: not applicable

**Constraints**: no secrets, no network in tests, CI `contents: read`, uv 0.13.15 checksum pinned because `setup-uv` v10.4.2 does not bundle that uv release's checksum

**Scale/Scope**: one repository, one user, empty agent

## Constitution Check

*GATE: passed on the merged tree.*

- Read-only: no agent and no outbound call.
- Secrets: `.env.example` names only; gitleaks in CI.
- Offline tests: `tests/test_smoke.py`.
- Cost guard: not in this milestone; no model call exists to guard.
- Haiku-only: no model id is called.
- Delivery: one pull request, owner merged.

## Project Structure

### Documentation (this feature)

```text
specs/001-scaffold/
├── spec.md
├── plan.md
└── tasks.md
```

### Source Code (repository root)

```text
src/poc_agent/__init__.py    # version and import note; no agent
tests/test_smoke.py
pyproject.toml
uv.lock
.github/workflows/ci.yml
.env.example
.gitignore
README.md
instructions.md
docs/decision-report.md      # placeholder
evals/README.md
scripts/README.md
skills/README.md
```

**Structure Decision**: Single Python package under `src/poc_agent`. PR1's `__init__.py` only declares the version. Importing it must not load network libraries.

## Complexity Tracking

No constitution violations. No further work.
