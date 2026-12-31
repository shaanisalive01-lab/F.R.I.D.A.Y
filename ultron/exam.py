"""The exam: requests the way people say them, with the right answer for each. It shows whether a change made Ultron better, and
which free AI understands best. Nothing is ever carried out: only what the AI would have done is compared."""

from __future__ import annotations

import asyncio
import re
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

DATA = Path(__file__).parent / "data"


@dataclass
class Question:
    said: str
    tools: tuple[str, ...]  # any of these; ("-",) is just talking, ("?",) is asking back
    details: dict[str, list[str]] = field(default_factory=dict)
    earlier: tuple[str, str] | None = None
    part: str = ""
    mine: bool = False  # from one of your own corrections


def questions(text: str | None = None) -> list[Question]:
    out, part = [], ""
    for line in (text if text is not None else (DATA / "exam.txt").read_text(encoding="utf-8")).splitlines():
        if line.startswith("## "):
            part = line[3:].strip()
        if not line.strip() or line.startswith("#"):
            continue
        right, _, said = line.partition(" | ")
        tool, *details = right.split()
        earlier = None
        if m := re.match(r"\[earlier: (.+?) / (.+?)\] ", said):
            earlier, said = (m[1], m[2]), said[m.end():]
        out.append(Question(said.strip(), tuple(tool.split("/")), {k: v.replace("_", " ").split("/") if k != "action" else v.split("/") for k, _, v in (d.partition("~") for d in details)}, earlier, part))
    return out


def right(q: Question, calls: list[tuple[str, dict[str, Any]]], answer: str) -> bool:
    """Whether this is what should have happened."""
    from ultron.tools import TOOLS

    acts = [(n, a) for n, a in calls if n not in ("offer_next_step", "more_abilities")]
    if q.tools == ("-",):
        return bool(answer.strip()) and not acts
    if q.tools == ("?",):
        return "?" in answer and not any(TOOLS[n].effect for n, _ in acts if n in TOOLS)
    if not acts or acts[0][0] not in q.tools:
        return False
    name, args = acts[0]
    known = TOOLS[name].params or (TOOLS[name].raw or {}).get("properties", {})
    for key, words in q.details.items():
        if key not in known:
            continue  # it belongs to the other tool that would have been fine
        value = args.get(key)
        if isinstance(value, (int, float)) or key in ("minutes", "in_minutes", "percent", "people"):
            try:
                if not any(abs(float(value) - float(w)) < 0.01 for w in words):
                    return False
            except (TypeError, ValueError):
                return False
        elif not any(w.lower() in str(value or "").lower().replace("_", " ") or w.lower() in str(value or "").lower() for w in words):
            return False
    return True


# -- taking it --


def wanted(q: Question) -> str:
    names = {"-": "just an answer", "?": "a question back"}
    details = ", ".join(f"{k}: {v[0]}" for k, v in q.details.items())
    return " or ".join(names.get(t, t) for t in q.tools) + (f" ({details})" if details else "")

FACTS = "The user studies biology and has a brother, Arjun. Their city is Pune."
NOW = "Right now the app in front is chrome, music or a video is playing. Words like it, that or this app mean these.\n"
GOES_ON = {"open_app", "arrange_window", "point_at", "control_screen"}  # when these find nothing, the AI has a look
state: dict[str, Any] = {"running": False, "done": 0, "of": 0, "results": [], "problem": ""}
_stop = False


def without_ai(q: Question) -> list[tuple[str, dict[str, Any]]] | str | None:
    """What Ultron does with it before any AI is asked."""
    from ultron import instant

    quick = instant.match(q.said)
    if isinstance(quick, str):
        return quick
    if quick and not (quick[0] in GOES_ON and not right(q, [quick], "")):
        return [quick]
    if (look := instant.lookup(q.said)) and right(q, [look], ""):
        return [look]
    return None


