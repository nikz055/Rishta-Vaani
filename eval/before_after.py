"""Before and after: plain translation vs Rishta Vaani, on annotated test lines.

    python -m eval.before_after --lines path/to/lines.jsonl [more.jsonl] --max-inr 20

Each line says what must come through (family words, numbers, "don't", medicine) and
which forms are wrong for the relationship (तुम/तू to an elder). Both systems translate
every line; simple word rules score them. The rules are written per line in the test
file, not taken from Rishta Vaani's own checker, so the system does not grade itself.

  plain        one Mayura call with its default settings (what a standard pipeline does)
  rishta       the full message pipeline: family profile, model routing, relationship
               layer and meaning check

Responses are cached, so a re-run costs nothing. Stops when the spend passes --max-inr.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import unicodedata
from pathlib import Path

from rishta.message import Member, process_message, strip_chatter
from rishta.sarvam import SarvamClient

PEOPLE = {
    "Meena": dict(gender="female", generation=0, lang="hi-IN", address_as="Nani"),
    "Mohan": dict(gender="male", generation=0, lang="hi-IN", address_as="Dadaji"),
    "Ananya": dict(gender="female", generation=2, lang="en-IN", pet_names=("Annu", "गुड़िया")),
    "Arjun": dict(gender="male", generation=2, lang="en-IN", pet_names=("Chintu",)),
}


def member(name: str, i: int) -> Member:
    return Member(id=str(i), name=name, **PEOPLE[name])


def _norm(text: str) -> str:
    text = "".join(str(unicodedata.digit(c)) if c.isdigit() else c for c in text)
    # Spelling with or without the nukta dot (हफ्ते, हफ़्ते) is the same word.
    return unicodedata.normalize("NFC", unicodedata.normalize("NFD", text).replace("\u093c", "")).lower()


def has(text: str, pattern: str) -> bool:
    """Any of the "|"-separated forms is in the text. A trailing * means any ending."""
    t = _norm(text)
    for alt in pattern.split("|"):
        alt = _norm(alt.strip())
        if not alt:
            continue
        stem = alt.rstrip("*")
        if stem.isdigit():                                  # a number: 12 also in "12th"
            rx = rf"(?<!\d){stem}(?!\d)"
            if re.search(rx, t):
                return True
        elif re.fullmatch(r"[a-z0-9' .-]+", stem):        # Latin: whole words, plural and -ing too
            rx = rf"(?<![a-z]){re.escape(stem)}" + (r"[a-z]*" if alt.endswith("*") else r"(?:s|es|ed|ing)?(?![a-z])")
            if re.search(rx, t):
                return True
        else:                                               # Indian scripts: whole words too
            # Letters and signs end a word; the full stops । and ॥ do not belong to it.
            rx = rf"(?<![\w\u0900-\u0963\u0966-\u097F]){re.escape(stem)}" + (
                r"\S*" if alt.endswith("*") else r"(?![\w\u0900-\u0963\u0966-\u097F])")
            if re.search(rx, t):
                return True
    return False


def score(line: dict, out: str) -> dict:
    keep = [p for p in line["must_keep"] if not has(out, p)]
    exact = [p for p in line["must_preserve_exactly"] if not has(out, p)]
    rude = [p for p in line["unacceptable_expressions"] if has(out, p)]
    gender = [p for p in line.get("wrong_gender_forms", []) if has(out, p)]
    stiff = [p for p in line.get("too_stiff_expressions", []) if has(out, p)]
    checks = {}
    if line["must_keep"]:
        checks["family_words"] = not keep
    if line["unacceptable_expressions"] or line.get("wrong_gender_forms"):
        checks["respect"] = not rude and not gender
    if line["must_preserve_exactly"]:
        checks["meaning"] = not exact
    return {"checks": checks, "all_ok": all(checks.values()), "missing_family": keep,
            "missing_meaning": exact, "wrong_register": rude, "wrong_gender": gender, "stiff": stiff}


def run(client: SarvamClient, line: dict, earlier: dict | None = None) -> tuple[dict, float]:
    rel = line["relationship"]
    speaker, listener = member(rel["speaker_name"], 0), member(rel["listener_name"], 1)
    text = line["transcript"]
    p = client.translate(text, speaker.lang, listener.lang)
    plain = strip_chatter(p.data.get("translated_text") or "")
    earlier = earlier or {}
    context = [(earlier[i]["relationship"]["speaker_name"], earlier[i]["transcript"])
               for i in line.get("context_turn_ids", []) if i in earlier]
    r = process_message(client, speaker, [speaker, listener], text=text, context=context)
    ours = r.deliveries[listener.id].text
    return {"plain": plain, "rishta": ours,
            "rishta_ms": r.total_ms, "notes": [n["text"] for n in r.deliveries[listener.id].notes]}, p.inr + r.inr


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--lines", nargs="+", required=True)
    ap.add_argument("--max-inr", type=float, default=20.0)
    ap.add_argument("--out", default="")
    a = ap.parse_args(argv)

    lines = [json.loads(l) for f in a.lines for l in Path(f).read_text(encoding="utf-8").splitlines() if l.strip()]
    by_id = {l["id"]: l for l in lines}
    client = SarvamClient()
    spent, rows = 0.0, []
    for line in lines:
        if spent > a.max_inr:
            print(f"stopped: spend ₹{spent:.2f} passed the cap", file=sys.stderr)
            break
        got, inr = run(client, line, by_id)
        spent += inr
        rows.append({"id": line["id"], "direction": line["direction"], "category": line["category"],
                     "text": line["transcript"], **got,
                     "plain_score": score(line, got["plain"]), "rishta_score": score(line, got["rishta"])})

    def rate(system: str, check: str, direction: str | None = None):
        xs = [r[f"{system}_score"]["checks"][check] for r in rows
              if check in r[f"{system}_score"]["checks"] and (direction is None or r["direction"] == direction)]
        return sum(xs), len(xs)

    summary = {}
    for check in ("family_words", "respect", "meaning"):
        for d in (None, "hi-en", "en-hi"):
            p, n = rate("plain", check, d)
            q, _ = rate("rishta", check, d)
            if n:
                summary[f"{check}{'' if d is None else ' ' + d}"] = {"plain": p, "rishta": q, "lines": n}
    allp = sum(r["plain_score"]["all_ok"] for r in rows)
    allq = sum(r["rishta_score"]["all_ok"] for r in rows)
    summary["every check on the line"] = {"plain": allp, "rishta": allq, "lines": len(rows)}
    summary["stiff wording (lower is better)"] = {
        "plain": sum(bool(r["plain_score"]["stiff"]) for r in rows),
        "rishta": sum(bool(r["rishta_score"]["stiff"]) for r in rows), "lines": len(rows)}

    print(f"\n{len(rows)} lines, spend ₹{spent:.2f}\n")
    print(f"{'check':34} {'plain':>10} {'rishta':>10}")
    for k, v in summary.items():
        print(f"{k:34} {v['plain']:>4}/{v['lines']:<5} {v['rishta']:>4}/{v['lines']:<5}")
    print("\nlines where the two differ:")
    for r in rows:
        if r["plain_score"]["all_ok"] != r["rishta_score"]["all_ok"]:
            better = "rishta" if r["rishta_score"]["all_ok"] else "PLAIN"
            print(f"  {r['id']} [{better} better] {r['text']}\n     plain:  {r['plain']}\n     rishta: {r['rishta']}")
    print("\nlines both get wrong:")
    for r in rows:
        if not r["plain_score"]["all_ok"] and not r["rishta_score"]["all_ok"]:
            s = r["rishta_score"]
            print(f"  {r['id']} {r['text']}\n     rishta: {r['rishta']}  "
                  f"(missing {s['missing_family'] + s['missing_meaning']}, wrong {s['wrong_register'] + s['wrong_gender']})")

    if a.out:
        Path(a.out).parent.mkdir(parents=True, exist_ok=True)
        Path(a.out).write_text(json.dumps({"spend_inr": round(spent, 3), "summary": summary, "rows": rows},
                                          ensure_ascii=False, indent=1), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
