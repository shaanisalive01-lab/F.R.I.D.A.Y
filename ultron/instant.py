"""Commands simple enough to answer without any AI, so they feel immediate."""

from __future__ import annotations

import re
from datetime import datetime
from typing import Any

from ultron import settings, store

SITES = {
    "youtube": "youtube.com", "gmail": "mail.google.com", "google": "google.com", "github": "github.com",
    "whatsapp": "web.whatsapp.com", "maps": "maps.google.com", "calendar": "calendar.google.com",
}
_UNIT = {"s": 1 / 60, "m": 1, "h": 60}
_POLITE = re.compile(r"^\W*(?:(?:hey |ok(?:ay)? )?ultron\W+)?(?:please |can you |could you )?|(?:\s+please)?[\s.!?]*$", re.I)


def _open(m: re.Match[str]) -> tuple[str, dict[str, Any]]:
    name = {"you tube": "youtube", "you too": "youtube", "u2": "youtube"}.get(m[1].strip().lower(), m[1].strip())
    if name.lower() in SITES:
        return "open_website", {"url": SITES[name.lower()]}
    if re.fullmatch(r"[\w-]+(\.[\w-]+)+(/\S*)?", name):
        return "open_website", {"url": name}
    return "open_app", {"name": name}


def _call(m: re.Match[str]):
    """"Call Asha" when Asha is a contact. Anything else ("call me a cab") is for the model."""
    return ("call_contact", {"to": m[1]}) if len(store.find_contacts(m[1])) == 1 else None


def _person(role: str, name: str):
    """"My brother is Rahul" when Rahul is a contact. "My brother is angry" is for the model."""
    found = store.find_contacts(name)
    return ("know_person", {"role": role, "name": found[0]["name"]}) if len(found) == 1 and people.role(name) == "" else None


def _media(action: str):
    return lambda m: ("media", {"action": action})


def _voice(action: str):
    return lambda m: ("voice", {"action": action})


from ultron import jobs, people, store, system

_ANY = r"(.{1,40}?)"
_WHERE = r"(top left|top right|bottom left|bottom right|left|right|top|bottom|cent(?:er|re)|middle)"
_ON_SCREEN = r"(?: ?(?:half|side|corner))?(?: of (?:the |my )?(?:screen|monitor|display))?"
_THIS = {"this", "it", "this window", "the window", "current window", "the current window", "this app", "that"}


def _app(name: str) -> str:
    name = re.sub(r"^(?:the|my) | (?:window|app)$", "", name.strip(), flags=re.I)
    return "" if name.lower() in _THIS or name.lower() in ("window", "") else name


def _window(place: str | None = None):
    def act(m: re.Match[str]):
        where = (place or m[2]).lower().replace("centre", "center").replace("middle", "center")
        return "arrange_window", {"place": where, "app": _app(m[1])}
    return act


_SLEEP = (r"(?:you can |now )?(?:go(?:es|ing)? (?:back )?(?:to (?:sleep|bed)|a ?sleep)|fall asleep|sleep|take a nap|stand ?by|go quiet|leave me alone)(?: now)?|"
          r"सो जाओ|गो टू स्लीप|स्लीप|du[ée]rmete|vete a dormir|dors|va dormir|schlaf(?: ein)?|geh schlafen|dorme|v(?:ai|á) dormir")
# The same commands the way people really say them, and the way they get misheard ("learned my voice").
_LEAD = (r"(?:(?:i(?:'d| would) like|i want|i need|i'd like) (?:you )?to |you (?:can|could|should|may|need to|have to) |(?:can|could|will|would) (?:you )?|"
         r"(?:now|just|please|okay|ok|hey|so|and|then|start|begin|try to|time to|let's|seem to|tend to) )*")
_TAIL = r"(?:,? (?:now|right now|please|for me|again|then|down|properly|ultron|okay|instead|first))*"
_LEARN = re.compile(rf"{_LEAD}(?:learn(?:ed|s|t|ing)?|train(?:ing)?|teach(?:ing)? you|recogni[sz]e|memori[sz]e|register|remember|save|set ?up|enrol+)(?: to)?"
                    rf"(?: recogni[sz]e| know)? (?:my|by|the|your) (?:voice|voices|voice id){_TAIL}", re.I)
_ASLEEP = re.compile(rf"{_LEAD}(?:go(?:es|ing)?|get|fell|fall) (?:back )?(?:to )?(?:a ?)?sleep{_TAIL}", re.I)
_DEAF = re.compile(rf"{_LEAD}stop(?:ped|s)? listening(?: to me)?{_TAIL}", re.I)
# Enough to wake it, wherever it is in the request.
WAKE = re.compile(r"\bwake\b|\bget up\b|\bcome back\b|\byou (?:there|awake)\b|\bgood morning\b|वेक|उठो|उठ जाओ|जागो|"
                  r"\bdespierta|\br[ée]veille|\bwach auf\b|\baufwachen\b|\bacorda", re.I)
# Answers so short that no voice can be recognised in them, but that you do give without the name.
SHORT = re.compile(r"(?:yes|yeah|yep|no|nope|okay|ok|sure|stop|cancel|not now|no thanks|never ?mind|quiet|thanks|thank you|answer|decline)(?: please| ultron)?[.!?]*", re.I)

_BOTH = (r"(?:(?:in|on|as|into|with) )?(?:a |an |the |my )?(?:side[- ]by[- ]side|(?:next to|beside) (?:each other|one another)|split[- ]?(?:screen|view)(?: mode| view)?|"
         r"half and half|both on (?:the |my |one )?(?:same )?screen)")
_NAME = r"((?!the bill|it up)[\w.+'-]+(?: [\w.+-]+){0,2}?)"
_APPS_SAID = {"zen", "firefox", "chrome", "edge", "brave", "browser", "all", "the", "my", "every", "open", "old", "extra", "last", "first", "next", "previous", "right", "left"}
_NOT_WINDOWS = re.compile(r"\b(?:files?|folders?|text|pictures?|images?|photos?|buttons?|cells?|columns?|rows?|cursor|mouse|words|icons?)\b", re.I)


def _pair(a: int, b: int):
    """Two windows beside each other: the first goes left."""
    def act(m: re.Match[str]):
        one, two = (_app(m[a]) if a else ""), _app(m[b])
        return None if _NOT_WINDOWS.search(f"{one} {two}") else ("arrange_window", {"place": "side by side", "app": one, "other_app": two})
    return act


_PUT = r"(?:put|place|show|open|snap|have|get|arrange|keep|set|bring|move|make|run|compare)(?: me| up)?"
_SPLIT = r"(?:(?:do|make|open|start|give me|go|get|create|use) )?(?:a |an )?split[- ]?(?:up )?(?:my |the |this |our )?(?:screens?|view|windows?|display)(?: mode| view)?(?: up)?"
# "Don't ask me, just ...": what is left is the request. It is obeyed as far as it is safe; see pilot.needs_yes.
JUST = re.compile(r"\b(?:(?:please )?(?:don'?t|do not|stop|quit|without|no need to|never)(?: keep| even| fucking)? ask(?:ing)?(?: (?:me|for)(?: (?:any ?thing|shit|questions?|again|my (?:input|permission)|permission|every ?time|about it|for (?:my )?(?:input|permission|anything)))*)?|"
                  r"no (?:more )?questions?)\b[,.!]*(?: and| but)?(?: just)?", re.I)
