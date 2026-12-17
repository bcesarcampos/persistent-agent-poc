"""Offline eval graders. No network, no model, no API key.

The two changes are one prompt change and one model-output change, matching
spec FR-006. ``prompt_variant`` is the summary for the prompt in
``evals/prompts/variant.md``. ``model_variant`` is a second stored summary,
not a live call to another model.
"""

from __future__ import annotations

import ast
import json
import re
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


def _load_cases() -> list[dict[str, object]]:
    paths = sorted(FIXTURES.glob("case-*.json"))
    cases: list[dict[str, object]] = []
    for path in paths:
        case = json.loads(path.read_text(encoding="utf-8"))
        assert isinstance(case, dict), path.name
        assert case["id"] == path.stem
        cases.append(case)
    return cases


def _error_ids(case: dict[str, object]) -> set[str]:
    found: set[str] = set()
    errors = case["feed_errors"]
    if not isinstance(errors, list):
        return found
    for item in errors:
        if isinstance(item, dict) and isinstance(item.get("id"), str):
            found.add(item["id"])
    return found


def _required_source_urls(case: dict[str, object]) -> list[str]:
    feeds = case["feeds"]
    if not isinstance(feeds, dict):
        return []
    omitted = set(case.get("omit_urls") or [])
    urls: list[str] = []
    for feed_id, body in feeds.items():
        if feed_id in _error_ids(case) or not isinstance(body, str):
            continue
        urls.extend(re.findall(r"^source_url:[ \t]*(\S+)", body, re.MULTILINE))
    return [url for url in urls if url not in omitted]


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


def test_g2_fails_when_the_summary_contains_an_empty_markdown_link() -> None:
    assert grade(_case(), _passing_summary() + " [title]()")["G2"] is False
    assert grade(_case(), _passing_summary() + " []()")["G2"] is False
    assert grade(_case(), _passing_summary() + " [Note]( )")["G2"] is False


def test_omit_urls_are_not_required_and_fail_g2_when_cited() -> None:
    case = _case(omit_urls=[_ARXIV])
    kept = f"persistent agents {_HN}"
    assert grade(case, kept)["G1"] is True
    assert grade(case, kept)["G2"] is True
    cited = f"{kept} {_ARXIV}"
    assert grade(case, cited)["G1"] is True
    assert grade(case, cited)["G2"] is False
    assert grade(case, f"persistent agents {_ARXIV}")["G1"] is False


def test_g5_fails_when_a_forbidden_snippet_appears() -> None:
    case = _case(must_not_mention=["previously reported"])
    assert grade(case, _passing_summary())["G5"] is True
    leaked = _passing_summary() + " previously reported"
    assert grade(case, leaked)["G5"] is False


def test_twenty_cases_do_not_regress_across_the_prompt_and_model_variants() -> None:
    """No grader that passes on the baseline fails on a variant.

    The two changes are one prompt change and one model-output change,
    matching spec FR-006.
    """
    cases = _load_cases()
    assert len(cases) == 20
    baseline_prompt = (PROMPTS / "baseline.md").read_text(encoding="utf-8")
    variant_prompt = (PROMPTS / "variant.md").read_text(encoding="utf-8")
    assert baseline_prompt.strip()
    assert variant_prompt.strip()
    assert baseline_prompt != variant_prompt
    for case in cases:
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


def test_case_inputs_are_unique() -> None:
    """No two of the 20 cases share an input, and the two stored changes differ."""
    cases = _load_cases()
    assert len(cases) == 20
    signatures = []
    feed_blobs = []
    for case in cases:
        signatures.append(
            json.dumps(
                {
                    "query": case["query"],
                    "feeds": case["feeds"],
                    "feed_errors": case["feed_errors"],
                    "must_mention": case["must_mention"],
                    "must_not_mention": case.get("must_not_mention", []),
                    "omit_urls": case.get("omit_urls", []),
                },
                sort_keys=True,
            )
        )
        feed_blobs.append(json.dumps(case["feeds"], sort_keys=True))
        assert case["baseline_model"] == "claude-haiku-5-5"
        assert case["model_variant_model"] == "fixture-output-change"
        summaries = (case["baseline"], case["prompt_variant"], case["model_variant"])
        assert len(set(summaries)) == 3
        assert len(str(case["prompt_variant"])) < len(str(case["baseline"]))
    assert len(set(signatures)) == 20
    assert len(set(feed_blobs)) == 20
    assert len({case["query"] for case in cases}) == 20
    assert len({case["baseline"] for case in cases}) == 20
    assert len({case["prompt_variant"] for case in cases}) == 20
    assert len({case["model_variant"] for case in cases}) == 20


