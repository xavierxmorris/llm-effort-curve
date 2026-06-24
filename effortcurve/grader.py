"""Graders: turn a model response into a score in [0, 1] + pass/fail.

Pick the cheapest grader you can trust (Part A): programmatic checks first,
LLM-as-judge only when output is open-ended. Each grader returns
``(score, passed, detail)``.

Grader specs (the ``grader`` field on a Task):
    {"type": "always_pass"}
    {"type": "exact",   "value": "Paris", "ignore_case": true}
    {"type": "contains","value": "Paris", "ignore_case": true}
    {"type": "contains_any", "values": ["Paris", "paris, france"]}
    {"type": "regex",   "pattern": "\\b42\\b"}
    {"type": "numeric", "value": 42, "tolerance": 0.01}
    {"type": "json_valid"}
    {"type": "json_path_equals", "path": "status", "value": "ok"}
    {"type": "llm_judge", "rubric": "...", "provider": "openai", "model": "gpt-5.1"}
"""

from __future__ import annotations

import json
import re
from typing import Any, Optional

from .types import CompletionResult, Task


def grade(task: Task, result: CompletionResult, judge=None) -> tuple[float, bool, str]:
    """Grade `result.text` against `task.grader`. `judge` is an optional
    Provider used only by the llm_judge grader."""
    if result.error:
        return 0.0, False, f"error:{result.error[:80]}"
    spec = task.grader or {"type": "always_pass"}
    gtype = spec.get("type", "always_pass")
    text = result.text or ""

    fn = _GRADERS.get(gtype)
    if fn is None:
        return 0.0, False, f"unknown_grader:{gtype}"
    if gtype == "llm_judge":
        return fn(task, text, spec, judge)
    return fn(task, text, spec)


# -- individual graders ------------------------------------------------------
def _always_pass(task, text, spec):
    return 1.0, True, "always_pass"


def _exact(task, text, spec):
    expected = str(spec.get("value", ""))
    a, b = text.strip(), expected.strip()
    if spec.get("ignore_case"):
        a, b = a.lower(), b.lower()
    ok = a == b
    return (1.0 if ok else 0.0), ok, f"exact{'==' if ok else '!='}"


def _contains(task, text, spec):
    needle = str(spec.get("value", ""))
    hay = text
    if spec.get("ignore_case", True):
        needle, hay = needle.lower(), hay.lower()
    ok = needle in hay
    return (1.0 if ok else 0.0), ok, "contains" if ok else "missing"


def _contains_any(task, text, spec):
    values = spec.get("values", [])
    hay = text.lower() if spec.get("ignore_case", True) else text
    for v in values:
        nv = v.lower() if spec.get("ignore_case", True) else v
        if str(nv) in hay:
            return 1.0, True, f"matched:{v!r}"
    return 0.0, False, "none_matched"


def _regex(task, text, spec):
    flags = re.IGNORECASE if spec.get("ignore_case", True) else 0
    ok = re.search(spec.get("pattern", ""), text, flags) is not None
    return (1.0 if ok else 0.0), ok, "regex" if ok else "no_match"


def _numeric(task, text, spec):
    target = float(spec.get("value"))
    tol = float(spec.get("tolerance", 0.0))
    nums = re.findall(r"-?\d+(?:\.\d+)?", text.replace(",", ""))
    for n in nums:
        if abs(float(n) - target) <= tol:
            return 1.0, True, f"numeric~={n}"
    return 0.0, False, f"no_number_within_{tol}_of_{target}"


def _json_valid(task, text, spec):
    try:
        _first_json_value(text)
        return 1.0, True, "valid_json"
    except Exception as exc:
        return 0.0, False, f"invalid_json:{exc}"  # noqa


def _json_path_equals(task, text, spec):
    try:
        obj = _first_json_value(text)
    except Exception as exc:
        return 0.0, False, f"invalid_json:{exc}"  # noqa
    cur: Any = obj
    for key in str(spec.get("path", "")).split("."):
        if isinstance(cur, dict) and key in cur:
            cur = cur[key]
        else:
            return 0.0, False, f"path_missing:{spec.get('path')}"
    ok = str(cur) == str(spec.get("value"))
    return (1.0 if ok else 0.0), ok, f"path={cur!r}"


def _llm_judge(task, text, spec, judge):
    if judge is None:
        return 0.0, False, "no_judge_provider"
    rubric = spec.get("rubric", "Rate correctness from 0 to 1.")
    prompt = (
        "You are a strict grader. Given the TASK, the REFERENCE (if any), and the "
        "RESPONSE, return ONLY a JSON object: {\"score\": <0..1>, \"reason\": \"...\"}.\n\n"
        f"RUBRIC:\n{rubric}\n\nTASK:\n{task.prompt}\n\n"
        f"REFERENCE:\n{task.reference or '(none)'}\n\nRESPONSE:\n{text}\n"
    )
    jtask = Task(id=f"judge::{task.id}", prompt=prompt, grader={"type": "always_pass"})
    out = judge.complete(jtask, effort=spec.get("effort", "low"),
                         max_tokens=int(spec.get("max_tokens", 512)))
    try:
        obj = _first_json_value(out.text)
        score = max(0.0, min(1.0, float(obj.get("score", 0.0))))
        return score, score >= float(spec.get("threshold", 0.5)), f"judge={score:.2f}:{obj.get('reason','')[:60]}"
    except Exception as exc:
        return 0.0, False, f"judge_parse_error:{exc}"  # noqa


def _first_json_value(text: str):
    """Return the first complete JSON value in `text`, ignoring trailing prose.

    Tries the whole (de-fenced) string first so bare scalars like ``true``,
    ``42`` or ``"ok"`` are accepted, then scans from each ``{``/``[`` so an
    object/array embedded after prose still parses. Uses raw_decode, which
    tolerates extraneous trailing data. Raises ValueError if none is found.
    """
    text = (text or "").strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*", "", text)
        text = re.sub(r"\s*```\s*$", "", text)
    text = text.strip()
    decoder = json.JSONDecoder()
    # 1) whole-string value (handles scalars and leading objects/arrays).
    try:
        obj, _end = decoder.raw_decode(text)
        return obj
    except json.JSONDecodeError:
        pass
    # 2) first object/array embedded after prose.
    for i, ch in enumerate(text):
        if ch in "{[":
            try:
                obj, _end = decoder.raw_decode(text, i)
                return obj
            except json.JSONDecodeError:
                continue
    raise ValueError("no JSON value found")


_GRADERS = {
    "always_pass": _always_pass,
    "exact": _exact,
    "contains": _contains,
    "contains_any": _contains_any,
    "regex": _regex,
    "numeric": _numeric,
    "json_valid": _json_valid,
    "json_path_equals": _json_path_equals,
    "llm_judge": _llm_judge,
}
