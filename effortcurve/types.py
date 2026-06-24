"""Core data types shared across the effort-curve harness.

Everything that flows between the provider adapters, the sweep runner, the
grader, the annotator, and the analysis/plotting code is expressed with these
small, explicit dataclasses. Keeping them in one place makes the JSONL log
schema obvious and stable.
"""

from __future__ import annotations

from dataclasses import dataclass, field, asdict
from typing import Any, Optional


@dataclass
class ToolCall:
    """A single tool/function call the model emitted during a turn."""

    name: str
    arguments: str = ""          # raw JSON string as emitted by the model
    result: Optional[str] = None  # tool output fed back in, if the harness ran it

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class Task:
    """One eval item.

    `grader` is a spec dict, e.g. ``{"type": "contains", "value": "Paris"}``.
    `difficulty` is your own label (easy/medium/hard) and is what makes the
    *segmented* effort curve possible - the single most useful analysis here.
    """

    id: str
    prompt: str
    difficulty: str = "medium"
    grader: dict[str, Any] = field(default_factory=lambda: {"type": "always_pass"})
    system: Optional[str] = None
    reference: Optional[str] = None        # gold answer, used by some graders
    expects_verification: bool = False     # drives the no_verification annotation
    parts: int = 1                         # number of distinct sub-requirements
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class CompletionResult:
    """Normalised output of a single model call, provider-agnostic.

    Token accounting note: on Anthropic, thinking tokens are billed as *output*
    tokens and are already included in `output_tokens`; `reasoning_tokens` is
    therefore left as None. On OpenAI/Azure, reasoning tokens are reported
    separately and are *also* part of `output_tokens`. Either way, cost is
    computed from input_tokens + output_tokens so you never double-count.
    """

    text: str
    effort: str
    model: str
    provider: str
    input_tokens: int = 0
    output_tokens: int = 0
    reasoning_tokens: Optional[int] = None
    latency_s: float = 0.0
    stop_reason: Optional[str] = None
    reasoning_summary: Optional[str] = None
    tool_calls: list[ToolCall] = field(default_factory=list)
    error: Optional[str] = None
    raw: Optional[dict[str, Any]] = None  # provider payload, trimmed; off by default

    @property
    def total_tokens(self) -> int:
        return self.input_tokens + self.output_tokens

    def to_dict(self, include_raw: bool = False) -> dict[str, Any]:
        d = asdict(self)
        d["total_tokens"] = self.total_tokens
        if not include_raw:
            d.pop("raw", None)
        return d


@dataclass
class RunRecord:
    """A single (task, effort, repeat) outcome - one row in the JSONL log."""

    run_id: str
    task_id: str
    difficulty: str
    provider: str
    model: str
    effort: str
    repeat: int
    expects_verification: bool
    parts: int
    tools_enabled: bool
    score: float
    passed: bool
    grader_detail: str
    input_tokens: int
    output_tokens: int
    reasoning_tokens: Optional[int]
    total_tokens: int
    latency_s: float
    cost_usd: float
    stop_reason: Optional[str]
    flags: list[str]
    error: Optional[str]
    prompt: str
    response_text: str
    reasoning_summary: Optional[str]
    tool_calls: list[dict[str, Any]]
    timestamp: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)
