"""One spoken turn: speech -> text -> translation -> speech.

No web code here, so the same function serves the live app and offline runs.
"""

import json
import time
from dataclasses import asdict, dataclass, field

from rishta.languages import GENDERS, check_language
from rishta.sarvam import SarvamClient

MAX_TRANSLATE_CHARS = 1000  # the translation API's limit per request


def translation_settings(target: str, source: str | None = None) -> dict:
    """Which translation model to use for a target language.

    Into English, Mayura's everyday style often answers in Hindi written in Latin
    letters when the sentence has a family word ("Beta, aapki studies kaisi hai?"),
    so English goes through Sarvam Translate, which gives plain English.

    Into Indian languages the listener is usually an elder. Mayura's modern style
    keeps many English words ("क्या आपने आज अपनी medicine properly ली?"), while its
    classic style uses the elder's own words ("क्या आपने आज अपनी दवा ठीक से ली?") and
    still keeps the respectful form and the speaker's gender.
    """
    Between two Indian languages Mayura kept English words and even lost the
    meaning (Hindi "दवाई समय पर लेना" came out in Tamil as something about medicine
    fading), so those pairs also go through Sarvam Translate.
    """
    if target == "en-IN" or (source is not None and source != "en-IN"):
        return {"model": "sarvam-translate:v1", "mode": "formal"}
    return {"model": "mayura:v1", "mode": "classic-colloquial"}


class TurnError(ValueError):
    """A problem the speaker can fix; the message is safe to show them."""


@dataclass
class Turn:
    source: str
    target: str
    heard: str
    translated: str
    audio_b64: str
    stages_ms: dict = field(default_factory=dict)
    total_ms: float = 0.0
    inr: float = 0.0
    mock: bool = False
    cached: bool = False

    def to_dict(self) -> dict:
        return asdict(self)


def translate_turn(
    client: SarvamClient,
    audio: bytes,
    source: str,
    target: str,
    speaker_gender: str | None = None,
    keyterms: list[str] | None = None,
) -> Turn:
    check_language(source)
    check_language(target)
    if source == target:
        raise TurnError("Speaker and listener languages are the same.")
    if speaker_gender is not None and speaker_gender not in GENDERS:
        raise TurnError(f"Unknown speaker gender: {speaker_gender}")

    t0 = time.perf_counter()
    stt = client.stt(audio, filename="turn.wav", mode="transcribe",
                     language_code=source, keyterms=keyterms)
    heard = (stt.data.get("transcript") or "").strip()
    if not heard:
        raise TurnError("Couldn't hear any words. Please try again, a little closer to the mic.")
    if len(heard) > MAX_TRANSLATE_CHARS:
        raise TurnError("That was too long to translate in one go. Please say it in shorter parts.")

    settings = translation_settings(target, source)
    gender = speaker_gender if settings["model"].startswith("mayura") else None
    tr = client.translate(heard, source, target, speaker_gender=gender, **settings)
    translated = (tr.data.get("translated_text") or "").strip()
    if not translated:
        raise TurnError("The translation came back empty. Please try again.")

    # Listeners of Indian languages here are often elders, so speak a little slower.
    tts = client.tts(translated, target, pace=1.0 if target == "en-IN" else 0.9)

    results = {"stt": stt, "translate": tr, "tts": tts}
    turn = Turn(
        source=source,
        target=target,
        heard=heard,
        translated=translated,
        audio_b64=tts.data["audios"][0],
        stages_ms={k: round(r.latency_ms, 1) for k, r in results.items()},
        total_ms=round((time.perf_counter() - t0) * 1000, 1),
        inr=round(sum(r.inr for r in results.values()), 4),
        mock=any(r.mock for r in results.values()),
        cached=all(r.cached for r in results.values()),
    )
    _log(client, turn)
    return turn


def _log(client: SarvamClient, turn: Turn) -> None:
    """Numbers only: what people say is never written to the log."""
    path = client.s.log_dir / "turns.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    row = {
        "ts": time.time(),
        "source": turn.source,
        "target": turn.target,
        "heard_chars": len(turn.heard),
        "translated_chars": len(turn.translated),
        "stages_ms": turn.stages_ms,
        "total_ms": turn.total_ms,
        "inr": turn.inr,
        "mock": turn.mock,
        "cached": turn.cached,
    }
    with path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(row) + "\n")
