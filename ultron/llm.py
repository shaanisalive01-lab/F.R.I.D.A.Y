"""Talk to any OpenAI-compatible model, falling back to the next one on failure.

Replies arrive piece by piece, so Ultron can start speaking before the model is done.
"""

from __future__ import annotations

import asyncio
import collections
import json
import logging
import os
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
    """Open the connection to your first providers. Nothing is sent but a hello without your key."""
    try:
        for model in _line(False)[:2]:  # the second one may be asked too, when the first is slow
            if not model.local and time.monotonic() - _warmed.get(model.host, -1e9) >= 60:
                _warmed[model.host] = time.monotonic()
                await _client().head(model.base_url, timeout=5)
    except (httpx.HTTPError, ValueError):
        pass  # the request itself will say what is wrong


PATIENCE = 25.0  # seconds without a first word before the next provider gets the question
REST = 60.0  # a provider that is busy or silent goes to the back of the line this long
SHORT_REST = 20.0
_resting: dict[Model, float] = {}
_silent: dict[Model, int] = {}  # how often in a row a model said nothing at all


def _line(pilot: bool) -> list[Model]:
    """Who to ask, in your order. One that just failed is asked after the others, but before Ollama."""
    now = time.monotonic()
    return sorted(config.models(pilot), key=lambda m: (m.local, _resting.get(m, 0) > now))


def _why(exc: Exception) -> str:
    """What went wrong, for the log. Never the provider's own words: they may quote your key or your question."""
    if isinstance(exc, httpx.HTTPStatusError):
        return f"error {exc.response.status_code}"
    return "no answer in time" if isinstance(exc, (TimeoutError, httpx.TimeoutException)) else type(exc).__name__


HEDGE = 4.0  # seconds without a word before the next provider is asked as well; the first to answer is used
SOONEST = 1.2  # with a provider that is usually quick, it is less, down to this
_waits: dict[Model, collections.deque[float]] = {}  # how long each took to say its first word, lately
# Thinking before every answer is what makes small models slow. How each provider is told not to; a model that refuses this is asked without it.
_DIRECT = {"integrate.api.nvidia.com": {"chat_template_kwargs": {"enable_thinking": False}}, "openrouter.ai": {"reasoning": {"effort": "none"}},
           "generativelanguage.googleapis.com": {"reasoning_effort": "minimal"}, "api.groq.com": {"reasoning_effort": "low"},
           "api.deepseek.com": {"thinking": {"type": "disabled"}}, "api.z.ai": {"thinking": {"type": "disabled"}}}
_refuses: set[Model] = set()
_BROKEN = (httpx.HTTPError, TimeoutError, KeyError, IndexError, TypeError, AttributeError, ValueError)


def _patience(model: Model) -> float:
    """How long to wait for this one alone: half as long again as it takes nine times out of ten."""
    seen = sorted(_waits.get(model, ()))
    return min(HEDGE, max(SOONEST, 1.5 * seen[int(0.9 * (len(seen) - 1))])) if len(seen) >= 8 else HEDGE


def _direct(model: Model) -> dict[str, Any]:
    if model in _refuses or os.environ.get("ULTRON_THINK") == "1":
        return {}
    return {"reasoning_effort": "none"} if model.local else _DIRECT.get(model.host, {})


