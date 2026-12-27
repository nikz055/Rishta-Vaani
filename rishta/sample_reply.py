"""Replies in the sample family, so someone trying the app sees both sides of a chat.

Only for the ready-made sample family. Who replies: whoever the message names; if
nobody is named, Nani answers the grandchildren, and the youngest grandchild answers
Nani. The reply is written in that person's own language and then goes through the
same pipeline as any message, so the tester sees it arrive in theirs. Every such
message is marked as a sample reply, written by AI.
"""

from __future__ import annotations

import re

from rishta.languages import LANGUAGES
from rishta.message import Member, strip_chatter
from rishta.prep import in_script
from rishta.relationship import describe
from rishta.sarvam import SarvamClient, SarvamError, chat_text

MODEL = "sarvam-105b-conversations"

# When the model can't be reached (or offline tests): a warm, safe line per language.
FALLBACK = {
    "hi-IN": "हाँ बेटा, सब ठीक है। तुम अपना ध्यान रखना, और जल्दी फ़ोन करना।",
    "en-IN": "That's so lovely to hear! I'll call you this evening.",
    "ta-IN": "சரி, எல்லாம் நல்லா இருக்கு. உடம்பை பார்த்துக்கோங்க.",
    "ml-IN": "ശരി, എല്ലാം സുഖമാണ്. ശ്രദ്ധിച്ചോളൂ.",
}


def _words(m: Member) -> list[str]:
    return [w for w in (m.name, m.address_as, *m.pet_names) if w]


def pick_replier(sender: Member, members: list[Member], said: str, english: str = "") -> Member | None:
    """Whoever the message names; else Nani for the grandchildren, the youngest for Nani."""
    others = [m for m in members if m.id != sender.id]
    if not others:
        return None
    text = f"{said} {english}".lower()
    for m in others:
        if any(re.search(rf"(?<!\w){re.escape(w.lower())}(?!\w)", text) for w in _words(m)):
            return m
    if sender.generation > 0:                       # a child or grandchild wrote: Nani answers
        elders = sorted((m for m in others if m.generation == 0), key=lambda m: m.name)
        if elders:
            return elders[0]
    return max(others, key=lambda m: (m.generation, m.lang == "en-IN"))


def _calls(replier: Member, sender: Member) -> str:
    """What the replier calls the sender: a pet name, a family word, or the name."""
    if sender.pet_names:
        return sender.pet_names[0]
    return sender.address_as or sender.name


def write_reply(client: SarvamClient, replier: Member, sender: Member, said_en: str,
                recent: list[tuple[str, str]] = ()) -> tuple[str, float]:
    """The reply, in the replier's own language. Returns (text, ₹)."""
    lang = LANGUAGES.get(replier.lang, "English")
    if getattr(client.s, "mock", False):
        return FALLBACK.get(replier.lang, FALLBACK["en-IN"]), 0.0
    history = "\n".join(f"{who}: {t}" for who, t in list(recent)[-4:])
    system = (
        f"You are {replier.name}, {describe(replier.person(), sender.person())} of {sender.name} "
        f"in a warm Indian family. You speak only {lang}. Write the reply {replier.name} would send "
        f"in the family chat: {lang} only, in its own script, one or two short, natural sentences, "
        f"warm and everyday. Call {sender.name} \"{_calls(replier, sender)}\" if it fits. "
        "Answer what was asked; add at most one small everyday detail, only if it fits. Never invent "
        "serious news: no illness, accidents, deaths, money trouble or plans someone did not make. "
        "Reply with the message only."
    )
    user = (f"Recent chat:\n{history}\n\n" if history else "") + f'{sender.name} just said: "{said_en}"'
    try:
        r = client.chat([{"role": "system", "content": system}, {"role": "user", "content": user}],
                        model=MODEL, max_tokens=160, temperature=0.7)
    except SarvamError:
        return FALLBACK.get(replier.lang, FALLBACK["en-IN"]), 0.0
    text = strip_chatter(chat_text(r)).strip().strip('"“”').strip()
    if not text or len(text) > 400 or not in_script(text, replier.lang):
        return FALLBACK.get(replier.lang, FALLBACK["en-IN"]), r.inr
    return text, r.inr