async def ask(q: Question, model: Any) -> tuple[list[tuple[str, dict[str, Any]]], str]:
    """What this AI would do. Nothing is done."""
    import json

    from ultron import abilities, brain, llm, tools

    fit = abilities.fitting(q.said, q.earlier[0] if q.earlier else "")
    messages = [{"role": "system", "content": brain.instructions(FACTS, "", NOW + abilities.hint(q.said))}]
    if q.earlier:
        messages += [{"role": "user", "content": q.earlier[0]}, {"role": "assistant", "content": q.earlier[1]}]
    messages.append({"role": "user", "content": q.said})

    async def nothing(_text: str) -> None:
        pass

    for _ in range(2):
        shown = [t.schema() for t in tools.TOOLS.values() if not t.app and (not fit or t.name in fit)] + [brain.OFFER] + ([abilities.MORE] if fit else [])
        msg = await asyncio.wait_for(llm.chat(messages, shown, nothing, only=model), 60)
        calls = []
        for c in msg.get("tool_calls") or []:
            try:
                args = json.loads(c["function"].get("arguments") or "{}")
            except ValueError:
                args = {}
            name = next((n for n in tools.TOOLS if n.lower() == c["function"]["name"].lower()), c["function"]["name"])
            calls.append((name, tools.TOOLS[name].tidy(args) if name in tools.TOOLS and isinstance(args, dict) else args if isinstance(args, dict) else {}))
        if not (fit and any(n == "more_abilities" for n, _ in calls)):
            break
        fit = None  # it asked for the rest
    return calls, msg.get("content") or ""


async def take(providers: list[str] | None = None, tell: Callable[[], None] = lambda: None, some: list[Question] | None = None, pause: float = 1.5) -> list[dict[str, Any]]:
    """Every question for each provider's model. Rests when a free one has had enough."""
    from ultron import config, lessons, llm

    global _stop
    _stop = False
    every = some if some is not None else questions() + lessons.questions()
    models = [m for m in config.models() if (not m.local if any(not x.local for x in config.models()) else True)]
    models = [m for i, m in enumerate(models) if m.base_url not in {x.base_url for x in models[:i]}]  # one for each provider, not its backup too
    if providers:
        urls = {config.address(p) for p in providers if p in config.PROVIDERS}
        models = [m for m in models if m.base_url in urls]
    state.update(running=True, done=0, of=len(every) * len(models), results=[], problem="")
    try:
        for model in models:
            score = {"model": model.name, "host": model.host, "right": 0, "asked": 0, "without_ai": 0, "seconds": [], "wrong": [], "parts": {}, "silent": 0}
            state["results"].append(score)
            wait, in_a_row = pause, 0
            for q in every:
                if _stop:
                    return state["results"]
                state["done"] += 1
                got = await asyncio.to_thread(without_ai, q)
                if got is not None:
                    calls, answer = ([], got) if isinstance(got, str) else (got, "")
                    score["without_ai"] += 1
                else:
                    calls = None
                    for attempt in range(3):
                        await asyncio.sleep(wait)
                        began = time.monotonic()
                        try:
                            calls, answer = await ask(q, model)
                            score["seconds"].append(time.monotonic() - began)
                            break
                        except (llm.NoModel, TimeoutError) as exc:
                            state["problem"] = f"{model.host}: {exc or 'no answer in time'}"
                            if "401" in str(exc) or "403" in str(exc):
                                break
                            if "429" in str(exc):  # a free limit: go slower from here on
                                wait = min(12, wait * 1.6 + 1)
                            await asyncio.sleep(min(30, pause * 8 * (attempt + 1)))
                    if calls is None:
                        score["silent"] += 1
                        in_a_row += 1
                        if in_a_row >= 4:  # used up, or down
                            break
                        continue
                    in_a_row = 0
                ok = right(q, calls, answer)
                score["asked"] += 1
                score["right"] += ok
                part = score["parts"].setdefault(q.part, [0, 0])
                part[0] += ok
                part[1] += 1
                if not ok:
                    score["wrong"].append({"said": q.said, "wanted": wanted(q), "mine": q.mine,
                                           "got": ", ".join(f"{n} {a}" for n, a in calls)[:160] or f"said: {answer[:120]}"})
                tell()
    finally:
        state["running"] = False
    return state["results"]


def stop() -> None:
    global _stop
    _stop = True


def summary(results: list[dict[str, Any]], shared: bool = False) -> str:
    """In words. `shared` leaves out what you said yourself."""
    import statistics

    out = []
    for s in results:
        if not s["asked"]:
            out.append(f"{s['model']} at {s['host']}: gave no answers. {state['problem']}")
            continue
        speed = f", usually {statistics.median(s['seconds']):.1f} s" if s["seconds"] else ""
        out += [f"{s['model']} at {s['host']}: {s['right']} of {s['asked']} right ({100 * s['right'] / s['asked']:.0f}%){speed}. {s['without_ai']} needed no AI."
                + (f" {s['silent']} got no answer." if s["silent"] else ""),
                "  " + ", ".join(f"{p or 'other'} {a}/{b}" for p, (a, b) in s["parts"].items())]
        for w in s["wrong"]:
            out.append("  wrong: one of your own corrections" if shared and w["mine"] else f"  wrong: \"{w['said']}\" wanted {w['wanted']}, got {w['got']}")
    return "\n".join(out)
