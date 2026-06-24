"""effortcurve - a runnable effort-curve harness for reasoning models.

Build an effort curve (sweep -> tokens/latency/cost logging -> knee-finding
plots) and read what scores hide (transcript annotator). Works across OpenAI,
Anthropic, and Azure OpenAI, plus a credential-free mock backend.
"""

from .types import Task, CompletionResult, RunRecord, ToolCall
from .providers import get_provider

__version__ = "0.1.0"

__all__ = [
    "Task", "CompletionResult", "RunRecord", "ToolCall",
    "get_provider", "__version__",
]