# "Don't speak, just give it to me in writing": what is left is the request, and the answer is only shown.
WRITING = re.compile(r"(?:,? ?(?:but|and|so) )?(?:(?:please )?(?:don'?t|do not|without) (?:speak(?:ing)?|talk(?:ing)?|say(?:ing)? (?:it|anything|that)|read(?:ing)? (?:it|that))(?: (?:it|that))?(?: (?:out loud|aloud|out|to me))?|no (?:talking|voice|speaking)|"
                     r"(?:just |only )?(?:give|show|write|put|send|tell|answer|reply)(?: (?:it|that|this|me|them))*(?: to me)? (?:in (?:writing|text|written form)|as text|on (?:the |your )?(?:dynamic )?island)|"
                     r"\b(?:in writing|in written form|silently|as text only))\b[,.;:!]*(?: (?:and|but))?", re.I)
_KEYS_SAID = [
    (r"(?:go|take me|navigate) back(?: a page| one page)?|(?:previous|last) page", "back"), (r"go forward(?: a page| one page)?", "forward"),
    (r"(?:reload|refresh)(?: (?:the|this|it)(?: (?:page|tab|site|website))?)?", "reload"), (r"(?:open )?(?:a )?new tab", "new tab"), (r"(?:go to (?:the )?)?next tab|switch tabs?", "next tab"),
    (r"(?:go to (?:the )?)?(?:previous|last) tab", "previous tab"), (r"(?:re-?open|bring back|restore) (?:the |that |my )?(?:last |closed |last closed )?tab(?: (?:that |which )?(?:i|you) (?:just )?closed)?", "reopen tab"),
    (r"(?:scroll|go) (?:all the way )?(?:up )?to the (?:very )?top(?: of the page)?", "top"), (r"(?:scroll|go) (?:all the way )?(?:down )?to the (?:very )?(?:bottom|end)(?: of the page)?", "bottom"),
    (r"scroll(?: (?:the page|it))?(?: down)?(?: a (?:bit|little))?(?: more)?", "scroll down"), (r"scroll(?: (?:the page|it))? up(?: a (?:bit|little))?(?: more)?", "scroll up"),
    (r"zoom in(?: a (?:bit|little))?|make (?:the )?(?:text|page) (?:bigger|larger)", "zoom in"), (r"zoom out(?: a (?:bit|little))?|make (?:the )?(?:text|page) smaller", "zoom out"),
    (r"(?:reset|normal) (?:the )?zoom|zoom back to normal", "normal size"), (r"(?:enter |exit |leave |go )?full ?screen(?: mode)?", "full screen"),
    (r"copy(?: (?:this|that|it|the selection|what i selected))?", "copy"), (r"paste(?: (?:this|that|it))?(?: here)?", "paste"), (r"cut (?:this|that|it)", "cut"),
    (r"select (?:all|everything)(?: (?:the )?text)?", "select all"), (r"save (?:this|the|my)(?: (?:file|document|page|work))?", "save"), (r"print (?:this|the)(?: (?:page|document|file))?", "print"),
    (r"undo (?:my |the |that )?typing|press control z", "undo typing"), (r"redo(?: (?:it|that))?", "redo"), (r"press (?:escape|esc)", "escape")]
_SITE = r"(youtube|google maps|google images|google drive|google scholar|google|wikipedia|amazon|flipkart|maps|images|github|reddit|spotify|netflix|twitter|x|gmail|drive|ebay|pinterest|stack overflow|duckduckgo|bing)"


def _translate(text: str, to: str):
    from ultron.quick import LANGUAGES

    return ("google_translate", {"text": text.strip(" '\""), "to": to.lower()}) if to.lower() in LANGUAGES else None


_BROWSER = r"(?:(?:the |my )?(zen|firefox|chrome|edge|brave|opera|vivaldi|arc)(?: browser)?|(?:the |my )?browser)"
_LEFT, _RIGHT = (rf"(?:to|on|at|in) (?:the |my )?{side}{_ON_SCREEN}" for side in ("left", "(?:right|other(?: side| half)?)"))
_LEFT2, _RIGHT2 = (rf"(?:to|on|at|in) (?:the |my )?{side}{_ON_SCREEN}" for side in ("(?:left|other(?: side| half)?)", "right"))
_THEN = rf"(?:,| and|, and)(?: then)?(?: {_PUT})?"

_ITS = r"(?:your|ultron'?s)(?: own)? (?:browser|window)"
_COURSE = r"(?:all )?(?:of )?(?:the |my |this |these )?(?:course|class|lecture|lesson)(?:'?s)?(?: (?:videos?|lectures?|lessons?))?|(?:all )?(?:the |my )?(?:lectures|lessons)|(?:all )?(?:the |my )?videos"


def _course(m: re.Match[str]):
    where = (m["at"] or "").strip()
    if where and not re.fullmatch(r"(?:https?://)?[\w-]+(?:\.[\w-]+)+(?:[/?#]\S*)?", where):
        return None
    n = m["n"] or ""
    return "play_course", {**({"page": where} if where else {}), **({"together": float(n)} if n else {})}


def _errand(task: str):
    task = task.strip(" ,.:")
    return ("use_browser", {"task": task}) if len(task.split()) > 1 else None


def _move(m: re.Match[str]):
    from ultron import schedule

    return schedule.move(m[1], m[2])


_PHONE = r"(?:my |the )?(?:phone|mobile)|(?:my |the )?(?:(?:phone|mobile) (?:to|with|through|on|via) )?(telegram|discord)(?: bot| account)?"
_ISLAND = r"(?:island|orb|look|theme|colou?rs?|style)"
_PLANNED = r"(?:schedules?|scheduled (?:task|job|thing)s?|task|automation)"

_WHOSE = r"((?!my voice|the voice|your voice)(?:my )?[^\W\d_][\w-]*(?: [\w-]+)?)['’]?s"
_BOARD = r"(?:the |my |our )?(?:2027 )?(?:vision|dream|goals?) ?board(?: for 2027)?"
_PC = r"(?:(?:the|my|this) )?(?:computer|laptop|pc|mac|machine|system)"
_DOWN = r"(?:close|shut|quit|exit|kill)(?: down)?"
_SEES = r"(?:my |the )?(?:whole |entire )?screen"


def _several(m: re.Match[str]):
    """"close spotify and discord": only when both are apps or websites, not "close the deal and the door"."""
    names = [n.strip() for n in (m[1], m[2])]
    return ("close_windows", {"which": ", ".join(n.lower() for n in names)}) if all(n.lower() in _APPS_SAID or system.pick(n, [*system.built_in(), *system.installed()])[0] for n in names) else None


def _battery(_m: re.Match[str]) -> str:
    from ultron import notice

    now = notice.power()
    return f"{now[0]} percent{', and charging' if now[1] and now[0] < 100 else ''}." if now else "This computer has no battery."


def _hands(m: re.Match[str]):
    """Not when it is about you: then the AI, which knows your details, has to say what goes where."""
    return None if re.search(r"\b(?:my (?!open)|mine|me|his|her|their)\b", m[1], re.I) else ("control_screen", {"task": m[1]})


