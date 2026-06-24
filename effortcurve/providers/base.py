"""Abstract provider interface."""

from __future__ import annotations

import abc

from ..types import CompletionResult, Task


class Provider(abc.ABC):
    """A model backend the sweep can call at a given effort level.

    Implementations must be safe to call from multiple threads (the sweep uses
    a thread pool). The official OpenAI/Anthropic SDK clients are thread-safe,
    so sharing one client instance per provider is fine.
    """

    #: Human-readable provider key, e.g. "openai".
    name: str = "base"

    #: The effort levels this backend accepts, ordered cheapest -> most capable.
    efforts: list[str] = []

    #: Whether this backend runs a tool loop so `tool_calls` reflect real
    #: behaviour. Real single-turn API adapters here do NOT send tools, so
    #: their `tool_calls` is always empty and tool-dependent annotations
    #: (e.g. no_verification) are not meaningful. The mock sets this True.
    tools_enabled: bool = False

    @abc.abstractmethod
    def complete(self, task: Task, effort: str, max_tokens: int) -> CompletionResult:
        """Run one completion and return normalised usage + output."""
        raise NotImplementedError

    def supported_efforts(self) -> list[str]:
        return list(self.efforts)

    def validate_effort(self, effort: str) -> None:
        if self.efforts and effort not in self.efforts:
            raise ValueError(
                f"{self.name}: effort {effort!r} not supported. "
                f"Supported: {', '.join(self.efforts)}"
            )
