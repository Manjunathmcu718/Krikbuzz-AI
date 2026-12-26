"""Shared text generation with bounded provider attempts and a local fallback."""

import asyncio
import logging
import time
from collections.abc import Callable
from urllib.parse import quote

import httpx

from .config import Settings

logger = logging.getLogger("uvicorn.error")
PROVIDER_TIMEOUT = 4.0
CHAT_URLS = {
    "mistral": "https://api.mistral.ai/v1/chat/completions",
    "openrouter": "https://openrouter.ai/api/v1/chat/completions",
}


class LLMClient:
    def __init__(self, settings: Settings, http: httpx.AsyncClient):
        self.http = http
        self.cooldowns = {}
        self.providers = (
            ("gemini", settings.gemini_api_key, settings.gemini_model),
            ("mistral", settings.mistral_api_key, settings.mistral_model),
            ("openrouter", settings.openrouter_api_key, settings.openrouter_model),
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
            if self.cooldowns.get(name, 0) > time.monotonic():
                continue
            if not key.strip() or not model.strip():
                logger.info("LLM %s skipped (unconfigured)", name)
                continue
            try:
                # Bound the whole attempt, even if a provider trickles response bytes.
                async with asyncio.timeout(PROVIDER_TIMEOUT):
                    text = await self._request(
                        name, key.strip(), model.strip(), system, prompt, temperature
                    )
                if not text or (validate and not validate(text)):
                    logger.warning("LLM %s returned an invalid answer (%s)", name, "empty" if not text else "validation")
                    continue
            except (TimeoutError, httpx.TimeoutException):
                logger.warning("LLM %s timeout", name)
            except httpx.HTTPStatusError as exc:
                logger.warning("LLM %s HTTP %d", name, exc.response.status_code)
                if exc.response.status_code in (429, 503):
                    self.cooldowns[name] = time.monotonic() + 30.0
            except Exception:
                # Exception strings and response bodies can contain sensitive data.
                logger.warning("LLM %s request or response failed", name)
            else:
                logger.info("LLM %s answered", name)
                return text

        logger.info("LLM using local fallback")
        try:
            return fallback()
        except Exception:
            logger.warning("LLM local fallback failed")
            return ""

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