_HERE = r"(?:this|the|my open|that)(?: open| current)? (?:document|note|notepad|text ?(?:box|field)|box|field|form|file|editor|window|app|page|doc|search (?:box|bar))"
RULES: list[tuple[str, Any]] = [
    # Clearly something to do in the window in front: straight to the hands, without asking the AI first which ability that is.
    (rf"({_LEAD}(?:write|type|enter|put|insert|add) .{{2,600}}? (?:in|into|in to|on|to) {_HERE}(?: (?:and|then) .{{2,80}})?)", _hands),
    (rf"({_LEAD}(?:in|inside|on) {_HERE},? (?:please )?(?:write|type|click|press|select|change|fill|replace|find|delete|make|open|scroll|set|add|remove|choose|tick) .{{2,600}})", _hands),
    (rf"({_LEAD}(?:replace|change) (?:the word |every |all )?\S.{{0,60}}? (?:with|to|by) .{{1,60}}? (?:everywhere )?in {_HERE}(?: .{{2,40}})?)", _hands),
    (rf"({_LEAD}(?:rename|name) \S+\.\w{{1,5}} (?:to|into|as) \S.{{0,80}})", _hands),
    (rf"({_LEAD}(?:make|create|add) (?:a |another )?(?:new )?folder (?:here )?(?:called|named|with the name) .{{1,80}})", _hands),
    (rf"({_LEAD}fill (?:in|out) (?:this|the) form(?: .{{2,600}})?)", _hands),
    (rf"{_LEAD}(?:use|take|switch to|change to|give me|speak with|talk with) (?:the |your |a )?(?:fast(?:er)?|quick(?:er)?|simple(?:r)?|light(?:er)?) voice|(?:speak|talk|answer) (?:faster|quicker|sooner)|{_LEAD}make your voice (?:faster|quicker)", _voice("quick")),
    (rf"{_LEAD}(?:use|take|switch to|change to|give me|speak with|talk with) (?:the |your |a )?(?:good|better|nice(?:r)?|natural|human|normal|old|slow(?:er)?) voice(?: (?:back|again))?", _voice("good")),
    (rf"{_LEAD}{_DOWN} (?:every ?thing|(?:all|every)(?: (?:the|my|of the|of my))?(?: open| single)? (?:windows?|apps?|programs?))(?: (?:on (?:my |the )?(?:screen|computer|laptop|pc)|that(?:'s| is| are) open))?", lambda m: ("close_windows", {"which": "all"})),
    (rf"{_LEAD}{_DOWN} (?:all )?(?:the |my )?(?:minimi[sz]ed|hidden) (?:windows?|apps?|ones?)", lambda m: ("close_windows", {"which": "minimized"})),
    (rf"{_LEAD}{_DOWN} (?:all )?(?:the |my )?other (?:windows|apps|programs)|{_LEAD}{_DOWN} every ?(?:thing|window|app) (?:except|but|other than|apart from) this(?: one| window| app)?", lambda m: ("close_windows", {"which": "others"})),
    (rf"{_LEAD}{_DOWN} the other (?:window|app|one)", lambda m: ("close_windows", {"which": "other"})),
    (rf"{_LEAD}{_DOWN} (?:the |my )?([\w.+-]+(?: (?!and\b)[\w.+-]+)?) and (?:the |my )?([\w.+-]+(?: [\w.+-]+)?)", _several),
    (rf"{_LEAD}{_DOWN} (?:(?:all|every)(?: (?:the|my|of the|of my))?(?: open| single)?|the|my) tabs? (?:in|on|from|across|of) (?:all|every|both|each)(?: (?:the|my|of my|of the))?(?: open)? (?:windows?|screens?|browsers?|sides?)|{_LEAD}{_DOWN} (?:all|every) (?:the |my )?tabs? everywhere", lambda m: ("close_tabs", {"which": "all"})),
    (rf"{_LEAD}{_DOWN} (?:the |my |these |those )?(?:last |next )?(\d+|two|three|four|five|six|seven|eight|nine|ten) tabs", lambda m: ("close_tabs", {"which": "all", "count": float(_digits(m[1]))})),
    (rf"{_LEAD}(?:shut ?down|power off|turn off|switch off) {_PC}|{_LEAD}turn {_PC} off", lambda m: ("shut_down", {"action": "shut down"})),
    (rf"{_LEAD}(?:restart|reboot) {_PC}", lambda m: ("shut_down", {"action": "restart"})),
    (rf"{_LEAD}lock (?:{_PC}|(?:the |my )?screen)", lambda m: ("lock_or_sleep", {"action": "lock"})),
    (rf"{_LEAD}(?:put|send) {_PC} (?:to|in(?:to)?) sleep(?: mode)?|{_LEAD}sleep {_PC}", lambda m: ("lock_or_sleep", {"action": "sleep"})),
    (rf"{_LEAD}(?:set |change |turn |put )?(?:the |my )?(?:screen )?brightness (?:up |down )?(?:to |at )?(\d{{1,3}})(?: ?(?:%|per ?cent))?", lambda m: ("brightness", {"change": m[1]})),
    (rf"{_LEAD}(?:(?:turn|crank|bring) (?:up )?(?:the |my )?(?:screen )?brightness(?: up)?|(?:increase|raise) (?:the |my )?(?:screen )?brightness|brightness up|make (?:the |my )?screen brighter)", lambda m: ("brightness", {"change": "up"}) if "down" not in m[0].lower() else None),
    (rf"{_LEAD}(?:(?:turn|bring) down (?:the |my )?(?:screen )?brightness|(?:turn|bring) (?:the |my )?(?:screen )?brightness down|(?:decrease|lower|reduce|dim) (?:the |my )?(?:screen(?: brightness)?|brightness)|brightness down|make (?:the |my )?screen (?:darker|dimmer))", lambda m: ("brightness", {"change": "down"})),
    (rf"{_LEAD}(?:take |grab |get |make )?(?:a |another )?screen ?shot(?: of (?:this|(?:the|my) (?:screen|window)))?", lambda m: ("screenshot", {})),
    (rf"{_LEAD}(?:make|write|create|give|generate|get|show|copy)(?: me)? (?:a |the |your )?(?:real )?(?:problem|bug|debug|error) (?:report|record|log)(?: (?:about|of|for|on) (?:this|that|it|yourself))?", lambda m: ("problem_report", {})),
    (rf"{_LEAD}(?:press|hit|tap) (?:the )?(space|tab|up|down|left|right)(?: ?bar)?(?: (?:arrow|key))*", lambda m: ("shortcut", {"action": m[1].lower()})),
    (rf"{_LEAD}(?:press|hit) (?:the )?(?:enter|return)(?: key)?", lambda m: ("control_screen", {"task": "press enter"})),
    (r"what am i looking at(?: (?:here|right now))?", lambda m: ("look_at_screen", {})),
    (rf"{_LEAD}(?:open|show)(?: me)? (?:the |my )(downloads|documents|pictures|music|videos)(?: folder)?", lambda m: ("open_app", {"name": m[1].lower()})),
    (r"(?:how much|how's (?:my|the)|what's (?:my|the)|check (?:my|the)) (?:battery|charge)(?: (?:level|percentage|life|do i have|is left|have i got|left))*", _battery),
    (rf"{_LEAD}(?:open |make |start )?(?:a )?new window", lambda m: ("shortcut", {"action": "new window"})),
    (rf"{_LEAD}(?:you(?:'ll)? (?:always |now |can )*(?:have|got|get) |have |get |take |keep |i(?:'m giving| give|'ll give| want to give) you |give yourself )(?:constant |permanent |full |complete |always |all time )*access (?:to|of|over) {_SEES}(?: (?:always|all the time|at all times|constantly|forever|from now on))?|"
     rf"{_LEAD}(?:you can |you may )?(?:always|constantly) (?:look at|watch|see|read|access) {_SEES}|{_LEAD}(?:look at|watch|see) {_SEES} (?:all the time|always|constantly|at all times|from now on)", lambda m: ("full_control", {})),
    (rf"{_LEAD}(?:stop|quit) (?:always |constantly )?(?:looking at|watching|seeing|reading|accessing) {_SEES}|(?:no more|take away (?:your )?|remove (?:your )?)access to {_SEES}", lambda m: ("less_control", {})),
    (rf"{_LEAD}(?:(?:open|show|bring up|look at|see|go to)(?: me)? )?{_BOARD}(?: up)?", lambda m: ("vision_board", {"action": "open"})),
    (rf"{_LEAD}(?:close|hide|leave|exit) {_BOARD}", lambda m: ("vision_board", {"action": "close"})),
    (rf"{_LEAD}(?:what(?:'s| is|s) on|read(?: me)?) {_BOARD}", lambda m: ("vision_board", {"action": "list"})),
    (rf"{_LEAD}(?:add|put|stick|write) (?:this )?(?:on|to|onto) {_BOARD}[:,]? (?!and\b)(?:that )?(.+)", lambda m: ("vision_board", {"action": "add", "text": m[1]})),
    (rf"{_LEAD}(?:add|put|stick|write) (?!(?:it|this|that|them|these)\b)(.+?) (?:on|to|onto) {_BOARD}", lambda m: ("vision_board", {"action": "add", "text": m[1]})),
    (rf"{_LEAD}(?:tick|check|mark|cross) (?:off )?(.+?)(?: off| as (?:done|reached))? on {_BOARD}(?: as (?:done|reached))?", lambda m: ("vision_board", {"action": "done", "text": m[1]})),
    (rf"{_LEAD}(?:take|remove|delete|get) (?!(?:it|this|that|them)\b)(.+?) (?:off|from|out of)(?: of)? {_BOARD}", lambda m: ("off_the_board", {"text": m[1]})),
    (rf"({_LEAD}(?:what am i holding(?: up)?|what(?:'s| is|s) (?:this |that )?in my hands?|what do i have in my hands?|how do i look(?: today| in this)?|(?:look|see) (?:at (?:me|this) )?(?:through|with|using|on) (?:my |the |your )?(?:web ?cam|camera).*|(?:use|check) (?:my |the |your )?(?:web ?cam|camera) (?:to|and) .+))", lambda m: ("look_at_camera", {"question": m[1]})),
    (r"(?:from now on )?(?:you|i) (?:don'?t|do not) (?:always )?(?:need|have) (?:to (?:hear|say) )?your name(?: any ?more| every time)?|(?:listen|work|react)(?: to me)? without your name|(?:i want to )?(?:talk to you|give you commands) without (?:saying )?your name", _voice("alone")),
    (r"(?:only|just) (?:listen|react|answer|work)(?: to me)? (?:when i say|to|with) your name(?: again)?|(?:wait for|i(?:'ll| will) say) your name(?: again| every time)*", _voice("named")),
    (rf"{_LEAD}(?:learn|listen (?:for|to)|recogni[sz]e|remember) (?:my |the |our )?door ?bell|(?:tell me|let me know|say so) when (?:the |my )?door ?bell rings|(?:tell me|let me know) when (?:somebody|someone) (?:is at the door|rings(?: the (?:door)?bell)?)", lambda m: ("doorbell", {"action": "learn"})),
    (rf"{_LEAD}(?:forget|stop listening (?:for|to)|ignore) (?:my |the |our )?door ?bell", lambda m: ("doorbell", {"action": "forget"})),
    (rf"{_LEAD}(?:learn|remember|save|train on|get to know) {_WHOSE} voice|{_LEAD}(?:learn|remember|save) the voice of (.{{2,30}})", lambda m: ("learn_person", {"name": m[1] or m[2]})),
    (rf"{_LEAD}(?:forget|delete|remove) {_WHOSE} voice|{_LEAD}(?:forget|delete|remove) the voice of (.{{2,30}})", lambda m: ("forget_person", {"name": m[1] or m[2]})),
    (r"(?:whose|which|what) voices? do you (?:know|recogni[sz]e)|who(?:se voices?)? do you (?:know|recogni[sz]e) by voice", lambda m: ("known_voices", {})),
    (r"who(?: am i|(?:'s| is) (?:speaking|talking)(?: to you)?)|do you know who(?: i am|(?:'s| is) (?:speaking|talking)| this is)|do you (?:recogni[sz]e|know) my voice", _voice("whoami")),
    (rf"{_LEAD}(?:(?:open|show|start|bring up|launch|give me|go to)(?: me)? )?(?:the |your |my )?(?:command (?:cent(?:er|re)|room|deck)|control (?:cent(?:er|re)|room)|dashboard)(?: up)?", lambda m: ("command_centre", {})),
    (rf"{_LEAD}(?:close|hide|leave|exit|quit) (?:the |your |my )?(?:command (?:cent(?:er|re)|room|deck)|control (?:cent(?:er|re)|room)|dashboard)", lambda m: ("command_centre", {"action": "close"})),
    (rf"{_LEAD}(?:connect|link|pair|set ?up) (?:{_PHONE})", lambda m: ("connect_phone", {"app": m[1].lower()} if m[1] else {})),
    (rf"{_LEAD}(?:disconnect|unlink|unpair) (?:{_PHONE})", lambda m: ("disconnect_phone", {"app": m[1].lower()} if m[1] else {})),
    (rf"{_LEAD}(?:(?:change|switch|set|turn|make|use|go|show)(?: me)?(?: to)? )?(?:the |your )?(?:{_ISLAND} )?(?:to )?(?:the |your )?(red|blue|clean) {_ISLAND}|{_LEAD}(?:change|switch|set|turn|make) (?:the |your )(?:{_ISLAND} )+(?:to )?(red|blue|clean)",
     lambda m: ("island_look", {"look": (m[1] or m[2]).lower()})),
    (r"(?:turn|switch) (on|off) (?:the |your )?(?:island |quiet )?(?:sounds|sound effects|beeps|chimes)|(?:turn|switch) (?:the |your )?(?:island |quiet )?(?:sounds|sound effects|beeps|chimes) (on|off)", lambda m: ("island_look", {"sounds": (m[1] or m[2]).lower()})),
    (r"(?:stop|no more)(?: making| with)?(?: the| those| your)? (?:beeps|beeping|chimes|sound effects)", lambda m: ("island_look", {"sounds": "off"})),
    (r"(?:show|list|tell me|read)(?: me)? (?:all )?(?:of )?(?:my |the |your )?(?:scheduled (?:tasks?|jobs?|things?)|schedules|automations)|what(?:'s| is| do you have| have i got| have i| did i)? (?:currently )?scheduled?(?: for you)?|"
     r"what (?:are my|are your|tasks are|are the) (?:scheduled(?: (?:tasks|jobs))?|schedules)", lambda m: ("list_schedules", {})),
    (rf"{_LEAD}(pause|resume|delete|cancel|remove|stop|run) (?:the |my |that )?(.{{2,80}}?) {_PLANNED}(?: (?:right )?now)?", lambda m: ("change_schedule", {"words": m[2], "action": {"cancel": "delete", "remove": "delete", "stop": "delete"}.get(m[1].lower(), m[1].lower())})),
    (rf"{_LEAD}(?:move|change|reschedule|shift|set) (?:the |my |that )?(.{{2,80}}?) {_PLANNED} to (.{{2,60}})", _move),
    (rf"{_LEAD}(?:show|open|bring up|let me see|see|watch)(?: me)? {_ITS}(?: up| again)?|(?:what|where)(?:'s| is) {_ITS}(?: doing)?", lambda m: ("own_browser", {"action": "show"})),
    (rf"{_LEAD}(?:hide|minimi[sz]e|put away) {_ITS}(?: away)?", lambda m: ("own_browser", {"action": "hide"})),
    (rf"{_LEAD}(?:close|quit|exit|shut)(?: down)? {_ITS}", lambda m: ("own_browser", {"action": "close"})),
    (rf"{_LEAD}(?:let me |i'?ll |i will |i want to )?(?:take over|use|drive|control) {_ITS}(?: myself)?", lambda m: ("own_browser", {"action": "take over"})),
    (rf"{_LEAD}(?:go on|carry on|continue|keep going|take it back)(?: (?:in|with) {_ITS})", lambda m: ("own_browser", {"action": "go on"})),
    (rf"{_LEAD}(?:play|start|run|watch) (?:the )?videos? (?:in|from|of) (?:all )?(?:of )?my(?: \d+)? (?:open )?tabs (?:in|on|with) {_ITS}", lambda m: ("play_course", {"page": "my tabs"})),
    (rf"{_LEAD}(?:play|start|run|watch|go through) (?:{_COURSE})(?: (?:on|at|from) (?P<at>\S+))?(?: (?P<n>\d+) at (?:a|the same) time)?(?: (?:in|on|with) {_ITS})", _course),
    (rf"{_LEAD}(?:play|start|run|go through) (?:all )?(?:of )?(?:the |my |this )?(?:course(?:'?s)?(?: (?:videos?|lectures?|lessons?))|course)(?: (?:on|at|from) (?P<at>\S+))?(?: (?P<n>\d+) at (?:a|the same) time)?", _course),
    (rf"{_LEAD}(?:open|go to|sign in(?: ?to)?|log ?in(?: ?to)?) (\S+\.\S+|\w+) (?:in|on|with) {_ITS}", lambda m: ("open_here", {"url": SITES.get(m[1].lower(), m[1])}) if "." in SITES.get(m[1].lower(), m[1]) else None),
    (rf"(?:in|on|with) {_ITS}[, ]+(?:and )?(.{{5,1000}})", lambda m: _errand(m[1])),
    (rf"{_LEAD}use {_ITS} (?:to|and|for) (.{{5,1000}})", lambda m: _errand(m[1])),
    (rf"(.{{5,1000}}?),? (?:in|on|with|using) {_ITS}", lambda m: None if re.match(r"(?:what|why|how|who|is|are|do|does|did|which|when|you)\b|.*\btabs?\b", m[1], re.I) else _errand(m[1])),
    (r"(?:from now on,? )?(?:text only|writing only|silent mode|write(?: to me)? (?:from now on|instead of (?:speaking|talking))|(?:stop|don'?t|no more) (?:speaking|speak|talking|talk)(?: (?:to me|out loud|from now on|any ?more|and (?:just |only )?(?:write|text|type)))+(?:,? (?:and )?(?:just |only )?(?:write|text|type)(?: (?:to )?me)?)?|"
     r"(?:just |only )(?:write|text)(?: (?:to )?me)?(?: from now on| only)?)(?: mode)?(?: on)?(?: from now on)?", _voice("write")),
    (r"(?:you can )?(?:speak|talk)(?: to me)? again|(?:turn (?:on )?)?your voice (?:back )?on|(?:turn off|stop|end) (?:silent mode|text only|writing only)|use your voice(?: again)?", _voice("speak")),
    *((rf"{_LEAD}(?:{said})", (lambda action: lambda m: ("shortcut", {"action": action}))(action)) for said, action in _KEYS_SAID),
    (rf"{_LEAD}(?:find|search for|look for) (?:the word )?(.{{1,60}}?) (?:on|in) (?:this|the) (?:page|document|tab|file)", lambda m: ("shortcut", {"action": "find", "text": m[1]})),
    (rf"{_LEAD}(?:search|look up|look for|find)(?: up)?(?: for)? (.{{1,150}}?) (?:on|in|with|using) {_SITE}", lambda m: ("search_site", {"query": m[1], "site": m[2].lower()})),
    (rf"{_LEAD}(?:search|open|go to) {_SITE} (?:for|and (?:search|look)(?: for| up)?) (.{{1,150}})", lambda m: ("search_site", {"query": m[2], "site": m[1].lower()})),
    (rf"{_LEAD}google (?!translate|docs|drive|maps|chrome|calendar|images|scholar|is|was|has)(.{{2,150}})", lambda m: ("search_site", {"query": m[1], "site": "google"})),
    (rf"{_LEAD}play (.{{2,100}}) (?:on|from) (youtube|spotify)", lambda m: ("search_site", {"query": m[1], "site": m[2].lower()})),
    (rf"{_LEAD}(?:open |go to |use )?google translate(?:,? (?:and|to))? (?:type|write|put|enter|paste|translate) (.{{1,1500}}?)(?: (?:in ?to|to|in) (\w+))?", lambda m: _translate(m[1], m[2] or "english")),
    (rf"{_LEAD}translate (.{{1,1500}}?) (?:in ?to|to|in) (\w+) (?:on|in|with|using) google(?: translate)?", lambda m: _translate(m[1], m[2])),
    (rf"{_LEAD}(?:open|go to|start) google translate", lambda m: ("google_translate", {})),
    (_SLEEP, _voice("sleep")),
    (r"(?:please )?(?:wake up|wake|get up|come back|are you (?:there|awake)|you there)(?: now)?|वेक अप|उठो|उठ जाओ|जागो|despierta(?:te)?|r[ée]veille[- ]toi|wach auf|acorda", _voice("wake")),
    (r"(?:show (?:me )?(?:the |my )?desktop|minimi[sz]e (?:everything|all(?: windows)?|all my windows))",
     lambda m: ("arrange_window", {"place": "minimize", "app": "everything"})),
    (rf"{_LEAD}{_SPLIT}(?:,| (?:with|between|for|into|of|using|to|and))?(?: (?:put|open|show))? {_ANY} (?:and|with|&|next to|beside) {_ANY}(?: {_BOTH})?", _pair(1, 2)),
    (rf"{_LEAD}{_SPLIT} (?:with|and|for) {_NAME}", _pair(0, 1)),
    (rf"{_LEAD}{_SPLIT}", lambda m: "Which two apps? Say: split screen with Zen and Claude."),
    (rf"{_LEAD}(?:split|snap) {_NAME} (?:and|with) {_NAME}(?: {_BOTH})?", _pair(1, 2)),
    (rf"{_LEAD}(?:{_PUT} )?{_ANY} (?:and|with|&) {_ANY} {_BOTH}", _pair(1, 2)),
    (rf"{_LEAD}{_PUT} {_ANY} (?:next to|beside|alongside) {_ANY}", _pair(1, 2)),
    (rf"{_LEAD}(?:{_PUT} )?{_ANY} {_LEFT}{_THEN} {_ANY} {_RIGHT}", _pair(1, 2)),
    (rf"{_LEAD}(?:{_PUT} )?{_ANY} {_RIGHT2}{_THEN} {_ANY} {_LEFT2}", _pair(2, 1)),
    (rf"(?:move|put|snap|place|send|drag|shift) {_ANY} (?:to|on|at|in|into) (?:the |my )?(?:other|next|second) (?:screen|monitor|display)", _window("other screen")),
    (rf"(?:move|put|snap|place|send|drag|shift) {_ANY} (?:to|on|at|in|into) (?:the |my )?{_WHERE}{_ON_SCREEN}", _window()),
    (rf"maximi[sz]e {_ANY}|make {_ANY} (?:full ?screen|bigger|big)", lambda m: ("arrange_window", {"place": "maximize", "app": _app(m[1] or m[2])})),
    (rf"minimi[sz]e {_ANY}", _window("minimize")),
    (rf"(?:cent(?:er|re)) {_ANY}", _window("center")),
    (r"(?:where(?:'s| is| are)|show me|show me where|find|point (?:to|at)|locate) (?:the |my )?(.{1,40}?)(?: is| are)?(?: on| in) (?:my|the|this) (?:screen|window|page)",
     lambda m: ("point_at", {"what": m[1]})),
    (r"(?:where(?:'s| is)|show me|show me where|find|point (?:to|at)|locate) (?:the |this )(.{1,40}? (?:button|link|icon|tab|checkbox|menu))(?: is)?",
     lambda m: ("point_at", {"what": m[1]})),
    (rf"(?:switch to|bring up|show me the) (?!(?:the )?(?:dark|light) mode){_ANY}(?: window)?", _window("front")),
    (r"go to the ((?!next\b|last\b|first\b|previous\b|store\b|shop\b|gym\b|door\b)[\w.+-]+(?: [\w.+-]+)?)(?: (?:window|app))", _window("front")),
    (r"(?:learn|train|remember|set ?up|teach you) my voice|learn (?:how )?i sound", _voice("learn")),
    (r"(?:forget|delete|remove) my voice", _voice("forget")),
    (r"(?:forget|delete|clear) (?:our|this|the|my) (?:chat|chats|conversations?|chat history|history)", _voice("forget_chat")),
    (r"stop listening|mute (?:yourself|the mic(?:rophone)?|my mic(?:rophone)?)|(?:turn|switch) (?:off )?(?:the |your )?mic(?:rophone)?(?: off)?", _voice("mute")),
    (r"(?:start|resume) listening|unmute (?:yourself|the mic(?:rophone)?|my mic(?:rophone)?)|(?:turn|switch) (?:on )?(?:the |your )?mic(?:rophone)?(?: on)?", _voice("unmute")),
    (r"good morning|brief me|(?:give me |what's |what is )?(?:the |a |my )?(?:(?:status|situation|morning|daily)[ -](?:report|update)|(?:morning |daily )?briefing)|"
     r"what did i miss|catch me up|what(?:'s| is) (?:my|the) (?:status|situation)", lambda m: ("briefing", {})),
    (r"(?:run|do|start) (?:a |the |full )*(?:diagnostics?|system check|check-?up)(?: on (?:my |the |this )?(?:pc|computer|laptop|system|mac))?|"
     r"(?:how(?:'s| is)|check(?: on)?) (?:my |the |this )?(?:pc|computer|laptop|system|mac)(?: doing| running| feeling)?|system status|why is (?:my |the |this )?(?:pc|computer|laptop|mac) (?:so )?slow",
     lambda m: ("diagnose", {})),
    (r"(?:from now on,? )?(?:you can |please )?call me (boss|sir|ma'?am|madam|captain|chief|doctor|professor|master)(?: from now on)?|from now on,? (?:you can |please )?call me ([\w'-]{2,20})|call me ([\w'-]{2,20}) from now on",
     lambda m: ("set_call_me", {"name": m[1] or m[2] or m[3]})),
    (r"(?:my city is|set my city to|my home city is) ([\w' .-]{2,40})", lambda m: ("set_city", {"city": m[1]})),
    (r"(?:tell me|let me know|say so|notify me) when (?:my |the |this |that )?downloads? (?:is|are|has|have) (?:done|finished|complete[d]?|ready)|(?:watch|keep an eye on) (?:my |the |this )?downloads?",
     lambda m: ("keep_watch", {"kind": "download"})),
    (r"(?:watch|keep (?:an eye|watch) on) (?:this|the) (?:web ?)?(?:page|site|website)(?: for me)?|(?:tell me|let me know) when (?:this|the) (?:web ?)?(?:page|site) changes",
     lambda m: ("keep_watch", {"kind": "page"})),
    (r"(?:watch|keep (?:an eye|watch) on) ((?:https?://)?[\w-]+(?:\.[\w-]+)+(?:/\S*)?)", lambda m: ("keep_watch", {"kind": "page", "target": m[1]})),
    (r"what are you (?:watching|keeping an eye on)", lambda m: ("list_watches", {})),
    (r"stop watching(?: (?:it|that|everything|all(?: of (?:it|them))?))?", lambda m: ("stop_watching", {})),
    (rf"{_LEAD}(?:play|start|run) (?:all |every |each )?(?:of )?(?:the |my )?(?:videos? )?(?:in|on|from) (?:all|every|each)(?: of)?(?: (?:the|my|these|those))?(?: (\d+))?(?: \w+)? tabs?(?: (?:in|on) (?:my )?([\w-]+))?",
     lambda m: ("play_tabs", {**({"tabs": float(m[1])} if m[1] else {}), **({"browser": m[2]} if m[2] and m[2].lower() != "browser" else {})})),
    (rf"{_LEAD}(?:close|shut|kill|exit|get rid of)(?: down)? (?:all|every|each)(?: of)?(?: (?:the|my|these|those))?(?: single)?(?: \d+)?(?: open)?(?: (zen|firefox|chrome|edge|brave|browser))?(?: browser)? tabs?"
     rf"(?: (?:of|in|on|from) {_BROWSER})?(?: (?:right )?now)?",
     lambda m: ("close_tabs", {"which": "all", **({"browser": b} if (b := (m[2] or m[1] or "").lower()) not in ("", "browser") else {})})),
    (rf"{_LEAD}(?:close|shut)(?: down)? (?:all |all the |the |my )?other tabs(?: (?:of|in|on) {_BROWSER})?|{_LEAD}close (?:all|every)(?: (?:the|my))? tabs? (?:except|but|apart from|other than) (?:this|the current)(?: one| tab)?",
     lambda m: ("close_tabs", {"which": "other", **({"browser": m[1].lower()} if m[1] else {})})),
    (rf"{_LEAD}(?:close|shut) (?:this|the current|that) tab", lambda m: ("close_tabs", {"which": "this"})),
    (rf"{_LEAD}(?:close|shut) (?:all |the |my |all the |all my )?([\w.-]+) tabs?", lambda m: None if m[1].lower() in _APPS_SAID else ("close_tabs", {"which": m[1].lower()})),
    (rf"{_LEAD}(?:play|start|run) all(?: of)?(?: (?:the|my|these|those))?(?: (\d+))? tabs", lambda m: ("play_tabs", {"tabs": float(m[1])} if m[1] else {})),
    (r"what are you (?:working on|doing)(?: in the background| right now)?|how(?:'s| is) (?:it|the job|that|the work) (?:going|coming along)|how far are you", lambda m: ("list_jobs", {}) if jobs.running else None),
    (r"(?:stop|cancel|end) (?:the |that |this |your |all )?(?:background )?(?:jobs?|tabs|playing (?:the |my )?tabs)", lambda m: ("stop_job", {})),
    (r"(?:take |you have |i give you |use )?full (?:control|access|freedom)(?: mode)?(?: (?:of|over|to) (?:my |the )?(?:screen|laptop|computer|pc))?(?: on)?", lambda m: ("full_control", {})),
    (r"(?:turn off|stop|end|no more) full (?:control|access|freedom)(?: mode)?|full (?:control|access|freedom)(?: mode)? off", lambda m: ("less_control", {})),
    (r"undo(?: (?:that|it|this|the last (?:thing|one|action)))?|(?:take|put) (?:that|it) back(?: (?:how|the way) it was)?|revert(?: (?:that|it))?", lambda m: ("undo_last", {})),
    (rf"(?:my|our) ({people.ANY})(?:(?:'s name)? is|(?:'s)? (?:is )?called|'s) (?:called )?([\w'-]+(?: [\w'-]+)?)", lambda m: _person(m[1], m[2])),
    (rf"([\w'-]+(?: [\w'-]+)?) is my ({people.ANY})", lambda m: _person(m[2], m[1])),
    (r"(?:have|use|get) (?:a mind of your own|your own mind|your own ideas)|think for yourself|(?:tell me|share|start having|turn on) your (?:own )?ideas", _voice("ideas")),
    (r"stop (?:thinking for yourself|having (?:your own )?ideas|(?:telling me|sharing) your (?:own )?ideas)|(?:turn off|keep) your (?:own )?ideas(?: to yourself)?", _voice("no_ideas")),
    (r"((?:double[- ]?|right[- ]?)?click (?:on )?.{1,60})", lambda m: ("control_screen", {"task": m[1]})),
    (r"(?:press|tap|hit) ((?:the |this |that )?.{1,40}? (?:button|link|icon|tab))", lambda m: ("control_screen", {"task": f"click {m[1]}"})),
    (r"(?:dictate|type (?:this|out|exactly|the words|the following))[:,]? (.{2,1000})", lambda m: ("type_here", {"text": m[1]})),
    (r"hang up|(?:end|stop) (?:the|this|that) call|hang up (?:the|this) (?:call|phone)", _voice("hangup")),
    (r"(?:call|phone|ring|dial) ([\w' .-]{2,40})", _call),
    (r"stop(?: (?:it|that|this))?|quiet|be quiet|shut up|enough|never ?mind|cancel|wait(?: wait)*(?: a (?:second|sec|minute|moment))?|hold on|leave it", _voice("hush")),
    (r"(?:what(?:'s| is) the time|what time is it)(?: now)?",
     lambda m: f"It's {datetime.now().strftime('%I:%M %p').lstrip('0')}."),
    (r"what(?:'s| is) (?:the date|today'?s date)(?: today)?|what day is it(?: today)?",
     lambda m: f"It's {datetime.now():%A, %d %B}."),
    (r"(?:set |start )?(?:a )?(?:timer (?:for )?)?(\d+(?:\.\d+)?)[ -]?(s|m|h)(?:ec(?:ond)?|in(?:ute)?|(?:ou)?r)?s?(?: timer)?",
     lambda m: ("set_timer", {"minutes": float(m[1]) * _UNIT[m[2].lower()]}) if "timer" in m[0].lower() else None),
    (r"(?:turn )?(?:the )?volume up|(?:turn it up|louder)", _media("volume_up")),
    (r"(?:turn )?(?:the )?volume down|(?:turn it down|quieter)", _media("volume_down")),
    (r"(?:set |turn )?(?:the )?volume (?:to |at )?(\d{1,3})(?: ?(?:%|per ?cent))?", lambda m: ("set_volume", {"percent": float(m[1])})),
    (r"(?:switch to |turn on |go )?(dark|light) mode(?: on)?", lambda m: ("set_theme", {"look": m[1].lower()})),
    (r"what do you (?:know|remember) about me|what have you learned about me", lambda m: ("what_i_know", {})),
    (r"forget (?:everything|all)(?: (?:you know )?about me)?", lambda m: ("forget_everything", {})),
    (r"(?:un)?mute", _media("mute")),
    (r"play|pause|resume|(?:play|pause|resume) (?:the )?(?:music|song|video)", _media("play_pause")),
    (r"(?:next|skip)(?: (?:(?:the|this|that) )?(?:song|track|one))?", _media("next")),
    (r"(?:previous|last)(?: (?:song|track))|previous", _media("previous")),
    (r"(?:open|launch|start) (?:the |my )?([\w.+/ -]{2,40}?) (?:app|application|program)", lambda m: ("open_app", {"name": m[1]})),
    (r"(?:open|launch|start) the ((?:microsoft |windows |ms |app )?store)", lambda m: ("open_app", {"name": m[1]})),
    (r"(?:open|launch|start) ((?!the\b|my\b|a\b|.*\b(?:is|are|was|were|if|when|because|should|to|mode)\b)[\w.+/-]+(?: [\w.+-]+){0,2})", _open),
    (r"(?:close|quit|exit|kill|shut)(?: down)? (?:the |my )?((?!all\b|every|tabs?\b|computer|laptop|pc\b|door|garage|eyes|deal|blinds?|curtains?|strategy|friends?|relationships?)[\w.+-]+(?: (?!tabs?\b)[\w.+-]+)?)(?: app| window| program)?", lambda m: ("close_app", {"app": m[1]})),
]
_RULES = [(re.compile(p, re.I), act) for p, act in RULES]


