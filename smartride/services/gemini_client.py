"""Lightweight, dependency-free Gemini REST API client for Ather SmartRide.

Uses the official `generateContent` endpoint with the API key sent in the
`x-goog-api-key` HTTP header (never in query strings or logged error messages).
"""

import json
import urllib.error
import urllib.request
from typing import Any


class GeminiError(Exception):
    """Base exception for Gemini API failures."""

    http_status: int = 502
    error_type: str = "api_error"

    def __init__(self, message: str, *, retry_after: int | None = None):
        super().__init__(message)
        self.retry_after = retry_after


class GeminiConfigError(GeminiError):
    http_status = 503
    error_type = "not_configured"


class GeminiAuthError(GeminiError):
    http_status = 401
    error_type = "auth_error"


class GeminiRateLimitError(GeminiError):
    http_status = 429
    error_type = "rate_limit"


class GeminiTimeoutError(GeminiError):
    http_status = 504
    error_type = "timeout"


class GeminiModelNotFoundError(GeminiError):
    http_status = 404
    error_type = "model_not_found"


class GeminiClient:
    """Thin REST wrapper around Google Gemini `generateContent`."""

    def __init__(
        self,
        api_key: str,
        model: str = "gemini-3.5-flash-lite",
        api_base: str = "https://generativelanguage.googleapis.com/v1beta/models",
        timeout_seconds: int = 25,
    ):
        self.api_key = (api_key or "").strip()
        raw_model = (model or "gemini-3.5-flash-lite").strip()
        self.model = raw_model[len("models/"):] if raw_model.startswith("models/") else raw_model
        self.api_base = api_base.rstrip("/")
        self.timeout_seconds = timeout_seconds

    @property
    def is_configured(self) -> bool:
        return bool(self.api_key) and self.api_key != "your_gemini_api_key_here"

    def generate_chat_reply(
        self,
        system_instruction: str,
        history: list[dict[str, str]],
        user_message: str,
        *,
        temperature: float = 0.35,
        max_output_tokens: int = 900,
    ) -> dict[str, Any]:
        """Send a multi-turn conversation to Gemini and return text + metadata."""
        if not self.is_configured:
            raise GeminiConfigError(
                "GEMINI_API_KEY is not configured. Copy .env.example to .env and set your Gemini API key."
            )

        contents: list[dict[str, Any]] = []
        for turn in history:
            role = "model" if turn.get("role") == "assistant" else "user"
            text = (turn.get("content") or "").strip()
            if text:
                contents.append({"role": role, "parts": [{"text": text}]})
        contents.append({"role": "user", "parts": [{"text": user_message.strip()}]})

        payload = {
            "systemInstruction": {"parts": [{"text": system_instruction}]},
            "contents": contents,
            "generationConfig": {
                "temperature": temperature,
                "maxOutputTokens": max_output_tokens,
            },
        }

        url = f"{self.api_base}/{self.model}:generateContent"
        req = urllib.request.Request(
            url,
            data=json.dumps(payload).encode("utf-8"),
            headers={
                "Content-Type": "application/json",
                "x-goog-api-key": self.api_key,
            },
            method="POST",
        )

        try:
            with urllib.request.urlopen(req, timeout=self.timeout_seconds) as resp:
                raw_body = resp.read().decode("utf-8", errors="replace")
        except urllib.error.HTTPError as exc:
            self._raise_for_http_error(exc)
        except TimeoutError as exc:
            raise GeminiTimeoutError(
                "Gemini API request timed out. Please try again in a moment."
            ) from exc
        except urllib.error.URLError as exc:
            reason = str(exc.reason or "network error")
            if "timed out" in reason.lower():
                raise GeminiTimeoutError(
                    "Gemini API request timed out. Please try again in a moment."
                ) from exc
            raise GeminiError(
                "Could not reach the Gemini API service. Check your internet connection and try again."
            ) from exc

        return self._parse_response(raw_body)

    def _raise_for_http_error(self, exc: urllib.error.HTTPError) -> None:
        code = exc.code
        retry_after_header = exc.headers.get("Retry-After") if exc.headers else None
        retry_after = None
        if retry_after_header and retry_after_header.isdigit():
            retry_after = int(retry_after_header)

        api_msg = ""
        try:
            body = exc.read().decode("utf-8", errors="replace")
            parsed = json.loads(body)
            api_msg = str(parsed.get("error", {}).get("message", "")).strip()
        except (ValueError, OSError):
            api_msg = ""

        # Scrub key defensively if ever echoed back
        if self.api_key and api_msg:
            api_msg = api_msg.replace(self.api_key, "[REDACTED]")

        if code == 429:
            raise GeminiRateLimitError(
                "Gemini API rate limit reached. Please wait a moment and try again, or switch to the Local Demo Analyzer.",
                retry_after=retry_after or 30,
            )
        if code in (401, 403):
            raise GeminiAuthError(
                "Gemini API authentication failed. Verify that GEMINI_API_KEY in your environment or .env file is valid."
            )
        if code == 404:
            raise GeminiModelNotFoundError(
                f"Configured Gemini model '{self.model}' was not found. Check GEMINI_MODEL in your root .env file."
            )
        if code in (500, 502, 503, 504):
            raise GeminiError(
                "The Gemini API service is temporarily unavailable. Please try again shortly."
            )
        suffix = f" ({api_msg[:180]})" if api_msg else ""
        raise GeminiError(f"Gemini API returned HTTP {code}{suffix}.")

    def _parse_response(self, raw_body: str) -> dict[str, Any]:
        try:
            data = json.loads(raw_body)
        except ValueError as exc:
            raise GeminiError("Received an unreadable response from the Gemini API.") from exc

        feedback = data.get("promptFeedback") or {}
        if feedback.get("blockReason"):
            raise GeminiError(
                f"The request could not be answered due to safety filtering ({feedback['blockReason']})."
            )

        candidates = data.get("candidates") or []
        if not candidates:
            raise GeminiError("Gemini returned no response candidates. Please rephrase your question.")

        first = candidates[0]
        parts = (first.get("content") or {}).get("parts") or []
        text = "".join(p.get("text", "") for p in parts if isinstance(p, dict)).strip()
        if not text:
            finish_reason = first.get("finishReason", "UNKNOWN")
            raise GeminiError(
                f"Gemini returned an empty response (finish reason: {finish_reason})."
            )

        usage = data.get("usageMetadata") or {}
        return {
            "text": text,
            "model": self.model,
            "finish_reason": first.get("finishReason", "STOP"),
            "usage": {
                "prompt_tokens": usage.get("promptTokenCount"),
                "output_tokens": usage.get("candidatesTokenCount"),
                "total_tokens": usage.get("totalTokenCount"),
            },
        }
