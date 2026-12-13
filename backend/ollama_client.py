"""Async local Ollama client for HoverBrain inference."""

from __future__ import annotations

import logging
from typing import Any

import httpx

from backend.config import settings

logger = logging.getLogger("hoverbrain.ollama")


class OllamaError(Exception):
    """Raised when local Ollama inference or discovery fails."""


def _timeout() -> httpx.Timeout:
    return httpx.Timeout(
        timeout=settings.ollama_timeout_seconds,
        connect=settings.ollama_connect_timeout_seconds,
    )


async def list_local_models() -> list[dict[str, Any]]:
    """Fetch locally installed Ollama models from /api/tags."""
    url = f"{settings.ollama_base_url.rstrip('/')}/api/tags"
    try:
        async with httpx.AsyncClient(timeout=_timeout()) as client:
            resp = await client.get(url)
            resp.raise_for_status()
            data = resp.json()
            return data.get("models", [])
    except httpx.ConnectError as exc:
        raise OllamaError(
            f"Cannot connect to local Ollama at {settings.ollama_base_url}. Is Ollama running?"
        ) from exc
    except httpx.TimeoutException as exc:
        raise OllamaError("Timed out connecting to local Ollama.") from exc
    except httpx.HTTPError as exc:
        raise OllamaError(f"Ollama HTTP error: {exc}") from exc


async def check_hoverbrain_status() -> dict[str, Any]:
    """Check Ollama connectivity and whether HoverBrain:latest (or fallback) is available."""
    try:
        models = await list_local_models()
        names = [m.get("name", "") for m in models]
        target = settings.hoverbrain_model
        fallback = settings.hoverbrain_fallback_model

        hoverbrain_present = any(n == target or n.startswith(f"{target.split(':')[0]}:") for n in names)
        active_model = target if hoverbrain_present else (fallback if fallback in names else None)

        return {
            "ollama_connected": True,
            "ollama_url": settings.ollama_base_url,
            "configured_model": target,
            "hoverbrain_available": hoverbrain_present,
            "active_model": active_model,
            "installed_models": names,
            "vision_supported": False,  # qwen2.5:1.5b is text-only; screenshots use local OCR
        }
    except OllamaError as exc:
        return {
            "ollama_connected": False,
            "ollama_url": settings.ollama_base_url,
            "configured_model": settings.hoverbrain_model,
            "hoverbrain_available": False,
            "active_model": None,
            "installed_models": [],
            "vision_supported": False,
            "error": str(exc),
        }


async def chat_with_hoverbrain(
    messages: list[dict[str, str]],
    model: str | None = None,
    temperature: float = 0.4,
) -> dict[str, Any]:
    """Send a chat completion request to local Ollama /api/chat."""
    chosen_model = model or settings.hoverbrain_model
    url = f"{settings.ollama_base_url.rstrip('/')}/api/chat"
    payload = {
        "model": chosen_model,
        "messages": messages,
        "stream": False,
        "options": {
            "temperature": temperature,
            "num_ctx": 4096,
        },
    }

    try:
        async with httpx.AsyncClient(timeout=_timeout()) as client:
            resp = await client.post(url, json=payload)
            if resp.status_code == 404:
                raise OllamaError(
                    f"Model '{chosen_model}' not found in Ollama. Run: ollama cp {settings.hoverbrain_fallback_model} HoverBrain"
                )
            resp.raise_for_status()
            data = resp.json()
            reply = data.get("message", {}).get("content", "").strip()
            if not reply:
                raise OllamaError("Ollama returned an empty response.")
            return {
                "reply": reply,
                "model": data.get("model", chosen_model),
                "total_duration_ms": round(data.get("total_duration", 0) / 1_000_000, 1),
                "eval_count": data.get("eval_count", 0),
            }
    except httpx.ConnectError as exc:
        raise OllamaError(
            f"Cannot connect to local Ollama at {settings.ollama_base_url}."
        ) from exc
    except httpx.TimeoutException as exc:
        raise OllamaError(
            f"HoverBrain timed out after {settings.ollama_timeout_seconds}s."
        ) from exc
    except httpx.HTTPError as exc:
        raise OllamaError(f"Ollama request failed: {exc}") from exc