_SMALL = "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen".split()
_TENS = {w: n for n, w in enumerate("twenty thirty forty fifty sixty seventy eighty ninety".split(), 2)}
_NUMBER = re.compile(rf"\b(?:({'|'.join(_TENS)})(?:[ -]({'|'.join(_SMALL[1:10])}))?|({'|'.join(sorted(_SMALL, key=len, reverse=True))}))\b", re.I)


def _digits(text: str) -> str:
    """"twenty five minutes" -> "25 minutes"."""
    return _NUMBER.sub(lambda m: str(_SMALL.index(m[3].lower()) if m[3] else
                                     10 * _TENS[m[1].lower()] + (_SMALL.index(m[2].lower()) if m[2] else 0)), text)


# What people put around a request without meaning anything by it.
_WORDS = r"bro|bruh|dude|man|mate|buddy|yo|hey|hi|ok|okay|well|so|um+|uh+|like|please|pls|plz|just|now|then|and|also|quickly|real quick|right now|for me|for a (?:sec|second|minute)|thanks|thank you|already|ultron"
_BEFORE = re.compile(rf"^(?:(?:{_WORDS}|(?:can|could|would|will) (?:you|u)|(?:i (?:want|need) (?:you|u) to|i'?d like (?:you|u) to)|go ahead and|try to|help me)\b[\s,.!]*)+", re.I)
_AFTER = re.compile(rf"(?:[\s,]+(?:{_WORDS}|or something|if you can|will (?:you|u)|would (?:you|u)|man|instead))+[\s,.!?]*$", re.I)
_SWEAR = re.compile(r"\b(?:f+u+c+k+(?:ing|in)?|fckin?g?|goddamn|god ?damn|damn|bloody|freaking|frickin[g']?|stupid|shitty|goddam)\s+", re.I)
_SHORT_FORMS = [(re.compile(r"\b(what|how|where|who|when|let)s\b", re.I), r"\1's"), (re.compile(r"\bdont\b", re.I), "don't"), (re.compile(r"\bu\b", re.I), "you"), (re.compile(r"\bur\b", re.I), "your"),
                (re.compile(r"\bim\b", re.I), "I'm"), (re.compile(r"\bwanna\b", re.I), "want to"), (re.compile(r"\bgonna\b", re.I), "going to"), (re.compile(r"\bthru\b", re.I), "through")]


