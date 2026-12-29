"""Talk to any OpenAI-compatible model, falling back to the next one on failure.

Replies arrive piece by piece, so Ultron can start speaking before the model is done.
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
import time
import weakref
from collections.abc import Awaitable, Callable
from typing import Any

import httpx

from ultron import config
from ultron.config import Model

log = logging.getLogger(__name__)


class NoModel(Exception):
    """Every configured model failed."""


_clients: weakref.WeakKeyDictionary[Any, httpx.AsyncClient] = weakref.WeakKeyDictionary()
_warmed: dict[str, float] = {}


def _client() -> httpx.AsyncClient:
    """One for all requests: setting up a secure connection each time costs a few tenths of a second."""
    loop = asyncio.get_running_loop()
    if loop not in _clients:
        _clients[loop] = httpx.AsyncClient(timeout=httpx.Timeout(60, connect=5), limits=httpx.Limits(keepalive_expiry=120))
    return _clients[loop]


async def warm_up() -> None:
    """Open the connection to your first provider. Nothing is sent but a hello without your key."""
    try:
        model = _line(False)[0]
        if model.local or time.monotonic() - _warmed.get(model.host, -1e9) < 60:
            return
        _warmed[model.host] = time.monotonic()
        await _client().head(model.base_url, timeout=5)
    except (httpx.HTTPError, ValueError):
        pass  # the request itself will say what is wrong


PATIENCE = 25.0  # seconds without a first word before the next provider gets the question
REST = 60.0  # a provider that is busy or silent goes to the back of the line this long
_resting: dict[Model, float] = {}


def _line(pilot: bool) -> list[Model]:
    """Who to ask, in your order. One that just failed is asked after the others, but before Ollama."""
    now = time.monotonic()
    return sorted(config.models(pilot), key=lambda m: (m.local, _resting.get(m, 0) > now))


def _why(exc: Exception) -> str:
    """What went wrong, for the log. Never the provider's own words: they may quote your key or your question."""
    if isinstance(exc, httpx.HTTPStatusError):
        return f"error {exc.response.status_code}"
    return "no answer in time" if isinstance(exc, (TimeoutError, httpx.TimeoutException)) else type(exc).__name__


async def chat(messages: list[dict[str, Any]], tools: list[dict[str, Any]],
               on_text: Callable[[str], Awaitable[None]], pilot: bool = False, only: Model | None = None) -> dict[str, Any]:
    """One model turn. on_text gets all the text so far each time it grows. Returns the
    finished message, with content, maybe tool_calls, and which model it came from."""
    names = {t["function"]["name"] for t in tools}
    line = [only] if only else _line(pilot)  # `only`: for the exam, no one may step in
    why = ""
    again: set[Model] = set()
    start = ""  # the sentences you already heard from one that broke off
    for i, model in enumerate(line):
        headers = {"Authorization": f"Bearer {model.key}"} if model.key else {}
        ask = messages if not start else [*messages, {"role": "assistant", "content": start}, {"role": "user", "content": CARRY_ON}]
        body = {"model": model.name, "messages": ask, "stream": True}
        if tools:  # some providers refuse an empty list
            body["tools"] = tools
        raw, calls, shown = "", {}, start
        others = any(not m.local for m in line[i + 1:])
        try:
            async with asyncio.timeout(PATIENCE if others else None) as patience, _client().stream(
                "POST", f"{model.base_url}/chat/completions", json=body, headers=headers) as r:
                r.raise_for_status()
                async for text in r.aiter_lines():
                    data = text.removeprefix("data:").strip()
                    if not text.startswith("data:") or data == "[DONE]":
                        continue
                    chunk = json.loads(data)
                    if chunk.get("error"):
                        raise ValueError("error in the stream")
                    if not chunk.get("choices"):
                        continue
                    patience.reschedule(None)  # it is answering
                    delta = chunk["choices"][0].get("delta") or {}
                    for part in delta.get("tool_calls") or []:
                        _merge(calls, part)
                    if delta.get("content"):
                        raw += delta["content"]
                        now = _joined(start, speakable(raw, names))
                        if now != shown:
                            shown = now
                            await on_text(shown)
            if not raw and not calls:
                raise ValueError("empty reply")
        except (httpx.HTTPError, TimeoutError, KeyError, IndexError, TypeError, AttributeError, ValueError) as exc:
            if isinstance(exc, (httpx.RemoteProtocolError, httpx.WriteError)) and not raw and not calls and model not in again:
                again.add(model)  # the kept connection had gone stale: that says nothing about the provider
                line.insert(i + 1, model)
                continue
            log.warning("%s at %s failed: %s", model.name, model.host, _why(exc))
            why = _why(exc)
            if not only:
                _resting[model] = time.monotonic() + REST
            # Half a tool call is not a tool call: it is dropped, and was never run. Sentences you
            # already heard stay, and the next model goes on from there.
            heard = re.match(r"[\s\S]*[.!?।](?=\s|$)", shown)
            start = heard[0] if heard else ""
            continue
        _resting.pop(model, None)
        found = list(calls.values()) or written_calls(raw, names)
        return {"content": _joined(start, speakable(raw, names, final=True)), "tool_calls": found, "model": model.name}
    if start:
        return {"content": start, "tool_calls": [], "model": ""}
    raise NoModel(why)


CARRY_ON = ("(automatic) The connection broke there. The user already heard that part. Go on from exactly there "
            "without repeating any of it. If it was already complete, answer with just: (complete)")


def _joined(start: str, more: str) -> str:
    if not start:
        return more
    more = more.replace("(complete)", "").removeprefix(start).strip()
    return f"{start} {more}" if more and not "(complete)".startswith(more) else start


async def try_key(model: Model | None = None) -> str:
    """Ask the chosen AI, or this one, for one word. Returns what's wrong, or nothing."""
    model = model or config.models()[0]
    try:
        async with httpx.AsyncClient(timeout=30) as http:
            r = await http.post(f"{model.base_url}/chat/completions", headers={"Authorization": f"Bearer {model.key}"} if model.key else {},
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
