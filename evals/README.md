# Evals

The eval dataset is the JSON files in `evals/fixtures/` only. There are 20 cases (`case-01.json` through `case-20.json`) plus `negative-missing-url.json`, which is not one of the 20. Each case stores the feed texts and three hand-written summaries: a baseline, one prompt-change variant, and one model-output variant. The prompt texts are `evals/prompts/baseline.md` and `evals/prompts/variant.md`. They are not wired to a live model.

Nothing in this directory is uploaded to LangSmith. This milestone does not add an upload command, a dataset sync, or a GitHub Actions `schedule:`.

`tests/test_evals.py` loads the fixtures and runs the graders in `evals/graders.py`. The graders are string and URL checks. They do not call a model or the network. The two changes in the no-regression check are one prompt change and one model-output change. A grader that passes on the baseline must still pass on both variants. The negative fixture drops a required source URL and fails G1.

A live model eval is not part of pytest and not part of CI. It still needs Bruno's approval, uses the cost guard, and is a normal `poc-agent run` on `claude-haiku-5-5`. Do not add another model id to run it.