def plain(text: str) -> str:
    """The request itself: without "bro", "for me", swearing and the like."""
    out = _SWEAR.sub("", text)
    for short, full in _SHORT_FORMS:
        out = short.sub(full, out)
    out = _AFTER.sub("", _BEFORE.sub("", out.strip())).strip(" ,.!?")
    return out or text


VERBATIM = {"type_here", "google_translate"}  # "type this: hey bro" keeps its words


def match(said: str) -> str | tuple[str, dict[str, Any]] | None:
    """A finished answer, a (tool, args) call, or None to let the model handle it."""
    text = _POLITE.sub("", said.strip())
    if JUST.search(text) and (rest := _POLITE.sub("", JUST.sub("", text).strip(" ,.!"))):
        text = rest
    found, bare = _match(text), plain(text)
    if bare != text and not (isinstance(found, tuple) and found[0] in VERBATIM) and (better := _match(bare)) is not None:
        return better
    return found


def _match(text: str) -> str | tuple[str, dict[str, Any]] | None:
    if "timer" in text.lower():
        text = _digits(text)
    if saved := _routine(text):
        return saved
    from ultron import schedule

    if planned := schedule.split(text):
        return planned
    for pattern, action in ((_LEARN, "learn"), (_ASLEEP, "sleep"), (_DEAF, "mute")):
        if pattern.fullmatch(text.strip(" ,")):
            return "voice", {"action": action}
    for pattern, act in _RULES:
        if m := pattern.fullmatch(text):
            if (out := act(m)) is not None:
                return out
    return None


