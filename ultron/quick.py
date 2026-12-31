"""Everyday things that need no AI to work out: keys in the app in front, searching on a site, Google Translate, and starting a document."""

from __future__ import annotations

import re
import time
import webbrowser
from pathlib import Path
from typing import Any
from urllib.parse import quote

from ultron import pilot, screen, settings, system
from ultron.system import CantDo
from ultron.tools import ToolError, tool

# What people say -> the keys. None of these sends, deletes or closes anything.
KEYS = {
    "back": "alt+left", "forward": "alt+right", "reload": "f5", "new tab": "ctrl+t", "next tab": "ctrl+pagedown", "previous tab": "ctrl+pageup", "reopen tab": "ctrl+shift+t",
    "top": "ctrl+home", "bottom": "ctrl+end", "zoom in": "ctrl+plus", "zoom out": "ctrl+minus", "normal size": "ctrl+0", "full screen": "f11",
    "copy": "ctrl+c", "paste": "ctrl+v", "cut": "ctrl+x", "select all": "ctrl+a", "save": "ctrl+s", "print": "ctrl+p", "find": "ctrl+f", "undo typing": "ctrl+z", "redo": "ctrl+y",
    "escape": "esc", "space": "space", "tab": "tab", "up": "up", "down": "down", "left": "left", "right": "right", "new window": "ctrl+n", "scroll down": "", "scroll up": ""}


