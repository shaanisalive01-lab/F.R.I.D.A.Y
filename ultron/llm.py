"""Talk to any OpenAI-compatible model, falling back to the next one on failure.

Replies arrive piece by piece, so Ultron can start speaking before the model is done.
"""

from __future__ import annotations

import json
import logging
import re
from collections.abc import Awaitable, Callable
from typing import Any

import httpx

from ultron import config

log = logging.getLogger(__name__)


class NoModel(Exception):
    """Every configured model failed."""


async def chat(messages: list[dict[str, Any]], tools: list[dict[str, Any]],
               on_text: Callable[[str], Awaitable[None]], pilot: bool = False) -> dict[str, Any]:
    """One model turn. on_text gets all the text so far each time it grows. Returns the
    finished message, with content and maybe tool_calls."""
    names = {t["function"]["name"] for t in tools}
    for model in config.models(pilot):
        headers = {"Authorization": f"Bearer {model.key}"} if model.key else {}
        body = {"model": model.name, "messages": messages, "stream": True}
        if tools:  # some providers refuse an empty list
            body["tools"] = tools
        raw, calls, shown = "", {}, ""
        try:
            async with httpx.AsyncClient(timeout=httpx.Timeout(60, connect=5)) as http, http.stream(
                "POST", f"{model.base_url}/chat/completions", json=body, headers=headers) as r:
                r.raise_for_status()
                async for line in r.aiter_lines():
                    data = line.removeprefix("data:").strip()
                    if not line.startswith("data:") or data == "[DONE]":
                        continue
                    chunk = json.loads(data)
                    if chunk.get("error"):
                        raise ValueError(str(chunk["error"])[:200])
                    if not chunk.get("choices"):
                        continue
                    delta = chunk["choices"][0].get("delta") or {}
                    for part in delta.get("tool_calls") or []:
                        _merge(calls, part)
                    if delta.get("content"):
                        raw += delta["content"]
                        text = speakable(raw, names)
                        if text != shown:
                            shown = text
                            await on_text(shown)
            if not raw and not calls:
                raise ValueError("empty reply")
        except (httpx.HTTPError, KeyError, IndexError, TypeError, ValueError) as exc:
            log.warning("%s failed: %s", model.name, exc)
            if not shown:  # nothing said yet, so another model can start over unnoticed
                continue
            calls = {}  # half a tool call is not a tool call
        found = list(calls.values()) or written_calls(raw, names)
        return {"content": speakable(raw, names, final=True), "tool_calls": found}
    raise NoModel


async def try_key() -> str:
    """Ask the chosen AI for one word. Returns what's wrong, or nothing."""
    model = config.models()[0]
    try:
        async with httpx.AsyncClient(timeout=30) as http:
            r = await http.post(f"{model.base_url}/chat/completions", headers={"Authorization": f"Bearer {model.key}"},
                                json={"model": model.name, "messages": [{"role": "user", "content": "Say ok."}]})
    except httpx.HTTPError:
        return f"Saved, but I couldn't reach {model.host}. Check your internet."
    if r.status_code in (401, 403):
        return f"{model.host} says this key isn't valid. Copy it again."
    if r.status_code == 429:
        return "The key works, but its free or paid limit is used up for now."
    return "" if r.status_code < 400 else f"Saved, but {model.host} answered with error {r.status_code}."


def _merge(calls: dict[Any, dict[str, Any]], part: dict[str, Any]) -> None:
    """Tool calls come in fragments: the name first, then the arguments bit by bit."""
    key = part.get("index", len(calls))
    call = calls.setdefault(key, {"id": f"call_{key}", "type": "function", "function": {"name": "", "arguments": ""}})
    call["id"] = part.get("id") or call["id"]
    fn = part.get("function") or {}
    call["function"]["name"] += fn.get("name") or ""
    call["function"]["arguments"] += fn.get("arguments") or ""


# Small models sometimes write a tool call out as text instead of making it. These are the
# common spellings: they are run as real calls, and never shown or spoken.
_TAGGED = re.compile(r"<tool_call>\s*(\{.*?\})\s*(?:</tool_call>|$)", re.S)
_FUNCTION = re.compile(r"<function=(\w+)>(.*?)(?:</function>|$)", re.S)
_PARAMETER = re.compile(r"<parameter=(\w+)>\s*(.*?)\s*</parameter>", re.S)
_BARE = re.compile(r"\b(\w+)\s*(\{.*\})", re.S)
_THINKING = re.compile(r"<think(?:ing)?>.*?(?:</think(?:ing)?>|$)", re.S)


def written_calls(text: str, names: set[str]) -> list[dict[str, Any]]:
    text, found = _THINKING.sub("", text), []
    for m in _TAGGED.finditer(text):
        try:
            d = json.loads(m[1])
            found.append((d.get("name"), d.get("arguments") or d.get("parameters") or {}))
        except ValueError:
            continue
    found += [(m[1], dict(_PARAMETER.findall(m[2]))) for m in _FUNCTION.finditer(text)]
    if not found and (m := _BARE.search(text)) and m[1] in names:
        try:
            found.append((m[1], json.loads(m[2])))
        except ValueError:
            pass
    return [
        {"id": f"text_{i}", "type": "function",
         "function": {"name": n, "arguments": a if isinstance(a, str) else json.dumps(a)}}
        for i, (n, a) in enumerate(found) if n in names]


def speakable(raw: str, names: set[str], final: bool = False) -> str:
    """The part of the reply meant for a person. While it is still arriving, anything that
    may turn into a written-out tool call is held back."""
    text = _THINKING.sub("", raw)
    text = re.split(r"<(?:tool_call|function)\b", text)[0]
    m = re.search(r"\b(" + "|".join(map(re.escape, sorted(names))) + r")\s*(\{|$)", text) if names else None
    if m and (m[2] or not final) and "_" in m[1] + ("_" if m[2] else ""):
        text = text[:m.start()]
    if not final:
        text = re.sub(r"<[^>]*$", "", text)
    return text.strip()