def _routine(text: str) -> tuple[str, dict[str, Any]] | None:
    from ultron import routines

    name = re.sub(r"^(?:start|run|activate|initiate|engage|begin|do|turn on|switch to|time for) (?:the )?", "", text, flags=re.I)
    found = routines.find(text) or routines.find(name)
    return ("run_routine", {"name": found["name"]}) if found else None


_WEATHER = re.compile(r"\b(?:weather|temperature|forecast|rain(?:ing)?|cold|hot|sunny|snow(?:ing)?)\b.*?\b(?:in|at|for) ([a-z][\w' .-]{1,40})", re.I)
_WHEN = re.compile(r"\b(?:right now|now|today|tomorrow|tonight|currently|at the moment|this (?:week|weekend|morning|evening|afternoon)|like|please)\b.*", re.I)
_LIVE = re.compile(
    r"\b(?:news|headlines|who won|who is winning|final score|live score|score of|stock price|share price|price of|"
    r"exchange rate|release date|latest (?:on|in|about|from|version|episode|score))\b", re.I)
_PRIVATE = re.compile(r"\b(?:my|our|me and|remember|remind|e?mail|message|text|send)\b", re.I)


_CALENDAR = re.compile(r"\b(?:calendar|schedule|appointments?|meetings?|agenda)\b", re.I)
_MAIL = re.compile(r"\b(?:new|unread|any|check|read)\b.*\b(?:e?mails?|inbox)\b", re.I)
_FILES = re.compile(r"\b(?:in|from|through|search|check) (?:all )?(?:of )?my (?:own )?(?:\w+ )?(?:files?|notes?|documents?|docs|pdfs?|folders?|papers|slides)\b(?! app)|"
                    r"\b(?:do|does|did) my (?:[\w'-]+ ){0,4}(?:files?|notes?|documents?|docs|pdfs?|papers|slides) say\b", re.I)