@tool(f"Press a shortcut in the app in front, at once. action is one of: {', '.join(KEYS)}. text is only for find.", {"action": "string", "text": "string?", "times": "number?"}, effect=True)
def shortcut(action: str, text: str = "", times: float = 1) -> str:
    action = action.strip().lower()
    if action not in KEYS:
        raise ToolError("I don't know that shortcut.")
    if not settings.load()["screen"]:
        raise ToolError("Screen control is switched off in the tray menu.")

    def work() -> None:
        desk = screen.desktop()
        win = desk.find("")
        pilot.allowed_window(win)
        for _ in range(max(1, min(20, int(times)))):
            if action.startswith("scroll"):
                l, t, r, b = desk.rect(win.hwnd)
                desk.scroll(((l + r) // 2, (t + b) // 2), action.endswith("down"))
            else:
                if action == "space" and (box := desk.focused()) and pilot.risky(box):  # space presses the button that is selected
                    raise CantDo(f'That would press "{box.name}". Click it yourself.')
                desk.press(KEYS[action])
        if action == "find" and text:
            time.sleep(0.15)
            desk.type(text)

    screen.THREAD.submit(work).result()
    return f"Looking for {text}." if action == "find" and text else "Done."


SITES = {
    "google": "https://www.google.com/search?q={}", "youtube": "https://www.youtube.com/results?search_query={}", "wikipedia": "https://en.wikipedia.org/w/index.php?search={}",
    "amazon": "https://www.amazon.com/s?k={}", "flipkart": "https://www.flipkart.com/search?q={}", "maps": "https://www.google.com/maps/search/{}", "google maps": "https://www.google.com/maps/search/{}",
    "images": "https://www.google.com/search?tbm=isch&q={}", "google images": "https://www.google.com/search?tbm=isch&q={}", "github": "https://github.com/search?q={}",
    "reddit": "https://www.reddit.com/search/?q={}", "spotify": "https://open.spotify.com/search/{}", "netflix": "https://www.netflix.com/search?q={}", "x": "https://x.com/search?q={}",
    "twitter": "https://x.com/search?q={}", "gmail": "https://mail.google.com/mail/u/0/#search/{}", "drive": "https://drive.google.com/drive/search?q={}", "google drive": "https://drive.google.com/drive/search?q={}",
    "ebay": "https://www.ebay.com/sch/i.html?_nkw={}", "pinterest": "https://www.pinterest.com/search/pins/?q={}", "stack overflow": "https://stackoverflow.com/search?q={}",
    "google scholar": "https://scholar.google.com/scholar?q={}", "duckduckgo": "https://duckduckgo.com/?q={}", "bing": "https://www.bing.com/search?q={}"}


@tool(f"Open the user's browser with search results on a site: {', '.join(sorted(SITES))}. For 'search cats on YouTube' or 'google this'. To answer a question yourself use web_search.",
      {"query": "string", "site": "string?"}, effect=True)
def search_site(query: str, site: str = "google") -> str:
    where = SITES.get(site.strip().lower())
    if not where:
        raise ToolError(f"I can't search on {site} directly. Use control_screen for that.")
    webbrowser.open(where.format(quote(query.strip(), safe="")))
    return f"Searching {site.strip().capitalize()} for {query.strip()}."


LANGUAGES = {
    "afrikaans": "af", "arabic": "ar", "bengali": "bn", "bangla": "bn", "bulgarian": "bg", "chinese": "zh-CN", "mandarin": "zh-CN", "croatian": "hr", "czech": "cs", "danish": "da", "dutch": "nl",
    "english": "en", "estonian": "et", "finnish": "fi", "french": "fr", "german": "de", "greek": "el", "gujarati": "gu", "hebrew": "iw", "hindi": "hi", "hungarian": "hu", "icelandic": "is",
    "indonesian": "id", "irish": "ga", "italian": "it", "japanese": "ja", "kannada": "kn", "korean": "ko", "latin": "la", "malay": "ms", "malayalam": "ml", "marathi": "mr", "nepali": "ne",
    "norwegian": "no", "persian": "fa", "farsi": "fa", "polish": "pl", "portuguese": "pt", "punjabi": "pa", "romanian": "ro", "russian": "ru", "sanskrit": "sa", "serbian": "sr", "sinhala": "si",
    "spanish": "es", "swahili": "sw", "swedish": "sv", "tamil": "ta", "telugu": "te", "thai": "th", "turkish": "tr", "ukrainian": "uk", "urdu": "ur", "vietnamese": "vi", "welsh": "cy"}


@tool("Open Google Translate in the user's browser with this text already typed in. Only when they want Google Translate itself; otherwise translate it yourself in your answer. to is a language in English.",
      {"text": "string?", "to": "string?"}, effect=True)
def google_translate(text: str = "", to: str = "english") -> str:
    code = LANGUAGES.get(to.strip().lower())
    if not code:
        raise ToolError(f"I don't know the language {to}.")
    webbrowser.open(f"https://translate.google.com/?sl=auto&tl={code}&op=translate&text={quote(text.strip()[:4000], safe='')}")
    return f"Google Translate is open{' with your text in it' if text.strip() else ''}, to {to.strip().capitalize()}."


def _folder() -> Path:
    home = Path.home()
    return next((p for p in (home / "OneDrive" / "Documents", home / "Documents") if p.is_dir()), home) / "Ultron"


@tool("Write a whole text for the user and open it, for 'draft a letter', 'write an essay' or 'make a note of this in a file'. Write the full text yourself. "
      "where is file (opens in their text editor, the usual) or docs (a new Google Doc). A message or email to a person is send_message or send_email.",
      {"title": "string", "text": "string", "where": "string?"}, effect=True)
def write_document(title: str, text: str, where: str = "file") -> str:
    title = re.sub(r'[\\/:*?"<>|\x00-\x1f]+', " ", title).strip(" .")[:60] or "Note"
    if where.strip().lower() in ("docs", "google docs", "doc"):
        return _in_docs(title, text)
    folder = _folder()
    folder.mkdir(parents=True, exist_ok=True)
    file = next(f for n in range(1, 1000) if not (f := folder / f"{title}{'' if n == 1 else f' {n}'}.txt").exists())  # never over an older one
    file.write_text(text, encoding="utf-8")
    from ultron import undo

    undo.can(f"{file.name} is gone", lambda: file.unlink(missing_ok=True))
    system.open_link(str(file))
    return f"{title} is open, and saved in {folder.parent.name}, Ultron."


def _in_docs(title: str, text: str) -> str:
    from ultron import look

    look.copy_text(text)
    webbrowser.open("https://docs.new")
    by_hand = f"A new Google Doc is opening and {title} is copied. Click in the page and press Control V."
    if not (screen.AVAILABLE and settings.load()["screen"]):
        return by_hand
    until = time.monotonic() + 15

    def ready() -> Any:
        win = screen.desktop().find("")
        return re.search(r"google docs|google документы|- docs", win.title, re.I) and win.hwnd

    while time.monotonic() < until:
        try:
            if hwnd := screen.THREAD.submit(ready).result():
                time.sleep(1.5)  # the page takes the keyboard a moment after its title shows
                if screen.THREAD.submit(ready).result() != hwnd:
                    return by_hand
                screen.THREAD.submit(lambda: screen.desktop().press("ctrl+v")).result()
                return f"{title} is in a new Google Doc."
        except CantDo:
            pass
        time.sleep(0.4)
    return by_hand
