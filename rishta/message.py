"""One family message: spoken or typed, in any language, delivered to everyone in theirs.

    speech  -> Saaras (language detected) ┐
    text    -> text language ID           ┴-> one translation per listening language
            -> relationship check per listener (if rishta.relationship is present)

Speech for each listener is made later, only when someone plays it (see the server).
No web code here, so the same function serves the live app and offline runs.
"""

from __future__ import annotations

import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass, field

from rishta.languages import LANGUAGES
from rishta.sarvam import SarvamClient
from rishta.turn import MAX_TRANSLATE_CHARS, TurnError, translation_settings

try:  # the relationship layer is optional: without it, translations pass through unchanged
    from rishta.relationship import Person, relate
except ImportError:  # pragma: no cover - depends on which modules are installed
    Person = None
    relate = None

MAX_TEXT_CHARS = 500
GENERATIONS = (0, 1, 2)  # grandparent, parent / aunt / uncle, grandchild


@dataclass
class Member:
    id: str
    name: str
    gender: str          # "female" | "male"
    generation: int      # 0 grandparent, 1 parent, 2 grandchild
    lang: str            # the language this person reads and hears in
    address_as: str = "" # what the younger ones call them: "Nani", "Mummy"
    pet_names: tuple[str, ...] = ()

    def __post_init__(self):
        self.name = (self.name or "").strip()[:40]
        if not self.name:
            raise ValueError("Every family member needs a name.")
        if self.gender not in ("female", "male"):
            raise ValueError(f"Unknown gender for {self.name}.")
        if self.generation not in GENERATIONS:
            raise ValueError(f"Unknown generation for {self.name}.")
        if self.lang not in LANGUAGES:
            raise ValueError(f"Unsupported language for {self.name}: {self.lang}")
        self.address_as = (self.address_as or "").strip()[:30]
        self.pet_names = tuple(p.strip()[:30] for p in self.pet_names if p and p.strip())[:3]

    @property
    def is_elder(self) -> bool:
        return self.generation == 0

    def public(self) -> dict:
        d = asdict(self)
        d["pet_names"] = list(self.pet_names)
        d["lang_name"] = LANGUAGES[self.lang]
        d["is_elder"] = self.is_elder
        return d

    def person(self):
        return Person(self.name, self.gender, self.generation, self.address_as, self.pet_names)


@dataclass
class Delivery:
    lang: str
    text: str
    translated: bool              # False when the listener shares the sender's language
    notes: list = field(default_factory=list)
    changed: bool = False         # the relationship rewrite was used
    kept_original: bool = False   # a rewrite was rejected by the safety check


@dataclass
class Processed:
    source_lang: str
    source_text: str
    deliveries: dict[str, Delivery]
    stages_ms: dict = field(default_factory=dict)
    total_ms: float = 0.0
    inr: float = 0.0
    mock: bool = False


def keyterms_for(members: list[Member]) -> list[str]:
    """Names the speech recogniser should expect: names, how people are addressed, pet names."""
    terms: list[str] = []
    for m in members:
        for t in (m.name, m.address_as, *m.pet_names):
            if t and t not in terms:
                terms.append(t)
    return terms[:50]


def process_message(
    client: SarvamClient,
    sender: Member,
    members: list[Member],
    audio: bytes | None = None,
    text: str | None = None,
) -> Processed:
    if (audio is None) == (text is None):
        raise TurnError("Send either a voice message or text.")
    t0 = time.perf_counter()
    stages: dict[str, float] = {}
    inr = 0.0
    mock = False

    if audio is not None:
        r = client.stt(audio, filename="message.wav", mode="transcribe",
                       language_code="unknown", keyterms=keyterms_for(members))
        source_text = (r.data.get("transcript") or "").strip()
        detected = r.data.get("language_code")
        stages["speech_to_text"] = r.latency_ms
        if not source_text:
            raise TurnError("Couldn't hear any words. Please try again, a little closer to the phone.")
    else:
        source_text = (text or "").strip()
        if not source_text:
            raise TurnError("The message is empty.")
        if len(source_text) > MAX_TEXT_CHARS:
            raise TurnError(f"Please keep a message under {MAX_TEXT_CHARS} characters.")
        r = client.text_lid(source_text)
        detected = r.data.get("language_code")
        stages["detect_language"] = r.latency_ms
    inr += r.inr
    mock |= r.mock
    if len(source_text) > MAX_TRANSLATE_CHARS:
        raise TurnError("That was too long to translate in one go. Please send it in shorter parts.")

    # Detection can miss on very short messages; the sender's own language is the fallback.
    source_lang = detected if detected in LANGUAGES else sender.lang

    listeners = [m for m in members if m.id != sender.id]
    targets = sorted({m.lang for m in listeners if m.lang != source_lang})

    def translate(target: str):
        settings = translation_settings(target, source_lang)
        gender = sender.gender.title() if settings["model"].startswith("mayura") else None
        return target, client.translate(source_text, source_lang, target,
                                        speaker_gender=gender, **settings)

    t_tr = time.perf_counter()
    translations: dict[str, str] = {}
    if targets:
        with ThreadPoolExecutor(max_workers=min(4, len(targets))) as pool:
            for target, res in pool.map(translate, targets):
                out = (res.data.get("translated_text") or "").strip()
                if not out:
                    raise TurnError("A translation came back empty. Please try again.")
                translations[target] = out
                inr += res.inr
                mock |= res.mock
        stages["translate"] = (time.perf_counter() - t_tr) * 1000

    t_rel = time.perf_counter()
    family = [m.person() for m in members] if relate else []
    deliveries: dict[str, Delivery] = {
        sender.id: Delivery(lang=source_lang, text=source_text, translated=False)
    }
    for m in listeners:
        if m.lang == source_lang:
            deliveries[m.id] = Delivery(lang=m.lang, text=source_text, translated=False)
            continue
        out = translations[m.lang]
        if relate is None:
            deliveries[m.id] = Delivery(lang=m.lang, text=out, translated=True)
            continue
        rel = relate(client, source_text=source_text, source_lang=source_lang,
                     translated=out, target_lang=m.lang, speaker=sender.person(),
                     listener=m.person(), family=family)
        inr += rel.inr
        deliveries[m.id] = Delivery(lang=m.lang, text=rel.text, translated=True,
                                    notes=list(rel.notes), changed=rel.changed,
                                    kept_original=rel.kept_original)
    if relate is not None and listeners:
        stages["relationship"] = (time.perf_counter() - t_rel) * 1000

    return Processed(
        source_lang=source_lang,
        source_text=source_text,
        deliveries=deliveries,
        stages_ms={k: round(v, 1) for k, v in stages.items()},
        total_ms=round((time.perf_counter() - t0) * 1000, 1),
        inr=round(inr, 4),
        mock=mock,
    )
