"""Auto-instrumentation for the `openai` client (>=1.0 SDK).

from openai import OpenAI
from tracemeter.integrations.openai_wrap import instrument_openai

client = OpenAI()
instrument_openai(client)

client.chat.completions.create(...)  # now traced automatically
"""

from __future__ import annotations

from typing import Any, Optional

from tracemeter.integrations._common import instrument_create_method
from tracemeter.tracer import Tracer


def _extract_model(kwargs: dict) -> Optional[str]:
    return kwargs.get("model")


def _extract_usage(response: Any) -> Optional[tuple[int, int, int]]:
    usage = getattr(response, "usage", None)
    if usage is None:
        return None
    input_tokens = getattr(usage, "prompt_tokens", None)
    output_tokens = getattr(usage, "completion_tokens", None)
    if input_tokens is None or output_tokens is None:
        return None
    reasoning_tokens = 0
    details = getattr(usage, "completion_tokens_details", None)
    if details is not None:
        reasoning_tokens = getattr(details, "reasoning_tokens", 0) or 0
    return (input_tokens, output_tokens, reasoning_tokens)


def _embedding_usage(response):
    tokens = getattr(getattr(response, "usage", None), "prompt_tokens", None)
    return None if tokens is None else (tokens, 0, 0)


def _field(obj: Any, key: str, default: Any = None) -> Any:
    # Earlier Responses SDKs may leave nested streaming payloads as dicts.
    return obj.get(key, default) if isinstance(obj, dict) else getattr(obj, key, default)


def _response_usage(event: Any) -> Optional[tuple[int, int, int]]:
    if _field(event, "type", "") in ("response.created", "response.in_progress", "response.queued"):
        return None
    response = _field(event, "response", event)
    usage = _field(response, "usage", None)
    if usage is None:
        return None
    inputs = _field(usage, "input_tokens", None)
    outputs = _field(usage, "output_tokens", None)
    if inputs is None or outputs is None:
        return None
    details = _field(usage, "output_tokens_details", None)
    return inputs, outputs, _field(details, "reasoning_tokens", 0) or 0


def _response_metadata(span, event: Any) -> Optional[str]:
    response = _field(event, "response", event)
    status = _field(response, "status", None)
    if status:
        span.set_attribute("openai.response.status", status)
    if status in ("failed", "cancelled") or _field(event, "type", "") in (
        "response.failed",
        "error",
    ):
        # Do not copy the provider's error payload, which can contain user input.
        span.status = "error"
        span.error_message = "OpenAI response " + (status or "failed")
    return _field(response, "model", None)


def _is_streaming(kwargs: dict) -> bool:
    return bool(kwargs.get("stream"))


def instrument_openai(client: Any, tracer: Optional[Tracer] = None, *, system="openai") -> Any:
    """Instrument an OpenAI (or AsyncOpenAI) client instance in place.

    Wraps Chat Completions, Responses and embeddings when available.
    Returns the same client for convenience.
    """
    if getattr(getattr(client, "base_url", None), "host", None) == "openrouter.ai":
        system = "openrouter"
    for resource, operation in (
        (getattr(getattr(client, "chat", None), "completions", None), "chat"),
        (getattr(client, "embeddings", None), "embeddings"),
        (getattr(client, "responses", None), "responses"),
    ):
        if not callable(getattr(resource, "create", None)):
            continue
        responses = operation == "responses"
        instrument_create_method(
            resource,
            "create",
            system=system,
            operation=operation,
            extract_model=_extract_model,
            extract_usage=_response_usage
            if responses
            else _embedding_usage
            if operation == "embeddings"
            else _extract_usage,
            is_streaming=_is_streaming if operation != "embeddings" else lambda kwargs: False,
            tracer=tracer,
            response_metadata=_response_metadata if responses else None,
        )
    return client
