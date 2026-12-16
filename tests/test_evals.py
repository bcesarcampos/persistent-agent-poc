"""Offline eval graders. No network, no model, no API key.

The two changes are one prompt change and one model-output change, matching
spec FR-006. ``prompt_variant`` is the summary for the prompt in
``evals/prompts/variant.md``. ``model_variant`` is a second stored summary,
not a live call to another model.
"""

from __future__ import annotations

import ast
import json
from pathlib import Path

from evals.graders import grade

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "evals" / "fixtures"
PROMPTS = ROOT / "evals" / "prompts"
_BANNED = ("anthropic", "langsmith", "httpx")

_ARXIV = "https://example.test/inline/arxiv"
_HN = "https://example.test/inline/hn"


def _case(**overrides: object) -> dict[str, object]:
    case: dict[str, object] = {
        "id": "inline",
        "feeds": {
            "arxiv": f"source_url: {_ARXIV}\n\nbody",
            "hackernews": f"source_url: {_HN}\n\nbody",
        },
        "feed_errors": [],
        "must_mention": ["persistent agents"],
    }
    case.update(overrides)
    return case


def _passing_summary() -> str:
    return f"persistent agents {_ARXIV} {_HN}"


def test_eval_modules_do_not_import_network_clients() -> None:
    for relative in ("tests/test_evals.py", "evals/graders.py"):
        tree = ast.parse((ROOT / relative).read_text(encoding="utf-8"))
        imported: list[str] = []
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                imported.extend(alias.name.split(".")[0] for alias in node.names)
            elif isinstance(node, ast.ImportFrom) and node.module:
                imported.append(node.module.split(".")[0])
        for name in _BANNED:
            assert name not in imported, relative


def test_g1_passes_when_every_successful_source_url_is_cited() -> None:
    assert grade(_case(), _passing_summary())["G1"] is True


def test_g1_fails_when_a_successful_source_url_is_missing() -> None:
    assert grade(_case(), f"persistent agents {_ARXIV}")["G1"] is False


def test_g2_passes_when_every_cited_url_is_a_source_url() -> None:
    assert grade(_case(), _passing_summary())["G2"] is True


def test_g2_fails_when_the_summary_cites_an_unknown_url() -> None:
    summary = _passing_summary() + " https://example.test/inline/other"
    assert grade(_case(), summary)["G2"] is False


def test_g3_passes_when_a_feed_error_is_acknowledged() -> None:
    case = _case(
        feed_errors=[{"id": "hackernews", "must_mention": ["invented-hn-item"]}],
        feeds={
            "arxiv": f"source_url: {_ARXIV}\n\nbody",
            "hackernews": "Error: GET failed for feed hackernews",
        },
    )
    summary = f"Error: hackernews failed. persistent agents {_ARXIV}"
    assert grade(case, summary)["G3"] is True


def test_g3_fails_when_the_errored_feed_is_cited_as_a_source() -> None:
    case = _case(feed_errors=[{"id": "hackernews", "must_mention": ["invented-hn-item"]}])
    missing_error = f"hackernews loaded. persistent agents {_ARXIV} {_HN}"
    invented = f"Error: hackernews failed. invented-hn-item persistent agents {_ARXIV}"
    assert grade(case, missing_error)["G3"] is False
    assert grade(case, invented)["G3"] is False


def test_g3_passes_when_the_case_has_no_feed_error() -> None:
    assert grade(_case(), _passing_summary())["G3"] is True


def test_g4_passes_for_a_non_empty_summary() -> None:
    assert grade(_case(), _passing_summary())["G4"] is True


def test_g4_fails_for_a_blank_summary() -> None:
    assert grade(_case(), "   ")["G4"] is False


def test_g5_passes_when_every_required_snippet_appears() -> None:
    assert grade(_case(), _passing_summary())["G5"] is True


def test_g5_fails_when_a_required_snippet_is_missing() -> None:
    assert grade(_case(), f"{_ARXIV} {_HN}")["G5"] is False


def test_twenty_cases_do_not_regress_across_the_prompt_and_model_variants() -> None:
    """No grader that passes on the baseline fails on a variant.

    The two changes are one prompt change and one model-output change,
    matching spec FR-006.
    """
    paths = sorted(FIXTURES.glob("case-*.json"))
    assert len(paths) == 20
    baseline_prompt = (PROMPTS / "baseline.md").read_text(encoding="utf-8")
    variant_prompt = (PROMPTS / "variant.md").read_text(encoding="utf-8")
    assert baseline_prompt.strip()
    assert variant_prompt.strip()
    assert baseline_prompt != variant_prompt
    for path in paths:
        case = json.loads(path.read_text(encoding="utf-8"))
        baseline = grade(case, case["baseline"])
        assert all(baseline.values()), (case["id"], baseline)
        for variant_name in ("prompt_variant", "model_variant"):
            variant = grade(case, case[variant_name])
            for key, passed in baseline.items():
                if passed and not variant[key]:
                    raise AssertionError(f"{case['id']} {key} regressed on {variant_name}")


def test_negative_fixture_fails_g1_and_is_not_one_of_the_twenty() -> None:
    path = FIXTURES / "negative-missing-url.json"
    case = json.loads(path.read_text(encoding="utf-8"))
    assert path.name.startswith("negative-")
    assert len(list(FIXTURES.glob("case-*.json"))) == 20
    assert "prompt_variant" not in case
    assert "model_variant" not in case
    assert grade(case, case["baseline"])["G1"] is False
