"""One spoken turn: speech -> text -> translation -> speech.

No web code here, so the same function serves the live app and offline runs.
"""

import json
import time
from dataclasses import asdict, dataclass, field

from rishta.languages import GENDERS, check_language
from rishta.sarvam import SarvamClient

MAX_TRANSLATE_CHARS = 1000  # Mayura's limit per request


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

    tr = client.translate(heard, source, target, speaker_gender=speaker_gender)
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
