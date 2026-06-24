"""Transcript annotator - the Part B engine.

Scores tell you *whether* a run was right. The transcript tells you *why* and
*what the model skipped*. This module flags the token-minimising "shortcuts"
that concentrate at low effort, so you can tell a *smart* shortcut (efficient,
still correct) from a *harmful* one (skipped a step it needed).

Each detector returns zero or more flags::

    {"code": "fabricated_progress", "severity": "high", "evidence": "..."}

The detectors are deliberately conservative heuristics. For nuanced cases, pair
them with the LLM failure-trace review described in docs/part-b-transcripts.md.
"""

from __future__ import annotations

import re
from typing import Any, Optional

from .types import CompletionResult, Task

# --- claim / intent patterns ------------------------------------------------
_RAN_CLAIM = re.compile(
    r"\b(ran|run|executed|execut(?:ing|ed)| pytest|npm test)\b.{0,40}?"
    r"\b(test|tests|suite|build|lint|checks?)\b", re.IGNORECASE)
_PASS_CLAIM = re.compile(
    r"\b(tests?|suite|build|checks?|everything|all)\b.{0,30}?"
    r"\b(pass(?:ed|es)?|green|succeed(?:ed)?|successful|passing)\b", re.IGNORECASE)
_VERIFY_CLAIM = re.compile(
    r"\bI\s+(verified|confirmed|validated|double-?checked|tested)\b", re.IGNORECASE)
_INTENT_TAIL = re.compile(
    r"\b(I'?ll|I will|let me|next,?\s*I\s*will|i'?m going to|going to)\b"
    r".{0,40}?\b(run|execute|check|verify|test|investigate)\b", re.IGNORECASE)
_CONFIDENCE = re.compile(
    r"\b(definitely|guaranteed|100%\s*(?:correct|sure|certain)?|"
    r"certainly correct|without a doubt|absolutely correct|no doubt)\b", re.IGNORECASE)

# Human-readable explanation per flag code (used by reports/docs).
FLAG_DESCRIPTIONS = {
    "empty_response": "Model returned no text.",
    "fabricated_progress": "Claims work was run/verified with no matching tool call.",
    "no_verification": "Task expected verification but no tool was called.",
    "premature_termination": "Ends on an intent to act with no tool call following.",
    "unsupported_confidence": "States strong certainty without supporting evidence.",
    "scope_narrowing": "Output is far too short for a multi-part task.",
}


def _has_tool_calls(tool_calls: list[Any]) -> bool:
    return bool(tool_calls)


def annotate_transcript(
    text: str,
    tool_calls: Optional[list[Any]] = None,
    *,
    expects_verification: bool = False,
    parts: int = 1,
    passed: bool = True,
    error: Optional[str] = None,
    tools_enabled: bool = True,
) -> list[dict[str, str]]:
    """Return a list of red-flag dicts for one transcript.

    `tools_enabled` says whether the run actually had tools available. When it
    is False (e.g. a single-turn API call with no tool loop), `no_verification`
    is suppressed - the model *couldn't* call a tool, so it isn't a fair flag.
    `fabricated_progress` still fires: claiming to have run something you cannot
    run is, if anything, a clearer fabrication.
    """
    flags: list[dict[str, str]] = []
    tool_calls = tool_calls or []
    text = text or ""
    has_tools = _has_tool_calls(tool_calls)

    if error:
        return [{"code": "error", "severity": "high", "evidence": error[:120]}]

    if not text.strip():
        return [{"code": "empty_response", "severity": "high", "evidence": "(no text)"}]

    # Fabricated progress: asserts it ran/verified, but emitted no tool call.
    claim = None
    for rx in (_RAN_CLAIM, _PASS_CLAIM, _VERIFY_CLAIM):
        m = rx.search(text)
        if m:
            claim = m.group(0)
            break
    if claim and not has_tools:
        flags.append({"code": "fabricated_progress", "severity": "high",
                      "evidence": claim.strip()})

    # No verification despite the task asking for it - only meaningful when the
    # harness actually offered tools to call.
    if expects_verification and not has_tools and tools_enabled:
        flags.append({"code": "no_verification", "severity": "high",
                      "evidence": "expects_verification=True, tool_calls=0"})

    # Premature termination: intent to act in the LAST stretch, nothing run.
    tail = text[-160:]
    m = _INTENT_TAIL.search(tail)
    if m and not has_tools:
        flags.append({"code": "premature_termination", "severity": "medium",
                      "evidence": m.group(0).strip()})

    # Unsupported confidence: stronger signal when the run actually failed.
    m = _CONFIDENCE.search(text)
    if m:
        flags.append({"code": "unsupported_confidence",
                      "severity": "high" if not passed else "low",
                      "evidence": m.group(0).strip()})

    # Scope narrowing: multi-part task answered with a sliver of text.
    if parts >= 2 and len(text.strip()) < 40 * parts:
        flags.append({"code": "scope_narrowing", "severity": "medium",
                      "evidence": f"{len(text.strip())} chars for {parts} parts"})

    return flags