# Only what is clearly about the screen: "what is the window function in SQL" isn't, and the answer goes to the AI.
_LOOK = re.compile(
    r"(?:take|get|grab|capture|make|have) (?:a |an |another )?(?:quick )?(?:picture|photo|photograph|screen ?shot|shot|snapshot|snap|pic|look)(?: of| at)? (?:my|the|this) (?:\w+ )?(?:screen|window|page|desktop|display)"
    r"(?:,? (?:and|then|and then|to) (?:read|tell|explain|say|sum|summari[sz]e|describe|translate|see|check|look|give|help)\b.{0,80})?|"
    r"(?:take|get|grab) (?:a |an )?(?:screen ?shot|snapshot)(?:,? (?:and|then|and then|to) (?:read|tell|explain|say|sum|summari[sz]e|describe|translate)\b.{0,80})?|"
    r"what(?:'s| is| am i)?(?: (?:this|that|it))?(?: button| icon| thing)? ?(?:pointing (?:at|to)|under (?:my|the) (?:mouse|cursor|pointer))|"
    r"what (?:does|is) this (?:button|icon|link)(?: do| for)?|"
    r"(?:can you )?(?:see|read) (?:what(?:'s| is) )?(?:on |in )?(?:my|the) screen(?: and .{1,60})?|"
    r"(?:tell me )?what(?:'s| is) (?:on |in )?(?:my|the|this) (?:screen|window|page|web ?page)(?: (?:right )?now)?|"
    r"(?:tell me )?what(?:'s| is| does) this (?:error|message|page|window|screen)(?: (?:mean|say|about|saying))?|"
    r"(?:read|look at|see|explain|describe|summari[sz]e|translate|reply to|answer) (?:what(?:'s| is) on )?(?:my (?:screen|window|page)|this (?:screen|window|page|web ?page|error|article|message|email))(?: (?:to|for) me)?|"
    r"(?:read|look at|go through|explain|describe|summari[sz]e|sum up|shorten|simplify|translate|give me (?:a|the) (?:short |quick )?summary of) "
    r"(?:my (?:screen|window|page|tab)|(?:this|that|the|these)(?: \w+){0,2} (?:paragraphs?|text|passage|article|section|chapter|essay|story|post|thread|e?mail|message|slides?|pdf|document|tab|page|web ?page|screen|window)|this|what(?:'s| is))"
    r"(?: (?:that(?:'s| is) )?(?:open )?(?:on|in|from) (?:my|the|this) (?:screen|window|page|tab|browser))?"
    r"(?:,? (?:and|then|and then) (?:\w+ ){0,4}(?:sum|summari[sz]e|summary|explain|shorten|simplify|tell|translate|say|give)\b.{0,60})?(?: (?:to|for) me)?(?: (?:out loud|aloud|out))?|"
    r"(?:sum|summari[sz]e) (?:this|that|it) up(?: for me)?", re.I)
