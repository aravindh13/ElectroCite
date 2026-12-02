"""The Claude provider, with a fake SDK client: no network, no key."""

from types import SimpleNamespace

import pytest

from app import llm
from app.config import settings


def fake(monkeypatch, text='{"ok": true}', stop="end_turn"):
    sent = {}

    def create(kind):
        def call(**request):
            sent.update(request, endpoint=kind)
            return SimpleNamespace(
                stop_reason=stop,
                content=[SimpleNamespace(type="thinking"),
                         SimpleNamespace(type="text", text=text)],
                usage=SimpleNamespace(input_tokens=11, output_tokens=7),
            )

        return SimpleNamespace(create=call)

    client = SimpleNamespace(
        messages=create("messages"), beta=SimpleNamespace(messages=create("beta"))
    )
    monkeypatch.setattr(llm, "_anthropic_client", lambda key: client)
    return sent


def claude(model="claude-haiku-5-5", key="test-key"):
    return settings.model_copy(update={
        "llm_provider": "anthropic", "anthropic_api_key": key, "anthropic_model": model,
    })


@pytest.mark.parametrize("reply", ['{"ok": true}', '```json\n{"ok": true}\n```'])
def test_reply_is_parsed_with_usage(monkeypatch, reply):
    sent = fake(monkeypatch, reply)
    data, usage = llm.generate_json(claude(), "system rules", "question")
    assert data == {"ok": True} and usage == {"input_tokens": 11, "output_tokens": 7}
    assert sent["endpoint"] == "messages" and sent["model"] == "claude-haiku-5-5"
    assert sent["system"] == "system rules" and "temperature" not in sent
    assert llm.model_name(claude()) == "claude-haiku-5-5"


def test_sonnet_opts_into_the_refusal_fallback(monkeypatch):
    sent = fake(monkeypatch)
    llm.generate_json(claude("claude-sonnet-5-5"), "s", "u")
    assert sent["endpoint"] == "beta" and sent["fallbacks"] == "default"


def test_a_refusal_and_a_missing_key_are_errors(monkeypatch):
    fake(monkeypatch, stop="refusal")
    with pytest.raises(llm.LLMError, match="anthropic request failed"):
        llm.generate_json(claude(), "s", "u")
    with pytest.raises(llm.LLMError, match="ANTHROPIC_API_KEY"):
        llm.generate_json(claude(key=""), "s", "u")