class _Ask:
    """One question to one provider, in a task of its own, so that two can be asked at the same time."""

    def __init__(self, model: Model, body: dict[str, Any], patience: float | None) -> None:
        self.model, self.body, self.patience = model, {"model": model.name, **body}, patience
        self.began = time.monotonic()
        self.said: asyncio.Queue[Any] = asyncio.Queue()  # pieces of the answer, then None, or what went wrong
        self.task = asyncio.create_task(self._run())
        self.first = asyncio.create_task(self._first())

    async def _run(self) -> None:
        again = False
        while True:
            extra, heard = _direct(self.model), False
            try:
                headers = {"Authorization": f"Bearer {self.model.key}"} if self.model.key else {}
                async with asyncio.timeout(self.patience) as patience, _client().stream(
                    "POST", f"{self.model.base_url}/chat/completions", json={**self.body, **extra}, headers=headers) as r:
                    if extra and r.status_code in (400, 422):
                        _refuses.add(self.model)
                        continue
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
                        heard = True
                        self.said.put_nowait(chunk["choices"][0].get("delta") or {})
                self.said.put_nowait(None)
            except _BROKEN as exc:
                if isinstance(exc, (httpx.RemoteProtocolError, httpx.WriteError)) and not heard and not again:
                    again = True  # the kept connection had gone stale: that says nothing about the provider
                    continue
                self.said.put_nowait(exc)
            return

    async def next(self) -> dict[str, Any] | None:
        piece = await self.said.get()
        if isinstance(piece, BaseException):
            raise piece
        return piece

    async def _first(self) -> dict[str, Any]:
        """The first piece that is really part of the answer, not of its thinking."""
        while (piece := await self.next()) is not None:
            if piece.get("content") or piece.get("tool_calls"):
                _waits.setdefault(self.model, collections.deque(maxlen=40)).append(time.monotonic() - self.began)
                return piece
        raise ValueError("empty reply")

    def stop(self) -> None:
        self.first.cancel()
        self.task.cancel()


def _gave_up(model: Model, exc: BaseException, rest: bool) -> str:
    log.warning("%s at %s failed: %s", model.name, model.host, _why(exc))
    why = _why(exc)
    if rest:
        _silent[model] = _silent.get(model, 0) + 1 if why == "no answer in time" else 0
        # A used-up limit is over soon, and then the good one should be back. One that gives no answer at all, again and again, only costs you time.
        _resting[model] = time.monotonic() + (SHORT_REST if why == "error 429" else min(REST * 4 ** max(0, _silent[model] - 1), 1800))
    return why


AGAIN = 0.4  # seconds before the only provider is asked once more
_HICCUP = {500, 502, 503, 504, 520, 522, 524}


def _hiccup(exc: BaseException) -> bool:
    """Trouble at the other side that is often over a moment later. Not a wrong key, and not a limit that is used up."""
    return exc.response.status_code in _HICCUP if isinstance(exc, httpx.HTTPStatusError) else isinstance(exc, (httpx.ConnectError, httpx.RemoteProtocolError, httpx.ReadError))


def sorry(why: str) -> str:
    """What to say when nobody answered."""
    if why in ("error 401", "error 403"):
        return "Your AI provider didn't accept the key. Look at it in the AI tab of my window."
    if why == "error 429":
        return "Your AI has had too many questions for the moment. Try again in a minute, or add a second free one in the AI tab, so it can take over."
    if why.startswith("error 5") or why == "no answer in time":
        return "Your AI provider has trouble just now. Try again in a minute, or add a second free one in the AI tab, so it can take over."
    return "I can't reach an AI model. Check your internet, and your key in the AI tab of my window."


