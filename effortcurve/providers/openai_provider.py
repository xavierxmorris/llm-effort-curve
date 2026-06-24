"""OpenAI adapter using the Responses API and `reasoning.effort`.

Docs: https://platform.openai.com/docs/guides/latest-model and the GPT-5.1
prompting guide. Reasoning tokens are reported under
``usage.output_tokens_details.reasoning_tokens`` and are also included in
``output_tokens``.
"""

from __future__ import annotations

import os
import time
from typing import Any, Optional

from ..types import CompletionResult, Task, ToolCall
from .base import Provider


class OpenAIProvider(Provider):
    name = "openai"
    # GPT-5.1 adds `none`; older reasoning models use `minimal` instead.
    efforts = ["none", "low", "medium", "high"]

    def __init__(
        self,
        model: str = "gpt-5.1",
        api_key: Optional[str] = None,
        base_url: Optional[str] = None,
        reasoning_summary: str = "auto",
        **_,
    ):
        try:
            from openai import OpenAI
        except ImportError as exc:  # pragma: no cover - import guard
            raise ImportError(
                "The 'openai' package is required for the OpenAI provider. "
                "Install it with: pip install openai"
            ) from exc
        self.model = model
        self.reasoning_summary = reasoning_summary
        self._client = OpenAI(
            api_key=api_key or os.environ.get("OPENAI_API_KEY"),
            base_url=base_url or os.environ.get("OPENAI_BASE_URL"),
        )

    def complete(self, task: Task, effort: str, max_tokens: int) -> CompletionResult:
        self.validate_effort(effort)
        messages: list[dict[str, Any]] = []
        if task.system:
            messages.append({"role": "system", "content": task.system})
        messages.append({"role": "user", "content": task.prompt})

        reasoning: dict[str, Any] = {"effort": effort}
        # `none` disables reasoning; a summary request would be invalid then.
        if effort != "none" and self.reasoning_summary:
            reasoning["summary"] = self.reasoning_summary

        t0 = time.perf_counter()
        try:
            resp = self._client.responses.create(
                model=self.model,
                input=messages,
                reasoning=reasoning,
                max_output_tokens=max_tokens,
            )
        except Exception as exc:  # surface the error as a record, don't crash the sweep
            return CompletionResult(
                text="", effort=effort, model=self.model, provider=self.name,
                latency_s=round(time.perf_counter() - t0, 3), error=repr(exc),
            )
        latency = time.perf_counter() - t0

        text = getattr(resp, "output_text", "") or ""
        tool_calls = self._extract_tool_calls(resp)
        reasoning_summary = self._extract_reasoning_summary(resp)

        usage = getattr(resp, "usage", None)
        in_tok = getattr(usage, "input_tokens", 0) or 0
        out_tok = getattr(usage, "output_tokens", 0) or 0
        rsn_tok = None
        details = getattr(usage, "output_tokens_details", None)
        if details is not None:
            rsn_tok = getattr(details, "reasoning_tokens", None)

        return CompletionResult(
            text=text,
            effort=effort,
            model=self.model,
            provider=self.name,
            input_tokens=in_tok,
            output_tokens=out_tok,
            reasoning_tokens=rsn_tok,
            latency_s=round(latency, 3),
            stop_reason=getattr(resp, "status", None),
            reasoning_summary=reasoning_summary,
            tool_calls=tool_calls,
        )

    @staticmethod
    def _extract_tool_calls(resp) -> list[ToolCall]:
        calls: list[ToolCall] = []
        for item in getattr(resp, "output", []) or []:
            if getattr(item, "type", None) in ("function_call", "custom_tool_call"):
                calls.append(ToolCall(
                    name=getattr(item, "name", "?"),
                    arguments=getattr(item, "arguments", "") or "",
                ))
        return calls

    @staticmethod
    def _extract_reasoning_summary(resp) -> Optional[str]:
        parts: list[str] = []
        for item in getattr(resp, "output", []) or []:
            if getattr(item, "type", None) == "reasoning":
                for s in getattr(item, "summary", []) or []:
                    txt = getattr(s, "text", None)
                    if txt:
                        parts.append(txt)
        return "\n".join(parts) if parts else None