_CHANGE = re.compile(r"^(?:add|create|put|make|book|schedule|cancel|move|send|write|reply|set|delete|open)\b", re.I)


def lookup(said: str) -> tuple[str, dict[str, Any]] | None:
    """A question that needs live facts: fetch them before asking the model, so it can't
    guess. Anything that sounds personal is never put into a web search."""
    text = plain(_POLITE.sub("", said.strip()))
    if _LOOK.fullmatch(text):
        return "look_at_screen", {}
    if not _CHANGE.match(text):
        if _FILES.search(text) and settings.load()["folders"]:
            return "search_files", {"query": text}
        if _MAIL.search(text):
            who = re.search(r"\bfrom (?:my )?([\w .@-]{2,40})$", text, re.I)
            return "check_email", {"sender": who[1]} if who else {}
        if _CALENDAR.search(text):
            day = re.search(r"\b(today|tomorrow|(?:mon|tues|wednes|thurs|fri|satur|sun)day)\b", text, re.I)
            week = re.search(r"\bweek\b", text, re.I)
            return "calendar_events", {"day": day[1].lower() if day else "today", "days": 7 if week else 1}
    if _PRIVATE.search(text):
        return None
    if m := _WEATHER.search(text):
        city = _WHEN.sub("", m[1]).strip(" ,.?!")
        if len(city) > 1 and not re.match(r"(?:the|a|here|this|that)\b", city, re.I):
            return "get_weather", {"city": city}
    if _LIVE.search(text) and len(text.split()) >= 2:
        return "web_search", {"query": text.rstrip("?!. ")}
    return None