async def chat(messages: list[dict[str, Any]], tools: list[dict[str, Any]],
               on_text: Callable[[str], Awaitable[None]], pilot: bool = False, only: Model | None = None) -> dict[str, Any]:
    """One model turn. on_text gets all the text so far each time it grows. Returns the
    finished message, with content, maybe tool_calls, and which model it came from."""
    names = {t["function"]["name"] for t in tools}
    line = [only] if only else _line(pilot)  # `only`: for the exam, no one may step in
    why = start = ""  # start: the sentences you already heard from one that broke off
    asked: list[_Ask] = []
    twice = bool(only)  # with nobody else to step in, the last one is asked a second time after a hiccup
    try:
        while line or asked:
            # The local model is only for when nobody else can: it would slow down the whole computer.
            if line and not (asked and line[0].local):
                model = line.pop(0)
                body: dict[str, Any] = {"stream": True, "messages": messages if not start else [
                    *messages, {"role": "assistant", "content": start}, {"role": "user", "content": CARRY_ON}]}
                if tools:  # some providers refuse an empty list
                    body["tools"] = tools
                asked.append(_Ask(model, body, PATIENCE if any(not m.local for m in line) else None))
            await asyncio.wait({a.first for a in asked}, timeout=_patience(asked[-1].model) if line and not line[0].local else None, return_when=asyncio.FIRST_COMPLETED)
            winner = None
            for a in [a for a in asked if a.first.done()]:
                if exc := a.first.exception():
                    asked.remove(a)
                    a.stop()
                    if not isinstance(exc, _BROKEN):
                        raise exc
                    said = _gave_up(a.model, exc, not only)
                    why = why if a.model.local and why else said
                    if not twice and not a.model.local and not asked and all(m.local for m in line) and _hiccup(exc):
                        twice = True
                        await asyncio.sleep(AGAIN)
                        line.insert(0, a.model)
                else:
                    winner = winner or a
            if not winner:
                continue
            for a in asked:
                if a is not winner:
                    a.stop()
                    if asked.index(a) < asked.index(winner):  # it had a head start and still lost: the next questions go to the fast one
                        log.info("%s at %s was slower", a.model.name, a.model.host)
                        _resting[a.model] = time.monotonic() + REST
                    elif not start:
                        line.insert(0, a.model)  # still there in case the winner breaks off
            asked = [winner]
            raw, calls, shown = "", {}, start
            piece: dict[str, Any] | None = winner.first.result()
            try:
                while piece is not None:
                    for part in piece.get("tool_calls") or []:
                        _merge(calls, part)
                    if piece.get("content"):
                        raw += piece["content"]
                        now = _joined(start, speakable(raw, names))
                        if now != shown:
                            shown = now
                            await on_text(shown)
                    piece = await winner.next()
            except _BROKEN as exc:
                why = _gave_up(winner.model, exc, not only)
                asked = []
                winner.stop()
                # Half a tool call is not a tool call: it is dropped, and was never run. Sentences you
                # already heard stay, and the next model goes on from there.
                heard = re.match(r"[\s\S]*[.!?।](?=\s|$)", shown)
                start = heard[0] if heard else ""
                continue
            _resting.pop(winner.model, None)
            _silent.pop(winner.model, None)
            found = list(calls.values()) or written_calls(raw, names)
            return {"content": _joined(start, speakable(raw, names, final=True)), "tool_calls": found, "model": winner.model.name}
    finally:
        for a in asked:
            a.stop()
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


# Names of models change. These providers are asked which ones they have, so an old name in here does no harm.
# Not the ones that sell and give away models side by side: a pick of mine could cost you money there.
_ASK_WHICH = {"groq", "mistral", "deepseek", "own"}
_NO_CHAT = re.compile(r"embed|whisper|tts|speech|audio|voice|guard|moderation|ocr|image|rerank|transcri|vision|prompt|safety", re.I)
_QUICK = re.compile(r"flash|small|mini|instant|lite|fast|\b(?:[1-3]?\d)b\b", re.I)


async def find_model(provider: str) -> None:
    """Pick a model this provider really has, when the usual one is gone or none was named."""
    if provider not in _ASK_WHICH:
        return
    model = config.models()[0]
    try:
        async with httpx.AsyncClient(timeout=15) as http:
            r = await http.get(f"{model.base_url}/models", headers={"Authorization": f"Bearer {model.key}"} if model.key else {})
        ids = [i for x in r.json()["data"] if re.fullmatch(r"[\x21-\x7e]{1,120}", i := str(x["id"]))] if r.status_code == 200 else []
    except (httpx.HTTPError, ValueError, KeyError, TypeError):
        return
    if not ids or model.name in ids or (provider == "own" and model.name):
        return
    chat = [i for i in ids if not _NO_CHAT.search(i)] or ids
    config.write_env({f"{provider.upper()}_MODEL": next((i for i in chat if _QUICK.search(i)), chat[0])})


async def try_key(model: Model | None = None) -> str:
    """Ask the chosen AI, or this one, for one word. Returns what's wrong, or nothing."""
    model = model or config.models()[0]
    if not model.name:
        return "Saved, but I couldn't find out which models are there. Fill in the name of one."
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