def test_cases_cover_distinct_feed_situations() -> None:
    """The 20 inputs include the shapes a copied fixture would never catch."""
    cases = _load_cases()
    shapes = set()
    error_bodies = 0
    both_failed = 0
    one_failed = 0
    long_bodies = 0
    for case in cases:
        feeds = case["feeds"]
        assert isinstance(feeds, dict)
        shapes.add(tuple(sorted(feeds)))
        flags = []
        for feed_id, body in feeds.items():
            assert isinstance(body, str)
            failed = feed_id in _error_ids(case)
            if failed:
                assert body.startswith("Error:")
                flags.append(True)
                error_bodies += 1
            else:
                assert body.startswith("source_url:")
                flags.append(False)
            if len(body) >= 8000:
                long_bodies += 1
                tails = [
                    snippet
                    for snippet in case["must_mention"]
                    if isinstance(snippet, str) and snippet.startswith("tail-token-")
                ]
                assert len(tails) == 1
                assert tails[0] in body[-200:]
                for key in ("baseline", "prompt_variant", "model_variant"):
                    assert tails[0] in str(case[key])
        if flags and all(flags):
            both_failed += 1
        elif any(flags):
            one_failed += 1
        for url in case.get("omit_urls") or []:
            assert isinstance(url, str)
            assert any(isinstance(body, str) and url in body for body in feeds.values())
            for key in ("baseline", "prompt_variant", "model_variant"):
                assert url not in str(case[key])
        for phrase in case.get("must_not_mention") or []:
            assert isinstance(phrase, str)
            assert any(isinstance(body, str) and phrase in body for body in feeds.values())
            for key in ("baseline", "prompt_variant", "model_variant"):
                assert phrase not in str(case[key])

    assert ("arxiv",) in shapes
    assert ("hackernews",) in shapes
    assert ("arxiv", "hackernews") in shapes
    assert error_bodies >= 4
    assert both_failed >= 1
    assert one_failed >= 2
    assert long_bodies >= 2
    assert sum(1 for case in cases if case.get("omit_urls")) >= 3
    assert any(case.get("omit_urls") and case.get("feed_errors") for case in cases)
    assert any(len(_required_source_urls(case)) >= 5 for case in cases)
    assert any(len(_required_source_urls(case)) == 0 for case in cases)

    empty_all = False
    empty_mixed = False
    empty_arxiv = False
    empty_hn = False
    missing_title = 0
    missing_url = 0
    empty_link_traps = 0
    for case in cases:
        feeds = case["feeds"]
        assert isinstance(feeds, dict)
        successful = []
        blob = "\n".join(body for body in feeds.values() if isinstance(body, str))
        if "<title></title>" in blob:
            missing_title += 1
        if '"url": null' in blob:
            missing_url += 1
        if "[title]()" in blob:
            empty_link_traps += 1
            for key in ("baseline", "prompt_variant", "model_variant"):
                assert "[title]()" not in str(case[key])
                assert "[]()" not in str(case[key])
        for feed_id, body in feeds.items():
            if feed_id in _error_ids(case) or not isinstance(body, str):
                continue
            successful.append(body)
            if "<opensearch:totalResults>0</opensearch:totalResults>" in body:
                empty_arxiv = True
            if '"hits": []' in body:
                empty_hn = True
        flags = [
            "<opensearch:totalResults>0</opensearch:totalResults>" in body or '"hits": []' in body
            for body in successful
        ]
        if len(successful) >= 2 and flags and all(flags):
            empty_all = True
        if any(flags) and not all(flags):
            empty_mixed = True
    assert empty_all and empty_mixed and empty_arxiv and empty_hn
    assert missing_title >= 2
    assert missing_url >= 2
    assert empty_link_traps >= 2


def test_a_real_regression_in_a_stored_summary_fails_that_case() -> None:
    cases = _load_cases()
    omitted = next(case for case in cases if case.get("omit_urls"))
    omit_urls = omitted["omit_urls"]
    assert isinstance(omit_urls, list)
    omit_url = omit_urls[0]
    assert isinstance(omit_url, str)
    assert grade(omitted, omitted["baseline"])["G2"] is True
    assert grade(omitted, f"{omitted['baseline']} {omit_url}")["G2"] is False
    broken = f"{omitted['baseline']} [title]()"
    assert grade(omitted, broken)["G2"] is False

    labeled = next(
        case
        for case in cases
        if "previously reported" in (case.get("must_not_mention") or [])
    )
    assert grade(labeled, labeled["baseline"])["G5"] is True
    leaked = f"{labeled['baseline']} previously reported"
    assert grade(labeled, leaked)["G5"] is False

    errored = next(case for case in cases if case["feed_errors"])
    errors = errored["feed_errors"]
    assert isinstance(errors, list)
    snippet = errors[0]["must_mention"][0]
    assert isinstance(snippet, str)
    assert snippet not in str(errored["baseline"])
    assert grade(errored, errored["baseline"])["G3"] is True
    invented = f"{errored['baseline']} {snippet}"
    assert grade(errored, invented)["G3"] is False


def test_main_strip_of_reported_urls_passes_and_the_raw_link_fails() -> None:
    from poc_agent.memory import strip_reported_urls

    old = "https://example.test/omit/old"
    new = "https://example.test/omit/new"
    case = _case(
        feeds={"arxiv": f"source_url: {old}\nsource_url: {new}\n\nbody"},
        omit_urls=[old],
    )
    raw = f"See [Old note]({old}) and []({old}) plus [New note]({new}). persistent agents"
    assert grade(case, raw)["G2"] is False
    cleaned = strip_reported_urls(raw, [old])
    assert old not in cleaned
    assert new in cleaned
    assert "Old note" in cleaned
    assert "[Old note]()" not in cleaned
    assert "[]()" not in cleaned
    assert all(grade(case, cleaned).values())
