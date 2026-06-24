"""Azure OpenAI adapter with API-key OR keyless (Entra ID) auth.

Uses chat.completions with ``reasoning_effort`` for broad compatibility with
Azure reasoning deployments. Reasoning tokens are read from
``usage.completion_tokens_details.reasoning_tokens``.

Keyless auth:
  - Default: ``DefaultAzureCredential`` (az login / managed identity / VS Code).
  - If ``AZURE_OPENAI_SUBSCRIPTION`` is set, a subscription-scoped Azure CLI
    token is used instead. This avoids the "Tenant provided in token does not
    match resource token" error you get when your default ``az`` tenant differs
    from the subscription that owns the Azure OpenAI resource.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import time
from typing import Any, Optional

from ..types import CompletionResult, Task, ToolCall
from .base import Provider

_COGNITIVE_SCOPE = "https://cognitiveservices.azure.com/.default"


class _AzureCliSubscriptionCredential:
    """Minimal credential that mints a token scoped to a specific subscription.

    Mirrors the workaround for tenant-mismatch errors by shelling out to
    ``az account get-access-token --subscription <sub>``.
    """

    def __init__(self, subscription: str):
        self.subscription = subscription

    def get_token(self, *scopes: str, **_):
        from azure.core.credentials import AccessToken
        scope = scopes[0] if scopes else _COGNITIVE_SCOPE
        resource = scope[:-len("/.default")] if scope.endswith("/.default") else scope
        # Resolve the real executable (az.cmd on Windows) and avoid shell=True so
        # a subscription value can never be interpreted as a shell command.
        az = shutil.which("az") or "az"
        out = subprocess.run(
            [az, "account", "get-access-token",
             "--subscription", self.subscription,
             "--resource", resource, "-o", "json"],
            capture_output=True, text=True, check=True, shell=False,
        )
        data = json.loads(out.stdout)
        # Newer az emits an epoch `expires_on`; fall back to a conservative TTL.
        expires = int(data.get("expires_on") or (time.time() + 3000))
        return AccessToken(data["accessToken"], expires)


class AzureOpenAIProvider(Provider):
    name = "azure"
    # Azure chat.completions `reasoning_effort` accepts low/medium/high. There is
    # no true "none" mode here (omitting the field yields the model default, not
    # zero reasoning), so we don't advertise it - that would mislabel runs.
    efforts = ["low", "medium", "high"]

    def __init__(
        self,
        deployment: Optional[str] = None,
        endpoint: Optional[str] = None,
        api_version: str = "2024-12-01-preview",
        api_key: Optional[str] = None,
        subscription: Optional[str] = None,
        **_,
    ):
        try:
            from openai import AzureOpenAI
        except ImportError as exc:  # pragma: no cover
            raise ImportError(
                "The 'openai' package is required for the Azure provider. "
                "Install it with: pip install openai azure-identity"
            ) from exc

        self.model = deployment or os.environ.get("AZURE_OPENAI_DEPLOYMENT", "")
        endpoint = endpoint or os.environ.get("AZURE_OPENAI_ENDPOINT")
        api_key = api_key or os.environ.get("AZURE_OPENAI_API_KEY")
        subscription = subscription or os.environ.get("AZURE_OPENAI_SUBSCRIPTION")
        if not endpoint:
            raise ValueError("AZURE_OPENAI_ENDPOINT (or endpoint=) is required.")
        if not self.model:
            raise ValueError("AZURE_OPENAI_DEPLOYMENT (or deployment=) is required.")

        if api_key:
            self._client = AzureOpenAI(
                azure_endpoint=endpoint, api_version=api_version, api_key=api_key,
            )
        else:
            from azure.identity import DefaultAzureCredential, get_bearer_token_provider
            cred = (_AzureCliSubscriptionCredential(subscription)
                    if subscription else DefaultAzureCredential())
            token_provider = get_bearer_token_provider(cred, _COGNITIVE_SCOPE)
            self._client = AzureOpenAI(
                azure_endpoint=endpoint, api_version=api_version,
                azure_ad_token_provider=token_provider,
            )

    def complete(self, task: Task, effort: str, max_tokens: int) -> CompletionResult:
        self.validate_effort(effort)
        messages: list[dict[str, Any]] = []
        if task.system:
            messages.append({"role": "system", "content": task.system})
        messages.append({"role": "user", "content": task.prompt})

        kwargs: dict[str, Any] = dict(
            model=self.model,
            messages=messages,
            max_completion_tokens=max_tokens,
            reasoning_effort=effort,
        )

        t0 = time.perf_counter()
        try:
            resp = self._client.chat.completions.create(**kwargs)
        except Exception as exc:
            return CompletionResult(
                text="", effort=effort, model=self.model, provider=self.name,
                latency_s=round(time.perf_counter() - t0, 3), error=repr(exc),
            )
        latency = time.perf_counter() - t0

        choice = resp.choices[0]
        text = choice.message.content or ""
        tool_calls: list[ToolCall] = []
        for tc in getattr(choice.message, "tool_calls", None) or []:
            fn = getattr(tc, "function", None)
            tool_calls.append(ToolCall(
                name=getattr(fn, "name", "?") if fn else "?",
                arguments=getattr(fn, "arguments", "") if fn else "",
            ))

        usage = resp.usage
        in_tok = getattr(usage, "prompt_tokens", 0) or 0
        out_tok = getattr(usage, "completion_tokens", 0) or 0
        rsn_tok = None
        details = getattr(usage, "completion_tokens_details", None)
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
            stop_reason=getattr(choice, "finish_reason", None),
            tool_calls=tool_calls,
        )
