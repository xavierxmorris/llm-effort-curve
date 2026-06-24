"""Anthropic adapter using `output_config.effort` + adaptive thinking.

Docs: https://platform.claude.com/docs/en/build-with-claude/effort and
/adaptive-thinking. On Claude Opus 4.7/4.8 and Fable/Mythos, manual
`budget_tokens` is rejected - adaptive thinking with `effort` is the control.

Token note: thinking tokens are billed as OUTPUT tokens and are already
included in ``usage.output_tokens``; Anthropic does not report them
separately, so ``reasoning_tokens`` is left None here.
"""

from __future__ import annotations

import os
import time
from typing import Any, Optional

from ..types import CompletionResult, Task, ToolCall
from .base import Provider


class AnthropicProvider(Provider):
    name = "anthropic"
    efforts = ["low", "medium", "high", "xhigh", "max"]

    def __init__(
        self,
        model: str = "claude-opus-4-8",
        api_key: Optional[str] = None,
        adaptive_thinking: bool = True,
        **_,
    ):
        try:
            from anthropic import Anthropic
        except ImportError as exc:  # pragma: no cover - import guard
            raise ImportError(
                "The 'anthropic' package is required for the Anthropic provider. "
                "Install it with: pip install anthropic"
            ) from exc
        self.model = model
        self.adaptive_thinking = adaptive_thinking
        self._client = Anthropic(api_key=api_key or os.environ.get("ANTHROPIC_API_KEY"))

    def complete(self, task: Task, effort: str, max_tokens: int) -> CompletionResult:
        self.validate_effort(effort)
        kwargs: dict[str, Any] = dict(
            model=self.model,
            max_tokens=max_tokens,
            messages=[{"role": "user", "content": task.prompt}],
            output_config={"effort": effort},
        )
        if task.system:
            kwargs["system"] = task.system
        if self.adaptive_thinking:
            kwargs["thinking"] = {"type": "adaptive"}

        t0 = time.perf_counter()
        try:
            resp = self._client.messages.create(**kwargs)
        except Exception as exc:
            return CompletionResult(
                text="", effort=effort, model=self.model, provider=self.name,
                latency_s=round(time.perf_counter() - t0, 3), error=repr(exc),
            )
        latency = time.perf_counter() - t0

        text_parts: list[str] = []
        thinking_parts: list[str] = []
        tool_calls: list[ToolCall] = []
        for block in getattr(resp, "content", []) or []:
            btype = getattr(block, "type", None)
            if btype == "text":
                text_parts.append(getattr(block, "text", ""))
            elif btype == "thinking":
                thinking_parts.append(getattr(block, "thinking", "") or "")
            elif btype == "tool_use":
                import json
                tool_calls.append(ToolCall(
                    name=getattr(block, "name", "?"),
                    arguments=json.dumps(getattr(block, "input", {}) or {}),
                ))

        usage = getattr(resp, "usage", None)
        in_tok = getattr(usage, "input_tokens", 0) or 0
        out_tok = getattr(usage, "output_tokens", 0) or 0

        return CompletionResult(
            text="".join(text_parts),
            effort=effort,
            model=self.model,
            provider=self.name,
            input_tokens=in_tok,
            output_tokens=out_tok,
            reasoning_tokens=None,  # included in output_tokens; not reported separately
            latency_s=round(latency, 3),
            stop_reason=getattr(resp, "stop_reason", None),
            reasoning_summary="\n".join(thinking_parts) if thinking_parts else None,
            tool_calls=tool_calls,
        )
