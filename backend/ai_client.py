"""Async AI model client supporting OpenAI-compatible and Gemini endpoints."""

from __future__ import annotations

import json
import ssl
from typing import AsyncIterator

import httpx

try:
    import truststore
except ImportError:  # pragma: no cover
    truststore = None

from backend.config import SYSTEM_PROMPT, ProviderSettings, resolve_provider_settings


def _get_ssl_verify() -> ssl.SSLContext | bool:
    """Use the OS native certificate store when truststore is available."""
    if truststore is not None:
        return truststore.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    return True


class AIUpstreamError(RuntimeError):
    """Raised when the upstream AI API fails or returns an error response."""

    def __init__(self, message: str, status_code: int = 502) -> None:
        super().__init__(message)
        self.status_code = status_code


def _build_payload(
    messages: list[dict[str, str]],
    model: str,
    stream: bool = False,
) -> dict[str, object]:
    formatted = [{"role": "system", "content": SYSTEM_PROMPT}]
    for msg in messages:
        role = msg.get("role", "user")
        content = msg.get("content", "")
        if role in ("user", "assistant") and content:
            formatted.append({"role": role, "content": content})

    return {
        "model": model,
        "messages": formatted,
        "temperature": 0.7,
        "stream": stream,
    }


def _extract_error_detail(response: httpx.Response) -> str:
    """Safely extract an error message from an upstream API failure response."""
    try:
        data = response.json()
        if isinstance(data, list) and data:
            data = data[0]
        if isinstance(data, dict):
            err = data.get("error")
            if isinstance(err, dict) and err.get("message"):
                return str(err["message"])
            if isinstance(err, str):
                return err
            if data.get("detail"):
                return str(data["detail"])
            if data.get("message"):
                return str(data["message"])
    except Exception:
        pass
    text = response.text.strip()
    return text[:300] if text else f"Upstream HTTP {response.status_code}"


def _map_upstream_status(status_code: int) -> int:
    if status_code in (401, 403):
        return 502
    if status_code == 429:
        return 429
    if 400 <= status_code < 500:
        return 502
    return 502


def _friendly_error_message(
    settings: ProviderSettings,
    status_code: int,
    detail: str,
) -> str:
    if status_code in (401, 403):
        return (
            f"Authentication failed with {settings.provider} ({detail}). "
            "Verify your API key in the backend .env file."
        )
    if status_code == 429:
        return (
            f"Rate limit or quota exceeded on {settings.provider} ({detail}). "
            "Please wait a moment and try again."
        )
    return f"AI provider '{settings.provider}' returned an error: {detail}"


async def generate_reply(
    messages: list[dict[str, str]],
    settings: ProviderSettings | None = None,
) -> tuple[str, ProviderSettings]:
    """Send conversation history to the configured AI API and return the reply."""
    cfg = settings or resolve_provider_settings()
    endpoint = f"{cfg.base_url.rstrip('/')}/chat/completions"
    headers = {
        "Authorization": f"Bearer {cfg.api_key}",
        "Content-Type": "application/json",
    }
    payload = _build_payload(messages, cfg.model, stream=False)

    try:
        async with httpx.AsyncClient(timeout=60.0, verify=_get_ssl_verify()) as client:
            response = await client.post(endpoint, headers=headers, json=payload)
    except httpx.TimeoutException as exc:
        raise AIUpstreamError(
            f"Request to {cfg.provider} timed out. Please try again.",
            status_code=504,
        ) from exc
    except httpx.RequestError as exc:
        raise AIUpstreamError(
            f"Could not connect to {cfg.provider} ({exc}).",
            status_code=503,
        ) from exc

    if response.status_code >= 400:
        detail = _extract_error_detail(response)
        raise AIUpstreamError(
            _friendly_error_message(cfg, response.status_code, detail),
            status_code=_map_upstream_status(response.status_code),
        )

    try:
        data = response.json()
        choices = data.get("choices") or []
        content = choices[0]["message"]["content"]
    except (ValueError, KeyError, IndexError, TypeError) as exc:
        raise AIUpstreamError(
            f"Unexpected response format from {cfg.provider}.",
            status_code=502,
        ) from exc

    reply = (content or "").strip()
    if not reply:
        raise AIUpstreamError(
            f"{cfg.provider} returned an empty response.",
            status_code=502,
        )
    return reply, cfg


async def stream_reply(
    messages: list[dict[str, str]],
    settings: ProviderSettings | None = None,
) -> AsyncIterator[str]:
    """Stream text deltas from the configured AI API."""
    cfg = settings or resolve_provider_settings()
    endpoint = f"{cfg.base_url.rstrip('/')}/chat/completions"
    headers = {
        "Authorization": f"Bearer {cfg.api_key}",
        "Content-Type": "application/json",
    }
    payload = _build_payload(messages, cfg.model, stream=True)

    try:
        async with httpx.AsyncClient(timeout=90.0, verify=_get_ssl_verify()) as client:
            async with client.stream("POST", endpoint, headers=headers, json=payload) as response:
                if response.status_code >= 400:
                    await response.aread()
                    detail = _extract_error_detail(response)
                    raise AIUpstreamError(
                        _friendly_error_message(cfg, response.status_code, detail),
                        status_code=_map_upstream_status(response.status_code),
                    )

                async for line in response.aiter_lines():
                    if not line:
                        continue
                    if not line.startswith("data:"):
                        continue
                    raw = line[5:].strip()
                    if raw == "[DONE]":
                        break
                    try:
                        chunk = json.loads(raw)
                        choices = chunk.get("choices") or []
                        if not choices:
                            continue
                        delta = choices[0].get("delta") or {}
                        text = delta.get("content")
                        if text:
                            yield str(text)
                    except json.JSONDecodeError:
                        continue
    except AIUpstreamError:
        raise
    except httpx.TimeoutException as exc:
        raise AIUpstreamError(
            f"Stream from {cfg.provider} timed out. Please try again.",
            status_code=504,
        ) from exc
    except httpx.RequestError as exc:
        raise AIUpstreamError(
            f"Could not connect to {cfg.provider} ({exc}).",
            status_code=503,
        ) from exc
