"""Hindi speech -> English text: one step or two?

  A: Saaras mode=translate                     (one call)
  B: Saaras mode=transcribe -> Mayura hi→en     (two calls, but leaves room for context)

For every clip it records latency and whether the terms that must survive
(Nani, beta, names...) appear in the English.

    python -m spikes.compare_hi_en --audio-dir recordings/ --terms recordings/terms.json

terms.json maps a file name to the words its English must contain, e.g.
    {"clip01.m4a": ["Nani", "beta"], "clip02.m4a": ["Annu"]}
Results go to out/compare_hi_en.csv.
"""

import argparse
import csv
import json
import statistics
import sys
from pathlib import Path

from rishta.config import REPO_ROOT
from rishta.sarvam import SarvamClient

AUDIO_EXT = {".wav", ".m4a", ".mp3", ".aac", ".ogg", ".opus", ".flac", ".webm", ".amr"}


def survived(text: str, terms: list[str]) -> int:
    low = text.lower()
    return sum(1 for t in terms if t.lower() in low)


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser()
    ap.add_argument("--audio-dir", type=Path, required=True)
    ap.add_argument("--terms", type=Path, help="JSON: file name -> terms that must survive")
    ap.add_argument("--keyterms", default="नानी,बेटा", help="comma list passed to Saaras")
    args = ap.parse_args()

    terms = json.loads(args.terms.read_text(encoding="utf-8")) if args.terms else {}
    keyterms = [k for k in args.keyterms.split(",") if k]
    clips = sorted(p for p in args.audio_dir.iterdir() if p.suffix.lower() in AUDIO_EXT)
    if not clips:
        sys.exit(f"no audio files in {args.audio_dir}")

    c = SarvamClient()
    rows = []
    for clip in clips:
        audio = clip.read_bytes()
        want = terms.get(clip.name, [])
        a = c.stt(audio, clip.name, mode="translate", keyterms=keyterms)
        b1 = c.stt(audio, clip.name, mode="transcribe", keyterms=keyterms)
        b2 = c.translate(b1.data["transcript"], "hi-IN", "en-IN")
        row = {
            "clip": clip.name,
            "a_ms": round(a.latency_ms),
            "b_ms": round(b1.latency_ms + b2.latency_ms),
            "a_text": a.data["transcript"],
            "hindi": b1.data["transcript"],
            "b_text": b2.data["translated_text"],
            "terms": len(want),
            "a_kept": survived(a.data["transcript"], want),
            "b_kept": survived(b2.data["translated_text"], want),
            "inr": round(a.inr + b1.inr + b2.inr, 4),
        }
        rows.append(row)
        print(f"{clip.name}: A {row['a_ms']} ms | B {row['b_ms']} ms | terms A {row['a_kept']}/{len(want)} B {row['b_kept']}/{len(want)}")
        print(f"    A: {row['a_text']}\n    B: {row['b_text']}")

    out = REPO_ROOT / "out" / "compare_hi_en.csv"
    out.parent.mkdir(exist_ok=True)
    with out.open("w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)

    total_terms = sum(r["terms"] for r in rows)
    print(f"\n{len(rows)} clips")
    print(f"latency median  A {statistics.median(r['a_ms'] for r in rows):.0f} ms   B {statistics.median(r['b_ms'] for r in rows):.0f} ms")
    if total_terms:
        print(f"terms kept      A {sum(r['a_kept'] for r in rows)}/{total_terms}   B {sum(r['b_kept'] for r in rows)}/{total_terms}")
    print(f"cost            ₹{sum(r['inr'] for r in rows):.4f}   ->  {out.relative_to(REPO_ROOT)}")


if __name__ == "__main__":
    main()
