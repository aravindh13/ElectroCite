"""The only module that knows which LLM vendor is in use."""

import json
import re
import threading
from functools import lru_cache

import httpx

from app.config import Settings

TIMEOUT_S = 30
ATTEMPTS = 2  # one retry for transient 429/5xx; more only adds waiting

_ESCAPE = re.compile(r"\\(.)(?=(.{0,4}))", re.DOTALL)


class LLMError(Exception):
    """The provider could not be reached or is not configured. kind is one of
    not_configured | rate_limited | timeout | unavailable | model_not_loaded."""

    def __init__(self, message: str, kind: str = "unavailable"):
        super().__init__(message)
        self.kind = kind


def error_kind(exc: Exception) -> str:
    name = type(exc).__name__
    if "Timeout" in name:
        return "timeout"
    if getattr(exc, "code", None) == 429 or getattr(exc, "status_code", None) == 429:
        return "rate_limited"
    return "rate_limited" if "RateLimit" in name else "unavailable"


def api_key(settings: Settings) -> str:
    return getattr(settings, f"{settings.llm_provider}_api_key")


def _fix_latex_escape(m: re.Match) -> str:
    """Models sometimes write LaTeX with single backslashes inside JSON strings. Then \\frac
    parses as form feed + 'rac', and \\alpha is a syntax error. Keep real JSON escapes."""
    char, after = m[1], m[2]
    if char in '\\"/n' or (char == "u" and re.fullmatch(r"[0-9a-fA-F]{4}", after)):
        return m[0]
    if char in "bfrt" and not after[:1].isalpha():
        return m[0]
    return "\\\\" + char


def parse_json(text: str) -> dict:
    """Raises ValueError unless the reply is a single JSON object."""
    data = json.loads(_ESCAPE.sub(_fix_latex_escape, text))
    if not isinstance(data, dict):
        raise ValueError("LLM reply is not a JSON object")
    return data


@lru_cache(maxsize=4)
def _gemini_client(key: str):
    from google import genai
    from google.genai import types

    return genai.Client(
        api_key=key,
        http_options=types.HttpOptions(
            timeout=TIMEOUT_S * 1000, retry_options=types.HttpRetryOptions(attempts=ATTEMPTS)
        ),
    )


def _gemini(settings: Settings, system: str, user: str) -> tuple[str, dict]:
    from google.genai import types

    response = _gemini_client(settings.gemini_api_key).models.generate_content(
        model=settings.gemini_model,
        contents=user,
        config=types.GenerateContentConfig(
            system_instruction=system,
            response_mime_type="application/json",
            temperature=0.2,
            automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True),
        ),
    )
    meta = response.usage_metadata
    usage = {
        "input_tokens": meta.prompt_token_count if meta else None,  # None = not reported
        "output_tokens": meta.candidates_token_count if meta else None,
    }
    return response.text or "", usage


@lru_cache(maxsize=4)
def _openai_client(key: str):
    from openai import OpenAI

    return OpenAI(api_key=key, timeout=TIMEOUT_S, max_retries=ATTEMPTS - 1)


def _openai(settings: Settings, system: str, user: str) -> tuple[str, dict]:
    response = _openai_client(settings.openai_api_key).chat.completions.create(
        model=settings.openai_model,
        messages=[{"role": "system", "content": system}, {"role": "user", "content": user}],
        response_format={"type": "json_object"},
        temperature=0.2,
    )
    usage = response.usage
    return response.choices[0].message.content or "", {
        "input_tokens": usage.prompt_tokens if usage else None,
        "output_tokens": usage.completion_tokens if usage else None,
    }


FENCE = re.compile(r"^\s*```(?:json)?\s*|\s*```\s*$")
# models whose safety classifiers can decline a request; the API then retries on a fallback
WITH_FALLBACK = ("claude-sonnet-5-5", "claude-opus-5-5", "claude-opus-5")


@lru_cache(maxsize=4)
def _anthropic_client(key: str):
    from anthropic import Anthropic

    return Anthropic(api_key=key, timeout=2 * TIMEOUT_S, max_retries=ATTEMPTS - 1)


def _anthropic(settings: Settings, system: str, user: str) -> tuple[str, dict]:
    client = _anthropic_client(settings.anthropic_api_key)
    # no temperature: current Claude models reject sampling parameters
    request = dict(
        model=settings.anthropic_model,
        max_tokens=16000,
        system=system,
        messages=[{"role": "user", "content": user}],
        output_config={"effort": "low"},
    )
    if settings.anthropic_model in WITH_FALLBACK:
        response = client.beta.messages.create(
            **request, betas=["server-side-fallback-2026-07-01"], fallbacks="default"
        )
    else:
        response = client.messages.create(**request)
    if response.stop_reason == "refusal":
        raise RuntimeError("the model declined the request")
    text = "".join(block.text for block in response.content if block.type == "text")
    return FENCE.sub("", text), {
        "input_tokens": response.usage.input_tokens,
        "output_tokens": response.usage.output_tokens,
    }


