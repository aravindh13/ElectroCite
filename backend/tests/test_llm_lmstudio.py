"""The LM Studio provider, with a fake server and client: no network, no model."""

from types import SimpleNamespace

import httpx
import pytest

from app import llm
from app.config import settings

LOADED = "qwen/qwen2.5-coder-14b"


def local(**kw):
    return settings.model_copy(update={
        "llm_provider": "lmstudio", "lmstudio_model": LOADED,
        "lmstudio_base_url": "http://localhost:1234/v1", **kw,
    })


def server(monkeypatch, models=None, error=None):
    def get(url, **kw):
        if error:
            raise error
        assert url == "http://localhost:1234/api/v0/models"
        data = models if models is not None else [
            {"id": LOADED, "type": "llm", "state": "loaded"},
            {"id": "other-llm", "type": "llm", "state": "not-loaded"},
            {"id": "embedder", "type": "embeddings", "state": "loaded"},
        ]
        return httpx.Response(200, json={"data": data}, request=httpx.Request("GET", url))

    monkeypatch.setattr(llm.httpx, "get", get)


def client(monkeypatch, content='```json\n{"ok": true}\n```', error=None):
    sent = {}

    def create(**request):
        sent.update(request)
        if error:
            raise error
        return SimpleNamespace(
            choices=[SimpleNamespace(message=SimpleNamespace(content=content))],
            usage=SimpleNamespace(prompt_tokens=11, completion_tokens=7),
        )

    fake = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create)))
    monkeypatch.setattr(llm, "_lmstudio_client", lambda *a: fake)
    return sent


def test_running_server_and_loaded_model(monkeypatch):
    server(monkeypatch)
    sent = client(monkeypatch)
    data, usage = llm.generate_json(local(), "system", "user")
    assert data == {"ok": True} and usage == {"input_tokens": 11, "output_tokens": 7}
    assert sent["model"] == LOADED and sent["response_format"]["type"] == "json_schema"
    assert llm.ready(local())


def test_empty_model_setting_uses_the_loaded_one(monkeypatch):
    server(monkeypatch)
    assert llm.lmstudio_model(local(lmstudio_model="")) == LOADED


@pytest.mark.parametrize("model, kind", [
    ("other-llm", "model_not_loaded"),
    ("qwen2.5-coder-14b", "not_configured"),  # not the server's identifier
])
def test_unloaded_or_unknown_model_is_never_sent(monkeypatch, model, kind):
    server(monkeypatch)
    sent = client(monkeypatch)
    with pytest.raises(llm.LLMError) as caught:
        llm.generate_json(local(lmstudio_model=model), "s", "u")
    assert caught.value.kind == kind and not sent
    assert not llm.ready(local(lmstudio_model=model))


def test_nothing_loaded(monkeypatch):
    server(monkeypatch, models=[{"id": LOADED, "type": "llm", "state": "not-loaded"}])
    with pytest.raises(llm.LLMError) as caught:
        llm.lmstudio_model(local(lmstudio_model=""))
    assert caught.value.kind == "model_not_loaded"


def test_server_down(monkeypatch):
    server(monkeypatch, error=httpx.ConnectError("refused"))
    with pytest.raises(llm.LLMError, match="not reachable") as caught:
        llm.generate_json(local(), "s", "u")
    assert caught.value.kind == "unavailable" and not llm.ready(local())


@pytest.mark.parametrize("error, kind", [
    (type("APITimeoutError", (Exception,), {})(), "timeout"),
    (RuntimeError("secret-token in message"), "unavailable"),
])
def test_inference_failures(monkeypatch, error, kind):
    server(monkeypatch)
    client(monkeypatch, error=error)
    with pytest.raises(llm.LLMError) as caught:
        llm.generate_json(local(lmstudio_api_key="secret-token"), "s", "u")
    assert caught.value.kind == kind and "secret-token" not in str(caught.value)


def test_a_cut_off_reply_is_not_asked_for_again(monkeypatch):
    server(monkeypatch)
    cut = SimpleNamespace(message=SimpleNamespace(content="{"), finish_reason="length")
    response = SimpleNamespace(choices=[cut], usage=None)
    completions = SimpleNamespace(create=lambda **kw: response)
    fake = SimpleNamespace(chat=SimpleNamespace(completions=completions))
    monkeypatch.setattr(llm, "_lmstudio_client", lambda *a: fake)
    with pytest.raises(llm.LLMError, match="cut off"):
        llm.generate_json(local(), "s", "u")


def test_a_reply_that_is_not_json_is_a_value_error(monkeypatch):
    server(monkeypatch)
    client(monkeypatch, content='{"answer_markdown": "cut off')
    with pytest.raises(ValueError):
        llm.generate_json(local(), "s", "u")
