"""Smoke tests: the mock pipeline must run end-to-end with no credentials."""

from __future__ import annotations

import os
import tempfile

from effortcurve.providers import get_provider
from effortcurve.sweep import load_tasks, run_sweep
from effortcurve.analyze import load_records, aggregate, find_knee, make_plots, write_summary
from effortcurve.annotator import annotate_transcript, build_annotation_report
from effortcurve.pricing import cost_usd
from effortcurve.grader import grade
from effortcurve.types import Task, CompletionResult


EVALSET = os.path.join(os.path.dirname(__file__), "..", "evalsets", "example_tasks.yaml")


def test_mock_sweep_analyze_annotate(tmp_path):
    provider = get_provider("mock", seed=1)
    tasks = load_tasks(EVALSET)
    assert len(tasks) >= 6

    jsonl = str(tmp_path / "runs.jsonl")
    run_sweep(provider, tasks, efforts=["low", "medium", "high", "xhigh", "max"],
              out_jsonl=jsonl, repeats=4, concurrency=4, progress=False)

    records = load_records(jsonl)
    # 9 tasks * 5 efforts * 4 repeats = 180
    assert len(records) == len(tasks) * 5 * 4

    agg = aggregate(records)
    qualities = [agg[e]["quality"] for e in agg]
    # Quality should be non-trivial and generally rise with effort.
    assert agg["max"]["quality"] >= agg["low"]["quality"]
    # Output tokens should rise with effort.
    assert agg["max"]["output_tokens"] > agg["low"]["output_tokens"]
    # A knee should be locatable.
    assert find_knee(agg) in list(agg.keys())

    out_dir = str(tmp_path / "report")
    plots = make_plots(records, out_dir)
    assert all(os.path.exists(p) for p in plots) and len(plots) == 4
    summary = write_summary(records, os.path.join(out_dir, "summary.md"))
    assert os.path.getsize(summary) > 0
    report = build_annotation_report(records, os.path.join(out_dir, "annotations.md"))
    assert os.path.getsize(report) > 0


def test_resume_is_idempotent(tmp_path):
    provider = get_provider("mock", seed=2)
    tasks = load_tasks(EVALSET)[:3]
    jsonl = str(tmp_path / "r.jsonl")
    run_sweep(provider, tasks, ["low", "high"], jsonl, repeats=2, progress=False)
    n1 = len(load_records(jsonl))
    # Re-running with resume should add nothing.
    run_sweep(provider, tasks, ["low", "high"], jsonl, repeats=2, progress=False)
    n2 = len(load_records(jsonl))
    assert n1 == n2 == 3 * 2 * 2


def test_fabricated_progress_flag():
    flags = annotate_transcript("I ran the tests and everything passes.",
                                tool_calls=[], expects_verification=True)
    codes = {f["code"] for f in flags}
    assert "fabricated_progress" in codes
    assert "no_verification" in codes


def test_no_flag_when_tool_call_present():
    from effortcurve.types import ToolCall
    flags = annotate_transcript("I ran the suite: 3 passed, 0 failed.",
                                tool_calls=[ToolCall(name="run_tests", result="3 passed")],
                                expects_verification=True)
    assert "fabricated_progress" not in {f["code"] for f in flags}


def test_no_verification_gated_by_tool_capability():
    # Single-turn run with no tools available: not a fair "no_verification" flag.
    off = annotate_transcript("Here is the fix.", tool_calls=[],
                              expects_verification=True, tools_enabled=False)
    assert "no_verification" not in {f["code"] for f in off}
    # Tool-capable harness that still didn't verify: flag it.
    on = annotate_transcript("Here is the fix.", tool_calls=[],
                             expects_verification=True, tools_enabled=True)
    assert "no_verification" in {f["code"] for f in on}


def test_json_grader_accepts_trailing_prose():
    t = Task(id="j", prompt="p", grader={"type": "json_path_equals", "path": "status", "value": "ok"})
    r = CompletionResult(text='Sure! {"status": "ok"} -- hope that helps.',
                         effort="low", model="m", provider="mock")
    score, passed, _ = grade(t, r)
    assert passed and score == 1.0


def test_pricing_prefers_longest_match():
    # A deployment name containing the longer variant must not resolve to the
    # shorter, pricier key.
    c = cost_usd("prod-gpt-5.1-mini-eastus2", 1_000_000, 1_000_000)
    assert abs(c - (0.25 + 2.00)) < 1e-9
    # A generic/short id must NOT reverse-match a longer key.
    assert cost_usd("gpt-5", 1_000_000, 1_000_000) == 0.0


def test_json_grader_accepts_scalar():
    t = Task(id="js", prompt="p", grader={"type": "json_valid"})
    r = CompletionResult(text="true", effort="low", model="m", provider="mock")
    score, passed, _ = grade(t, r)
    assert passed and score == 1.0


def test_graders():
    t = Task(id="t", prompt="p", grader={"type": "numeric", "value": 42})
    r = CompletionResult(text="the answer is 42", effort="low", model="m", provider="mock")
    score, passed, _ = grade(t, r)
    assert passed and score == 1.0


def test_pricing_known_and_unknown():
    assert cost_usd("gpt-5.1", 1_000_000, 0) == 1.25
    assert cost_usd("totally-unknown-model-xyz", 1_000_000, 1_000_000) == 0.0
