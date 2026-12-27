"""Shared text generation with bounded provider attempts and a local fallback."""

import asyncio
import logging
import re
import time
from collections.abc import Callable
from email.utils import parsedate_to_datetime
from urllib.parse import quote

import httpx

from .config import Settings

logger = logging.getLogger("uvicorn.error")
PROVIDER_TIMEOUT = 4.0
MAX_IN_FLIGHT = 3
CHAT_URLS = {
    "mistral": "https://api.mistral.ai/v1/chat/completions",
    "openrouter": "https://openrouter.ai/api/v1/chat/completions",
    "groq": "https://api.groq.com/openai/v1/chat/completions",
}


def retry_delay(response: httpx.Response) -> float:
    """Respect both HTTP forms of Retry-After, including a provider's longer quota window."""
    header = response.headers.get("Retry-After", "").strip()
    if header.isdigit():
        return max(1, float(header))
    if header:
        try:
            return max(1, parsedate_to_datetime(header).timestamp() - time.time())
        except (TypeError, ValueError, OverflowError):
            pass
    # Gemini can return a structured retry delay instead of an HTTP header.
    try:
        for item in response.json()["error"]["details"]:
            if item.get("@type") == "type.googleapis.com/google.rpc.RetryInfo":
                delay = re.fullmatch(r"(\d+(?:\.\d+)?)s", item["retryDelay"])
                if delay:
                    return max(1, float(delay[1]))
    except (KeyError, ValueError, TypeError, AttributeError):
        pass
    return 30.0


class LLMClient:
    def __init__(self, settings: Settings, http: httpx.AsyncClient):
        self.http = http
        self.cooldowns = {}
        self.in_flight = {}
        self.providers = (
            ("gemini", settings.gemini_api_key, settings.gemini_model),
            ("mistral", settings.mistral_api_key, settings.mistral_model),
            ("openrouter", settings.openrouter_api_key, settings.openrouter_model),
            ("groq", settings.groq_api_key, settings.groq_model),
        )

    async def complete(
        self,
        system: str,
        prompt: str,
        *,
        fallback: Callable[[], str],
        temperature: float = 0,
        validate: Callable[[str], bool] | None = None,
    ) -> str:
        for name, key, model in self.providers:
            if not key.strip() or not model.strip():
                continue
            if self.cooldowns.get(name, 0) > time.monotonic():
                continue
            # No queue behind a slow provider. Another provider may still have capacity.
            if self.in_flight.get(name, 0) >= MAX_IN_FLIGHT:
                continue
            self.in_flight[name] = self.in_flight.get(name, 0) + 1
            try:
                # Bound the whole attempt, even if a provider trickles response bytes.
                async with asyncio.timeout(PROVIDER_TIMEOUT):
                    text = await self._request(
                        name, key.strip(), model.strip(), system, prompt, temperature
                    )
                if not text or (validate and not validate(text)):
                    logger.warning("LLM %s returned an invalid answer (%s)", name, "empty" if not text else "validation")
                    continue
            except (TimeoutError, httpx.TransportError) as exc:
                reason = "timeout" if isinstance(exc, (TimeoutError, httpx.TimeoutException)) else "transport error"
                self._pause(name, 5)
                logger.warning("LLM %s %s", name, reason)
            except httpx.HTTPStatusError as exc:
                status = exc.response.status_code
                logger.warning("LLM %s HTTP %d", name, status)
                if status == 429 or status >= 500:
                    self._pause(name, retry_delay(exc.response))
                elif status in (401, 403, 404):
                    self._pause(name, 300)
            except Exception:
                # Exception strings and response bodies can contain sensitive data.
                logger.warning("LLM %s request or response failed", name)
            else:
                logger.info("LLM %s answered", name)
                return text
            finally:
                self.in_flight[name] -= 1

        logger.info("LLM using local fallback")
        try:
            return fallback()
        except Exception:
            logger.warning("LLM local fallback failed")
            return ""

    def _pause(self, name, seconds):
        # A second in-flight failure must not shorten an existing quota pause.
        self.cooldowns[name] = max(self.cooldowns.get(name, 0), time.monotonic() + seconds)

    async def _request(self, name, key, model, system, prompt, temperature) -> str:
        if name == "gemini":
            model_id = quote(model.removeprefix("models/"), safe="")
            url = f"https://generativelanguage.googleapis.com/v1beta/models/{model_id}:generateContent"
            headers = {"x-goog-api-key": key}
            body = {
                "systemInstruction": {"parts": [{"text": system}]},
                "contents": [{"role": "user", "parts": [{"text": prompt}]}],
                "generationConfig": {"temperature": temperature},
            }
        else:
            url = CHAT_URLS[name]
            headers = {"Authorization": f"Bearer {key}"}
            body = {
                "model": model,
                "messages": [
                    {"role": "system", "content": system},
                    {"role": "user", "content": prompt},
                ],
                "temperature": temperature,
            }

        response = await self.http.post(url, headers=headers, json=body, timeout=PROVIDER_TIMEOUT)
        response.raise_for_status()
        data = response.json()
        if name == "gemini":
            parts = data["candidates"][0]["content"]["parts"]
            return "".join(part.get("text", "") for part in parts if not part.get("thought")).strip()
        return data["choices"][0]["message"]["content"].strip()
