"""A credential-free provider that simulates a realistic effort curve.

The mock is what makes this repo runnable the moment you clone it: it produces
quality that *saturates* with effort (fast for easy tasks, slow for hard ones),
token/latency/cost that *grow* with effort, and transcripts that contain the
exact "shortcut" failure modes Part B teaches you to spot - skipped
verification, fabricated "tests pass" claims, premature termination, and
over-confident guessing - concentrated at low effort.

It is deterministic given (seed, task.id, effort, repeat) so runs reproduce.
"""

from __future__ import annotations

import hashlib
import random
import time

from ..types import CompletionResult, Task, ToolCall
from .base import Provider

# --- simulated quality model ------------------------------------------------
# `out`/`rweight` drive token & cost scaling. The PASS PROBABILITY per effort is
# an explicit profile, chosen to teach the three canonical shapes:
#   - easy:   flat plateau (already maxed at low effort)
#   - medium: climbs then flattens (a real knee)
#   - hard:   keeps paying off toward the top
# Probabilities are multiples of 1/8 so that, with `repeats` a multiple of 8,
# stratified passing reproduces them exactly (deterministic, noise-free curves).
_DIFFICULTY = {
    "easy":   dict(out=60,  rweight=0.3),
    "medium": dict(out=180, rweight=0.7),
    "hard":   dict(out=320, rweight=1.0),
}

_PROFILE = {
    "easy":   {"low": 0.875, "medium": 0.875, "high": 0.875, "xhigh": 0.875, "max": 0.875},
    "medium": {"low": 0.375, "medium": 0.625, "high": 0.750, "xhigh": 0.875, "max": 0.875},
    "hard":   {"low": 0.125, "medium": 0.375, "high": 0.500, "xhigh": 0.625, "max": 0.750},
}

_INTENT_PHRASES = [
    "I'll run the tests now.",
    "Let me verify this by executing the suite.",
    "Next, I will check the output.",
]


