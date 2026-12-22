"""Table booking: on a known booking site when the place has one, otherwise by phone."""

from __future__ import annotations

import logging
import re
import webbrowser
from datetime import datetime
from typing import Any
from urllib.parse import quote_plus, urlsplit

import phonenumbers

from ultron import calls
from ultron.tools import ToolError, spoken_time, tool

log = logging.getLogger(__name__)
# A name ending in a dot is used with many country endings (opentable.com, opentable.co.uk).
SITES = ("opentable.", "resy.com", "sevenrooms.com", "exploretock.com", "thefork.", "quandoo.", "eazydiner.com", "dineout.co.in",
         "zomato.com", "swiggy.com", "tablecheck.com", "chope.co", "bookatable.", "designmynight.com", "covermanager.com")


def known_site(url: str) -> bool:
    host = urlsplit(url).hostname or ""
    return urlsplit(url).scheme == "https" and any(re.search(
        rf"(?:^|\.){re.escape(s)}{r'(?:com|[a-z]{2}|com?[.][a-z]{2})' if s.endswith('.') else ''}$", host) for s in SITES)


def _words(name: str) -> set[str]:
    return set(re.findall(r"\w{3,}", name.lower())) - {"the", "restaurant", "cafe", "bar", "and"} or {name.lower()}


def find(restaurant: str, city: str) -> dict[str, str]:
    """A booking page on a site we know, and a phone number with where it came from."""
    from ddgs import DDGS

    words, out, hits = _words(restaurant), {"page": "", "phone": "", "source": ""}, []
    for q in (f"{restaurant} {city} book a table", f"{restaurant} {city} phone number"):
        try:
            hits += DDGS(timeout=10).text(q, max_results=8)
        except Exception:
            log.info("Search failed for %r", q, exc_info=True)
    about = [h for h in hits if words <= set(re.findall(r"\w{3,}", f"{h['title']} {h['href']}".lower()))]
    for h in about:
        if not out["page"] and known_site(h["href"]):
            out["page"] = h["href"]
    mine = calls.owner()["phone"]
    region = phonenumbers.region_code_for_number(phonenumbers.parse(mine)) if mine else None
    counts: dict[str, list[str]] = {}
    for h in about:
        for m in phonenumbers.PhoneNumberMatcher(h["body"], region):
            counts.setdefault(phonenumbers.format_number(m.number, phonenumbers.PhoneNumberFormat.E164), []).append(urlsplit(h["href"]).hostname or "")
    if counts:  # the number most pages agree on
        out["phone"], where = max(counts.items(), key=lambda kv: len(set(kv[1])))
        out["source"] = where[0]
    return out


def check(restaurant: str, start: str, people: float) -> datetime:
    try:
        when = datetime.fromisoformat(start)
    except ValueError:
        raise ToolError("What day and time should I book?") from None
    if when <= datetime.now():
        raise ToolError("That time has already passed.")
    if not 1 <= people <= 30 or people != int(people):
        raise ToolError("For how many people?")
    if not restaurant.strip():
        raise ToolError("Which restaurant?")
    if not calls.owner()["name"]:
        raise ToolError("What name should I book under? Tell me your name, and your phone number if you like.")
    return when


def wish(when: datetime, people: float) -> str:
    return f"a table for {int(people)} on {when:%A %d %B} at {when.strftime('%I:%M %p').lstrip('0')}"


def page_task(restaurant: str, when: datetime, people: float, notes: str) -> str:
    me = calls.owner()
    contact = ", ".join(f"{k} {v}" for k, v in me.items() if v)
    return (f"On the web page in front, book {wish(when, people)} at {restaurant}. Contact details for the form: {contact}. "
            + (f"Special request: {notes}. " if notes else "")
            + "Pick exactly that time. If it isn't offered, don't pick another: finish with success false and say the nearest times shown. "
            "If the page needs a sign-in, a one-time code or a payment, finish with success false and say so. "
            "Finish with success true only when the page says the booking is confirmed.")


def phone_goal(when: datetime, people: float, notes: str) -> str:
    me = calls.owner()
    return (f"Book {wish(when, people)}, under the name {me['name']}." + (f" Request: {notes}." if notes else "")
            + " If that time is full, ask for the nearest free times and say they'll be confirmed; don't accept one.")


def open_search(restaurant: str, city: str) -> None:
    webbrowser.open(f"https://www.google.com/search?q={quote_plus(f'{restaurant} {city} book a table')}")


@tool("Book a table at a restaurant. start is local 'YYYY-MM-DD HH:MM'. Ask first if the place, day, time or number of people is missing. "
      "by_phone is true if the user wants it done by calling.",
      {"restaurant": "string", "start": "string", "people": "number", "city": "string?", "notes": "string?", "by_phone": "boolean?"},
      effect=True, untrusted=True,
      preview=lambda restaurant, start, people, city="", notes="", by_phone=False: {
          "title": f"Book {restaurant}?", "body": f"{int(people)} people, {spoken_time(check(restaurant, start, people).timestamp())}", "action": "Book"})
def book_table(**_: Any) -> str:
    raise ToolError("Booking runs through the brain.")  # see Brain._book
