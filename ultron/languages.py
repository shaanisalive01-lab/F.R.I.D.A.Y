"""The languages you can talk to Ultron in, chosen in the tray menu.

Whatever the language, the fixed command words ("volume up", "open YouTube") also work in English."""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass

from ultron import settings


@dataclass(frozen=True)
class Language:
    name: str
    english: str
    voice: str  # the first voice for it
    yes: str = r"(?!)"
    no: str = r"(?!)"
    claim: str = ""  # says "I did it"; ordinary answers are full of the same words, so only as a sentence of its own
    ask: str = "Shall I?"
    click: str = "Click the button on the screen to confirm."  # for what a spoken yes isn't enough for
    whisper: bool = False  # needs the larger speech model


ALL = {
    "en": Language("English", "English", "michael"),
    "hi": Language(
        "हिन्दी", "Hindi", "pratham", whisper=True, ask="क्या मैं कर दूँ?", click="पक्का करने के लिए स्क्रीन पर बटन दबाइए।",
        yes=r"(?:हाँ|हां|हा|जी|जी हाँ|जी हां|ठीक है|ठीक|कर दो|करो|कर दीजिए|कीजिए|भेज दो|भेजो|भ\S{0,2}ज दो|बिल्कुल|ओके|यस|haan|theek hai|kar do|bhej do)",
        no=r"(?:नहीं|नही|ना|मत करो|मत भेजो|रहने दो|रद्द करो|बाद में|नो|कैंसल|कैंसिल|nahi|rehne do)",
        claim=r"मैंने .*(?:भेज|लगा|खोल|सेट|सेव|जोड़|चला|कर) (?:दिया|दी|दिए|चुका)|मैं .*(?:भेज|लगा|खोल|कर) रह[ाी] हू[ँं]|"
              r"^\W*(?:(?:ठीक है|ओके|जी)[,।]? )?(?:हो गया|कर दिया|भेज दिया|लगा दिया)|(?:टाइमर|रिमाइंडर|अलार्म|मैसेज|संदेश|ईमेल) .*(?:सेट है|सेट हो गया|भेज दिया|लगा दिया|लग गया)"),
    "es": Language(
        "Español", "Spanish", "davefx", ask="¿Lo hago?", click="Pulsa el botón en la pantalla para confirmar.",
        yes=r"(?:s[ií]|vale|claro|adelante|hazlo|env[ií]alo|por favor|de acuerdo)", no=r"(?:no|cancela(?:r|lo)?|para|d[ée]jalo|ahora no|no gracias)",
        claim=r"^\W*(?:listo|hecho|enviado|abriendo|enviando|poniendo)\b|\bhe (?:puesto|enviado|abierto|guardado|creado|añadido)\b"),
    "fr": Language(
        "Français", "French", "siwis", ask="Je le fais ?", click="Clique sur le bouton à l'écran pour confirmer.",
        yes=r"(?:oui|ouais|d['’]accord|vas[- ]y|allez[- ]y|fais[- ]le|envoie[- ]le|s['’]il te pla[iî]t|bien s[uû]r)", no=r"(?:non|annule|arr[êe]te|pas maintenant|laisse tomber|non merci)",
        claim=r"^\W*(?:c['’]est (?:fait|bon)|fait|envoyé|j['’](?:ouvre|envoie))\b|\bj['’]ai (?:mis|envoyé|ouvert|enregistré|créé|ajouté)\b"),
    "de": Language(
        "Deutsch", "German", "thorsten", ask="Soll ich?", click="Klick zum Bestätigen auf den Knopf auf dem Bildschirm.",
        yes=r"(?:ja|jawohl|klar|gerne?|mach das|mach es|los|schick es ab|bitte|in ordnung)", no=r"(?:nein|nee|abbrechen|stopp?|jetzt nicht|lass es|nein danke)",
        claim=r"^\W*(?:erledigt|fertig|gesendet|ich (?:öffne|sende|stelle))\b|\bich habe\b.*\b(?:gesendet|gestellt|geöffnet|gespeichert|erstellt|hinzugefügt)\b"),
    "pt": Language(
        "Português", "Portuguese", "faber", ask="Posso fazer isso?", click="Clique no botão na tela para confirmar.",
        yes=r"(?:sim|claro|pode(?: ser)?|fa[çc]a isso|faz isso|envia|vai em frente|por favor|t[áa] bom)", no=r"(?:n[ãa]o|cancela(?:r)?|para|agora n[ãa]o|deixa|n[ãa]o obrigad[oa])",
        claim=r"^\W*(?:pronto|feito|enviado|abrindo|enviando|(?:eu )?(?:enviei|abri|salvei|criei|adicionei|defini))\b"),
}


def code() -> str:
    chosen = settings.load()["language"]
    return chosen if chosen in ALL else "en"


def now() -> Language:
    return ALL[code()]


def _only(pattern: str, text: str) -> bool:
    """The whole text is nothing but these words. (\\W would call Hindi vowel signs punctuation.)"""
    gap = r"[\s,.!?।¡¿…-]*"
    return re.fullmatch(rf"{gap}(?:(?:ultron|अल्ट्रॉन)?{gap}{pattern}(?=[\s,.!?।¡¿…-]|$){gap})+", text, re.I) is not None


def is_yes(text: str) -> bool:
    return _only(now().yes, text)


def is_no(text: str) -> bool:
    return _only(now().no, text)


def claims(text: str) -> bool:
    lang = now()
    return bool(lang.claim) and any(
        re.search(lang.claim, s, re.I) for s in re.split(r"(?<=[.!?।])\s+", text) if not s.rstrip().endswith("?"))


_SOUND = str.maketrans({
    **dict(zip("अआइईउऊएऐओऔऑ", "uuiiuueeooo", strict=True)), **dict(zip("ािीुूेैोौॉॅ", "aiiuueeoooe", strict=True)),
    **dict(zip("लळरटठतथडदनणमसशकखगप", "llrttttddnnmsskkgp", strict=True)), "ं": "n", "ँ": "n", "्": None, "़": None,
    **dict(zip("ултронамеэ", "ultronamee", strict=True)), "ь": None, "ю": "u", "і": "i",
})


def sound(word: str) -> str:
    """How a word sounds in our letters, well enough to recognise a name: अल्ट्रॉन -> ultron."""
    latin = unicodedata.normalize("NFKD", word.lower().translate(_SOUND))
    return re.sub(r"[^a-z0-9]", "", latin) if latin.isascii() or any("a" <= c <= "z" for c in latin) else re.sub(r"\W", "", word).lower()
