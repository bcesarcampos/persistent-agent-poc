# Specs

Spec-driven milestones for the persistent research-watcher POC. GitHub Spec Kit **specify-cli 1.5.0** (tag `v1.5.0`, git `5e688358d1b016b4ea9ff0c06d463e0a526bdecf`) generated `.specify/` and the Cursor skills. This pull request adds specs only. It does not change the agent.

## Install and init

Pinned install, from the Spec Kit installation guide:

```bash
uv tool install specify-cli --from git+https://github.com/github/spec-kit.git@v1.5.0
```

Initialized in this repository with the agent-neutral integration (`none` is the documented shared-scaffolding option; non-interactive runs otherwise default to Copilot):

```bash
specify init --here --force --non-interactive --integration none --script sh --ignore-agent-tools
```

Cursor command prompts were added without turning Cursor into the default and without writing `.cursor/hooks.json`:

```bash
specify integration install cursor-agent --integration-options="--events false"
```

`specify version` reports CLI version 1.5.0. `.specify/init-options.json` records the same version. The default integration remains `none`. Cursor skills live in `.cursor/skills/speckit-*/SKILL.md` and are invoked as `/speckit-specify`, `/speckit-plan`, and the other `speckit-*` skills. Their frontmatter `metadata.version` is `1.5.0`.

## Milestones

| Spec | Status | Depends on | Implementation |
| --- | --- | --- | --- |
| [001-scaffold](001-scaffold/spec.md) | As-built (PR #2, `0168d70`) | none | Merged. Do not re-implement. |
| [002-agent-core](002-agent-core/spec.md) | As-built (PR #4, `3d241ed`) | 001 | Merged. Do not re-implement. |
| [003-scheduling-memory](003-scheduling-memory/spec.md) | Draft | 002 | Later PR3 |
| [004-evals-cost-report](004-evals-cost-report/spec.md) | Draft | 003 (and 002 for the ledger) | Later PR4. Do not start until 003 is merged. |
| [005-decision-report](005-decision-report/spec.md) | Draft | 004 and 003 | Later PR5, due 30 December 2026. Do not start until 004 is merged. |

The constitution is `.specify/memory/constitution.md`.

Bruno's decisions for the draft specs are recorded in those files. The daily schedule is 08:00 America/Sao_Paulo. Already-reported sources are omitted. A failed feed skips the model and retries the next day. The no-regression pair is one prompt change and one model-output change. LangSmith report figures come from one read-only query the operator runs once; CI does not call LangSmith. The eval dataset stays in `evals/fixtures/`. The decision report uses a go or no-go per pattern plus an overall call, and an overall go needs a live run Bruno approves, under US$50.