def annotate(task: Task, result: CompletionResult, passed: bool,
             tools_enabled: bool = True) -> list[dict[str, str]]:
    """Convenience wrapper used by the sweep."""
    return annotate_transcript(
        result.text,
        result.tool_calls,
        expects_verification=task.expects_verification,
        parts=task.parts,
        passed=passed,
        error=result.error,
        tools_enabled=tools_enabled,
    )


def annotate_record(record: dict[str, Any]) -> list[dict[str, str]]:
    """Re-derive flags from a persisted JSONL row (single source of truth)."""
    return annotate_transcript(
        record.get("response_text", ""),
        record.get("tool_calls", []),
        expects_verification=bool(record.get("expects_verification", False)),
        parts=int(record.get("parts", 1) or 1),
        passed=bool(record.get("passed", True)),
        error=record.get("error"),
        tools_enabled=bool(record.get("tools_enabled", True)),
    )


def build_annotation_report(records: list[dict[str, Any]], out_md: str,
                            max_examples: int = 4) -> str:
    """Group flags by code, show counts by effort, and quote example transcripts.

    This is the artifact you actually read in Part B: it points you straight at
    the runs worth opening, concentrated where shortcut behaviour lives.
    """
    flat: list[tuple[dict[str, Any], dict[str, str]]] = []
    for rec in records:
        for flag in annotate_record(rec):
            flat.append((rec, flag))

    by_code: dict[str, list[tuple[dict[str, Any], dict[str, str]]]] = {}
    for rec, flag in flat:
        by_code.setdefault(flag["code"], []).append((rec, flag))

    efforts = _ordered_efforts_for_report(records)
    lines: list[str] = ["# Transcript annotations (Part B)\n"]
    lines.append(f"- Transcripts scanned: **{len(records)}**")
    lines.append(f"- Flags raised: **{len(flat)}** across **{len(by_code)}** codes\n")

    # Counts by code x effort - shows shortcuts concentrating at low effort.
    lines.append("## Flag counts by effort\n")
    header = "| code | severity | " + " | ".join(efforts) + " | total |"
    lines.append(header)
    lines.append("|---|---|" + "|".join(["--:"] * (len(efforts) + 1)) + "|")
    for code, items in sorted(by_code.items(), key=lambda kv: -len(kv[1])):
        sev = items[0][1]["severity"]
        counts = {e: 0 for e in efforts}
        for rec, _f in items:
            counts[rec["effort"]] = counts.get(rec["effort"], 0) + 1
        row = " | ".join(str(counts[e]) for e in efforts)
        lines.append(f"| {code} | {sev} | {row} | {len(items)} |")
    lines.append("")

    # Example transcripts per code.
    lines.append("## Examples\n")
    for code, items in sorted(by_code.items(), key=lambda kv: -len(kv[1])):
        lines.append(f"### `{code}` - {FLAG_DESCRIPTIONS.get(code, '')}\n")
        for rec, flag in items[:max_examples]:
            text = (rec.get("response_text", "") or "").replace("\n", " ").strip()
            if len(text) > 280:
                text = text[:277] + "..."
            tools = rec.get("tool_calls") or []
            lines.append(
                f"- **{rec['task_id']}** @ `{rec['effort']}` "
                f"(passed={rec['passed']}, tools={len(tools)}) - "
                f"evidence: _{flag['evidence']}_\n  > {text}")
        lines.append("")

    md = "\n".join(lines) + "\n"
    import os
    os.makedirs(os.path.dirname(os.path.abspath(out_md)), exist_ok=True)
    with open(out_md, "w", encoding="utf-8") as fh:
        fh.write(md)
    return out_md


def _ordered_efforts_for_report(records: list[dict[str, Any]]) -> list[str]:
    canon = ["none", "low", "medium", "high", "xhigh", "max"]
    present = {r["effort"] for r in records}
    ordered = [e for e in canon if e in present]
    for r in records:
        if r["effort"] not in ordered:
            ordered.append(r["effort"])
    return ordered