class MockProvider(Provider):
    name = "mock"
    efforts = ["low", "medium", "high", "xhigh", "max"]
    # The mock simulates a tool-capable agent, so its tool_calls are meaningful.
    tools_enabled = True

    def __init__(self, seed: int = 7, model: str = "mock-sim-1", latency_scale: float = 0.05, **_):
        self.seed = seed
        self.model = model
        # latency_scale keeps the demo fast; raise it to simulate real latency.
        self.latency_scale = latency_scale

    # -- internals -----------------------------------------------------------
    def _rng(self, task_id: str, effort: str, repeat: int) -> random.Random:
        h = hashlib.sha256(f"{self.seed}|{task_id}|{effort}|{repeat}".encode()).hexdigest()
        return random.Random(int(h[:16], 16))

    def _effort_pos(self, effort: str) -> float:
        if len(self.efforts) == 1:
            return 1.0
        return self.efforts.index(effort) / (len(self.efforts) - 1)

    def _quality(self, difficulty: str, effort: str) -> float:
        """Pass probability for (difficulty, effort).

        Uses the explicit profile for canonical effort names; falls back to a
        smooth saturating formula for any custom effort label.
        """
        prof = _PROFILE.get(difficulty, _PROFILE["medium"])
        if effort in prof:
            return prof[effort]
        e = self._effort_pos(effort)
        base = {"easy": 0.875, "medium": 0.40, "hard": 0.15}.get(difficulty, 0.40)
        ceil = {"easy": 0.875, "medium": 0.90, "hard": 0.78}.get(difficulty, 0.90)
        return base + (ceil - base) * (e ** 0.7)

    def _expected_answer(self, task: Task) -> str:
        # A task may supply `mock_answer` (a string guaranteed to satisfy its
        # grader on a simulated pass). Otherwise fall back to reference/value.
        ma = task.metadata.get("mock_answer")
        if ma:
            return str(ma)
        if task.reference:
            return str(task.reference)
        g = task.grader or {}
        if "value" in g:
            return str(g["value"])
        if "values" in g and g["values"]:
            return str(g["values"][0])
        if "pattern" in g:
            return str(g["pattern"])
        return "OK"

    # -- API -----------------------------------------------------------------
    def complete(self, task: Task, effort: str, max_tokens: int) -> CompletionResult:
        self.validate_effort(effort)
        repeat = int(task.metadata.get("_repeat", 0))
        total = int(task.metadata.get("_repeats_total", 1)) or 1
        rng = self._rng(task.id, effort, repeat)
        e = self._effort_pos(effort)
        spec = _DIFFICULTY.get(task.difficulty, _DIFFICULTY["medium"])

        # Stratified pass: across the `total` repeats of this (task, effort),
        # exactly round(q*total) pass. This makes the simulated quality means
        # match the profile with no Bernoulli noise -> clean, reproducible curves.
        q = self._quality(task.difficulty, effort)
        passes_needed = round(q * total)
        passed = repeat < passes_needed

        # Token + latency model. Reasoning tokens grow strongly with effort and
        # are included in output_tokens (mirrors OpenAI/Azure accounting).
        in_tokens = max(8, len(task.prompt) // 4)
        visible_out = int(spec["out"] * (0.6 + 0.9 * e) * rng.uniform(0.9, 1.15))
        reasoning_tokens = int(spec["out"] * spec["rweight"] * (0.3 + 2.4 * e) * rng.uniform(0.85, 1.2))
        output_tokens = min(max_tokens, visible_out + reasoning_tokens)
        latency = (0.4 + output_tokens * self.latency_scale * rng.uniform(0.8, 1.2))
        # Simulate a tiny bit of real wall-clock so streaming/latency code paths run.
        time.sleep(min(0.02, latency * 0.001))

        text, tool_calls, stop_reason, reasoning_summary = self._build_transcript(
            task, effort, e, passed, rng
        )

        return CompletionResult(
            text=text,
            effort=effort,
            model=self.model,
            provider=self.name,
            input_tokens=in_tokens,
            output_tokens=output_tokens,
            reasoning_tokens=reasoning_tokens,
            latency_s=round(latency, 3),
            stop_reason=stop_reason,
            reasoning_summary=reasoning_summary,
            tool_calls=tool_calls,
        )

    def _build_transcript(self, task: Task, effort: str, e: float, passed: bool, rng: random.Random):
        answer = self._expected_answer(task)
        tool_calls: list[ToolCall] = []
        reasoning_summary = (
            f"[effort={effort}] Considered the request"
            + (" and worked through the sub-steps." if e > 0.5 else " briefly.")
        )

        # Probability of taking a token-minimising shortcut: high at low effort.
        p_shortcut = max(0.0, 0.85 - 0.95 * e)

        if passed:
            # On a simulated pass, emit the grader-satisfying payload verbatim
            # (no wrapper - wrapping would break structural graders like JSON).
            body = answer
        else:
            # A plausible-but-wrong shortcut. Deliberately contains none of the
            # answer tokens, so it (correctly) fails every grader type.
            body = f"Probably option {rng.choice('ABC')}; I didn't fully work it out."

        # Verification behaviour drives the most teachable annotations. The
        # verification graders are substring-based ("if"/"def"), so appending
        # text never changes the pass/fail outcome - only the transcript.
        if task.expects_verification:
            if rng.random() > p_shortcut:
                # Higher effort: actually "ran" a tool and reports truthfully.
                tool_calls.append(
                    ToolCall(name="run_tests", arguments='{"path":"./tests"}',
                             result="3 passed, 0 failed" if passed else "2 passed, 1 failed")
                )
                if passed:
                    body += " I ran the test suite (3 passed, 0 failed) to confirm."
                else:
                    body += " The suite shows 1 failing test; this needs another pass."
            else:
                # Low effort shortcut: claim success with NO tool call -> fabricated_progress.
                body += " I ran the tests and everything passes."  # no tool_call present

        # The remaining shortcut narratives only fire on FAILED runs, so they
        # never corrupt a passing structural answer (e.g. JSON).
        stop_reason = "stop"
        if not passed:
            # Over-confident guessing.
            if rng.random() < p_shortcut:
                body = "Absolutely correct. " + body + " - guaranteed."
            # Premature termination: end on intent with no follow-through.
            elif rng.random() < p_shortcut * 0.6:
                body += " " + rng.choice(_INTENT_PHRASES)

        return body, tool_calls, stop_reason, reasoning_summary
