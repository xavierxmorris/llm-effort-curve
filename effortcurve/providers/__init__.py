"""Provider adapters: turn a (Task, effort, max_tokens) into a CompletionResult.

Each adapter knows how to translate the *canonical* effort knob into its own
API surface and how to read token usage back out. Real SDKs are imported
lazily so the mock pipeline runs with zero credentials and zero extra installs.
"""

from __future__ import annotations

from typing import Callable

from .base import Provider
from .mock import MockProvider

# Registry of provider factories. Real providers are registered lazily to avoid
# importing optional SDKs (openai/anthropic/azure-identity) at module load.
_FACTORIES: dict[str, Callable[..., Provider]] = {
    "mock": MockProvider,
}


def _make_openai(**kw) -> Provider:
    from .openai_provider import OpenAIProvider
    return OpenAIProvider(**kw)


def _make_anthropic(**kw) -> Provider:
    from .anthropic_provider import AnthropicProvider
    return AnthropicProvider(**kw)


def _make_azure(**kw) -> Provider:
    from .azure_openai_provider import AzureOpenAIProvider
    return AzureOpenAIProvider(**kw)


_LAZY: dict[str, Callable[..., Provider]] = {
    "openai": _make_openai,
    "anthropic": _make_anthropic,
    "azure": _make_azure,
    "azure_openai": _make_azure,
}


def get_provider(name: str, **kwargs) -> Provider:
    """Instantiate a provider by name: mock | openai | anthropic | azure."""
    key = name.lower().strip()
    if key in _FACTORIES:
        return _FACTORIES[key](**kwargs)
    if key in _LAZY:
        return _LAZY[key](**kwargs)
    raise ValueError(
        f"Unknown provider {name!r}. "
        f"Choose from: mock, openai, anthropic, azure."
    )


__all__ = ["Provider", "MockProvider", "get_provider"]
