"""Call each API once and print latency and cost.

    python -m spikes.run_spikes                       # makes its own Hindi audio with TTS
    python -m spikes.run_spikes --audio clip.wav      # uses your recording for speech to text
    python -m spikes.run_spikes --only tts,stt        # a subset

Generated audio is written to out/.
"""

import argparse
import base64
import sys
from pathlib import Path

from rishta.config import REPO_ROOT
from rishta.sarvam import Result, SarvamClient

OUT = REPO_ROOT / "out"
STEPS = ["tts", "stt", "translate", "decide", "chat"]

HI_RESPECTFUL = "नानी, आपने खाना खा लिया?"
HI_INFORMAL = "तुमने खाना खाया?"
EN_CHILD = "Did you eat? I miss you so much."
RESPECT_QUESTION = {
    "respectful": {
        "type": "noul",
        "instructions": "Is this Hindi sentence respectful and natural for a grandchild to say to their grandmother?",
    }
}
REWRITE_PROMPT = (
    "You fix Hindi sentences that a grandchild says to their grandmother (Nani). "
    "Make the sentence respectful and warm: use aap and the matching verb forms, never tu or tum. "
    "Keep it natural and spoken, not formal or literary. Keep the meaning, numbers, negation and "
    "names exactly. Reply with the corrected sentence only."
)

rows: list[tuple[str, Result, str]] = []


def show(label: str, r: Result, output: str) -> None:
    rows.append((label, r, output))
    tag = "mock" if r.mock else ("cache" if r.cached else "live")
    print(f"{label:<28} {r.latency_ms:8.0f} ms  ₹{r.inr:.4f}  [{tag}]  {output}")


def save_audio(r: Result, name: str) -> Path:
    OUT.mkdir(exist_ok=True)
    path = OUT / name
    path.write_bytes(base64.b64decode(r.data["audios"][0]))
    return path


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser()
    ap.add_argument("--audio", type=Path, help="Hindi recording for speech to text")
    ap.add_argument("--only", default=",".join(STEPS), help=f"comma list of {STEPS}")
    args = ap.parse_args()
    only = set(args.only.split(","))
    c = SarvamClient()
    print(f"mode: {'MOCK' if c.s.mock else 'LIVE'}   caps: ₹{c.s.run_cap_inr} per run, ₹{c.s.daily_cap_inr} per day\n")

    audio, filename = None, None
    if args.audio:
        audio, filename = args.audio.read_bytes(), args.audio.name

    if "tts" in only:
        r = c.tts(HI_RESPECTFUL, "hi-IN", pace=0.85)
        path = save_audio(r, "tts_hi.wav")
        show("tts hi (pace 0.85)", r, str(path.relative_to(REPO_ROOT)))
        if audio is None:
            audio, filename = path.read_bytes(), path.name
        r = c.tts("Did you eat, beta? Come home soon.", "en-IN")
        show("tts en", r, str(save_audio(r, "tts_en.wav").relative_to(REPO_ROOT)))

    if "stt" in only:
        if audio is None:
            print("stt: skipped (give --audio or include tts)")
        else:
            keyterms = ["नानी", "बेटा"]
            r = c.stt(audio, filename, mode="transcribe", keyterms=keyterms)
            show("stt transcribe", r, r.data["transcript"])
            r = c.stt(audio, filename, mode="translate", keyterms=keyterms)
            show("stt translate (one step)", r, r.data["transcript"])

    if "translate" in only:
        r = c.translate(EN_CHILD, "en-IN", "hi-IN", speaker_gender="Female")
        show("translate en→hi", r, r.data["translated_text"])
        r = c.translate(HI_RESPECTFUL, "hi-IN", "en-IN")
        show("translate hi→en", r, r.data["translated_text"])

    if "decide" in only:
        for sentence in (HI_RESPECTFUL, HI_INFORMAL):
            r = c.decide(sentence, RESPECT_QUESTION)
            p = r.data["answers"]["respectful"]["noul"]
            show("prism respectful?", r, f"p(yes)={p:.3f}  {sentence}")

    if "chat" in only:
        r = c.chat(
            [
                {"role": "system", "content": REWRITE_PROMPT},
                {"role": "user", "content": HI_INFORMAL},
            ]
        )
        show("105B rewrite", r, r.data["choices"][0]["message"]["content"].strip())

    total = sum(r.inr for _, r, _ in rows)
    print(f"\n{len(rows)} calls, ₹{total:.4f} this run. Today so far: ₹{c.ledger.spent_today():.4f}")


if __name__ == "__main__":
    main()
