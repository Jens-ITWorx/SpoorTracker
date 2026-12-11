from __future__ import annotations

import os

import httpx
from fastapi import HTTPException

from .http_clients import shared_client


async def analyze_text(prompt: str, system_prompt: str = "") -> dict:
    provider = os.getenv("AI_PROVIDER", "ollama").strip().lower()
    if provider == "ollama":
        return await _analyze_with_ollama(prompt, system_prompt)
    if provider != "anthropic":
        raise HTTPException(503, f"Onbekende AI_PROVIDER: {provider}")
    return await _analyze_with_anthropic(prompt, system_prompt)


async def _analyze_with_ollama(prompt: str, system_prompt: str) -> dict:
    base_url = os.getenv("OLLAMA_BASE_URL", "http://127.0.0.1:11434").rstrip("/")
    model = os.getenv("OLLAMA_MODEL", "qwen3.5:4b").strip() or "qwen3.5:4b"
    messages = []
    if system_prompt:
        messages.append({"role": "system", "content": system_prompt})
    messages.append({"role": "user", "content": prompt})

    try:
        client = shared_client("ollama", timeout=httpx.Timeout(180.0, connect=10.0))
        response = await client.post(
            f"{base_url}/api/chat",
            json={
                "model": model,
                "messages": messages,
                "stream": False,
                "think": False,
                "options": {"temperature": 0.2, "num_predict": 1400},
            },
        )
        response.raise_for_status()
        data = response.json()
        text = str((data.get("message") or {}).get("content") or "").strip()
        if not text:
            raise HTTPException(502, "Ollama gaf geen rapporttekst terug")
        return {"text": text, "model": data.get("model") or model, "source": "ollama"}
    except httpx.HTTPStatusError as exc:
        raise HTTPException(502, f"Ollama API fout: {exc.response.status_code}") from exc
    except httpx.RequestError as exc:
        raise HTTPException(503, f"Ollama is niet bereikbaar via {base_url}") from exc


async def _analyze_with_anthropic(prompt: str, system_prompt: str) -> dict:
    api_key = os.getenv("ANTHROPIC_API_KEY", "")
    if not api_key:
        raise HTTPException(503, "ANTHROPIC_API_KEY niet ingesteld op de server")

    try:
        client = shared_client("anthropic", timeout=30.0)
        response = await client.post(
            "https://api.anthropic.com/v1/messages",
            headers={
                "x-api-key": api_key,
                "anthropic-version": "2023-06-01",
                "content-type": "application/json",
            },
            json={
                "model": "claude-sonnet-4-20250514",
                "max_tokens": 1000,
                "system": system_prompt,
                "messages": [{"role": "user", "content": prompt}],
            },
        )
        response.raise_for_status()
        data = response.json()
        text = "".join(block.get("text", "") for block in data.get("content", []))
        return {"text": text, "model": data.get("model", ""), "source": "anthropic"}
    except httpx.HTTPStatusError as exc:
        raise HTTPException(502, f"Anthropic API fout: {exc.response.status_code}") from exc
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(500, str(exc)) from exc
