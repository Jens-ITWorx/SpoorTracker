from __future__ import annotations

import pytest

from app.integrations import anthropic_client


class _FakeResponse:
    def __init__(self, payload: dict):
        self._payload = payload
        self.status_code = 200

    def raise_for_status(self):
        return None

    def json(self):
        return self._payload


@pytest.mark.asyncio
async def test_ollama_is_default_provider_and_returns_real_model_output(monkeypatch):
    captured = {}

    class FakeClient:
        def __init__(self, **kwargs):
            captured["client"] = kwargs

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return False

        async def post(self, url, json):
            captured["url"] = url
            captured["json"] = json
            return _FakeResponse({"model": "qwen3.5:4b", "message": {"content": "Echt rapportconcept"}})

    monkeypatch.delenv("AI_PROVIDER", raising=False)
    monkeypatch.setenv("OLLAMA_BASE_URL", "http://ollama.internal:11434/")
    monkeypatch.setenv("OLLAMA_MODEL", "qwen3.5:4b")
    monkeypatch.setattr(anthropic_client.httpx, "AsyncClient", FakeClient)

    result = await anthropic_client.analyze_text("Analyseer", "Blijf bij de data")

    assert result == {"text": "Echt rapportconcept", "model": "qwen3.5:4b", "source": "ollama"}
    assert captured["url"] == "http://ollama.internal:11434/api/chat"
    assert captured["json"]["stream"] is False
    assert captured["json"]["think"] is False
    assert captured["json"]["messages"] == [
        {"role": "system", "content": "Blijf bij de data"},
        {"role": "user", "content": "Analyseer"},
    ]


@pytest.mark.asyncio
async def test_unknown_ai_provider_fails_explicitly(monkeypatch):
    monkeypatch.setenv("AI_PROVIDER", "unsupported")

    with pytest.raises(Exception) as exc_info:
        await anthropic_client.analyze_text("Analyseer")

    assert getattr(exc_info.value, "status_code", None) == 503
    assert "Onbekende AI_PROVIDER" in str(getattr(exc_info.value, "detail", ""))
