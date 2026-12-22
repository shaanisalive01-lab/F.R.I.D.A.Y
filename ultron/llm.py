"""Talk to any OpenAI-compatible model, falling back to the next one on failure."""

from __future__ import annotations

import logging
from typing import Any

import httpx

from ultron import config

log = logging.getLogger(__name__)


class NoModel(Exception):
    """Every configured model failed."""


async def chat(messages: list[dict[str, Any]], tools: list[dict[str, Any]]) -> dict[str, Any]:
    """One model turn. Returns the assistant message, with content and maybe tool_calls."""
    for model in config.models():
        headers = {"Authorization": f"Bearer {model.key}"} if model.key else {}
        body = {"model": model.name, "messages": messages, "tools": tools}
        try:
            async with httpx.AsyncClient(timeout=httpx.Timeout(60, connect=5)) as http:
                r = await http.post(f"{model.base_url}/chat/completions", json=body, headers=headers)
                r.raise_for_status()
                return r.json()["choices"][0]["message"]
        except (httpx.HTTPError, KeyError, IndexError, ValueError) as exc:
            log.warning("%s failed: %s", model.name, exc)
    raise NoModel
