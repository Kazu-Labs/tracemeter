"""Optional SDK adapters. Only token counters and model IDs are extracted."""

from tracemeter.integrations._common import instrument_create_method
from tracemeter.integrations.openai_wrap import instrument_openai


def _field(obj, key, default=None):
    return obj.get(key, default) if isinstance(obj, dict) else getattr(obj, key, default)


def _counts(usage, left, right, reasoning=None):
    inputs, outputs = _field(usage, left), _field(usage, right)
    extra = (_field(usage, reasoning) or 0) if reasoning else 0
    if any(type(x) is not int or x < 0 for x in (inputs, outputs, extra)):
        return None
    return inputs, outputs + extra, extra


def _gemini_usage(response):
    return _counts(
        _field(response, "usage_metadata"),
        "prompt_token_count",
        "candidates_token_count",
        "thoughts_token_count",
    )


def instrument_gemini(client, tracer=None):
    """Wrap google.genai.Client sync and async generation, including streaming."""
    for owner in (client, getattr(client, "aio", None)):
        models = getattr(owner, "models", None)
        for method in ("generate_content", "generate_content_stream"):
            if callable(getattr(models, method, None)):
                instrument_create_method(
                    models,
                    method,
                    "gemini",
                    "generate_content",
                    lambda args: (args.get("model") or "").split("/")[-1],
                    _gemini_usage,
                    lambda args, method=method: method.endswith("_stream"),
                    tracer=tracer,
                )
    return client


def instrument_openrouter(client, tracer=None):
    """OpenRouter with the OpenAI-compatible SDK. Prefer provider-reported USD."""
    return instrument_openai(client, tracer, system="openrouter")


def instrument_ollama(client, tracer=None):
    """Local compute stays unpriced unless the user supplies a rate."""
    for method in ("chat", "generate"):
        if callable(getattr(client, method, None)):
            instrument_create_method(
                client,
                method,
                "ollama",
                "chat" if method == "chat" else "text_completion",
                lambda args: args.get("model"),
                lambda result: _counts(result, "prompt_eval_count", "eval_count"),
                lambda args: bool(args.get("stream")),
                tracer=tracer,
            )
    return client


def instrument_bedrock(client, tracer=None):
    """Amazon Bedrock Runtime Converse. No inference calls during setup."""
    if callable(getattr(client, "converse", None)):
        instrument_create_method(
            client,
            "converse",
            "bedrock",
            "chat",
            lambda args: args.get("modelId"),
            lambda result: _counts(_field(result, "usage"), "inputTokens", "outputTokens"),
            lambda args: False,
            tracer=tracer,
        )
    return client