# one local inference at a time: the machine has memory for a single busy model
_LOCAL = threading.Lock()


def lmstudio_model(settings: Settings) -> str:
    """The identifier to send, checked against the server first: LM Studio answers a request
    for an unknown name with whatever model happens to be loaded."""
    base = settings.lmstudio_base_url.rstrip("/")
    try:
        response = httpx.get(
            f"{base.removesuffix('/v1')}/api/v0/models",
            headers={"Authorization": f"Bearer {settings.lmstudio_api_key}"},
            timeout=5,
        )
        response.raise_for_status()
        models = {
            m["id"]: m.get("state") for m in response.json()["data"] if m["type"] != "embeddings"
        }
    except (httpx.HTTPError, ValueError, KeyError, TypeError) as exc:
        raise LLMError(
            f"LM Studio is not reachable at {base}. Start its local server.", "unavailable"
        ) from exc
    wanted = settings.lmstudio_model
    loaded = [name for name, state in models.items() if state == "loaded"]
    if wanted and wanted not in models:
        raise LLMError(
            f"LM Studio has no model '{wanted}'. It has: {', '.join(models) or 'none'}.",
            "not_configured",
        )
    if wanted and wanted not in loaded:
        raise LLMError(f"Load '{wanted}' in LM Studio first.", "model_not_loaded")
    if not wanted and len(loaded) != 1:
        raise LLMError(
            "Load one language model in LM Studio, or set LMSTUDIO_MODEL.", "model_not_loaded"
        )
    return wanted or loaded[0]


@lru_cache(maxsize=4)
def _lmstudio_client(base: str, key: str, timeout: int):
    from openai import OpenAI

    # no retry: repeating a request that already ran for minutes only doubles the wait
    return OpenAI(base_url=base, api_key=key, timeout=timeout, max_retries=0)


def _lmstudio(settings: Settings, system: str, user: str) -> tuple[str, dict]:
    model = lmstudio_model(settings)
    client = _lmstudio_client(
        settings.lmstudio_base_url, settings.lmstudio_api_key, settings.lmstudio_timeout_s
    )
    from openai import APIStatusError

    with _LOCAL:
        try:
            response = client.chat.completions.create(
                model=model,
                messages=[{"role": "system", "content": system}, {"role": "user", "content": user}],
                # LM Studio has no "json_object" mode; an open object schema does the same
                response_format={
                    "type": "json_schema",
                    "json_schema": {"name": "reply", "schema": {"type": "object"}},
                },
                temperature=0.2,
                max_tokens=settings.lmstudio_max_tokens,
            )
        except APIStatusError as exc:  # e.g. "Channel Error": the engine died mid-reply
            reason = str(exc.body)[:160].replace(settings.lmstudio_api_key or "lm-studio", "***")
            raise LLMError(
                f"LM Studio could not complete the reply: {reason}. If memory is low, close "
                "other programs or reload the model."
            ) from exc
    usage, choice = response.usage, response.choices[0]
    if getattr(choice, "finish_reason", None) == "length":  # asking again would cut it again
        raise LLMError("The local model's reply was cut off. Raise LMSTUDIO_MAX_TOKENS.")
    return FENCE.sub("", choice.message.content or ""), {
        "input_tokens": usage.prompt_tokens if usage else None,
        "output_tokens": usage.completion_tokens if usage else None,
    }


PROVIDERS = {
    "gemini": _gemini, "openai": _openai, "anthropic": _anthropic, "lmstudio": _lmstudio,
}


def ready(settings: Settings) -> bool:
    """For the health check: configured, and for the local server also up with its model."""
    if settings.llm_provider != "lmstudio":
        return bool(api_key(settings))
    try:
        lmstudio_model(settings)
    except LLMError:
        return False
    return True


def model_name(settings: Settings) -> str:
    return getattr(settings, f"{settings.llm_provider}_model") or "loaded model"


def generate_json(settings: Settings, system: str, user: str) -> tuple[dict, dict]:
    """One model call. Returns (parsed JSON reply, token usage)."""
    if not api_key(settings):
        name = f"{settings.llm_provider.upper()}_API_KEY"
        raise LLMError(
            f"{name} is not set. Add it to the .env file and restart the backend.",
            "not_configured",
        )
    call = PROVIDERS[settings.llm_provider]
    try:
        text, usage = call(settings, system, user)
    except LLMError:
        raise
    except Exception as exc:
        kind = error_kind(exc)
        raise LLMError(
            f"The {settings.llm_provider} request failed ({kind.replace('_', ' ')}): "
            f"{type(exc).__name__}",
            kind,
        ) from exc
    return parse_json(text), usage
