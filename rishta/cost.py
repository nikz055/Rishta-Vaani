"""Price list, a spending ledger, and hard caps.

Prices are pay-as-you-go rupees from docs.sarvam.ai/api/getting-started/pricing
(checked 25 Dec 2026). Run `python -m rishta.cost` to see today's spending.
"""

import json
import math
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path

IST = timezone(timedelta(hours=5, minutes=30))

STT_PER_MIN = 0.49                      # billed per second
DICTATE_PER_MIN = 0.50                  # Dictate, pay as you go
DOC_PER_PAGE = 1.50                     # Document AI parse: a cautious estimate per page, check the dashboard
TTS_PER_1K_CHARS = {"bulbul:v4-flash": 2.00, "bulbul:v3": 3.00}
TRANSLATE_PER_1K_CHARS = 2.00
LID_PER_1K_CHARS = 0.35
TOKENS_PER_1M = {                       # (input, output)
    "sarvam-105b": (10.0, 25.0),
    "sarvam-105b-conversations": (10.0, 25.0),
    "sarvam-prism": (4.0, 0.0),
    "glm5.3-flash": (13.5, 45.0),          # Token Factory; reasoning billed as output
}
STT_MAX_REST_SECONDS = 30               # REST limit, so a safe upper bound


class BudgetExceeded(RuntimeError):
    pass


def stt_cost(seconds: float | None) -> float:
    billed = STT_MAX_REST_SECONDS if seconds is None else math.ceil(seconds)
    return billed * STT_PER_MIN / 60


def dictate_cost(seconds: float | None) -> float:
    return round(((seconds or 180) / 60) * DICTATE_PER_MIN, 4)


def doc_cost(pages: int = 1) -> float:
    return round(pages * DOC_PER_PAGE, 4)


def tts_cost(text: str, model: str) -> float:
    return len(text) * TTS_PER_1K_CHARS[model] / 1000


def translate_cost(text: str) -> float:
    return len(text) * TRANSLATE_PER_1K_CHARS / 1000


def lid_cost(text: str) -> float:
    return len(text) * LID_PER_1K_CHARS / 1000


def token_cost(model: str, input_tokens: int, output_tokens: int) -> float:
    rate_in, rate_out = TOKENS_PER_1M[model]
    return (input_tokens * rate_in + output_tokens * rate_out) / 1_000_000


def estimate_tokens(text: str) -> int:
    """Rough upper bound used only for the pre-call cap check."""
    return max(1, len(text) // 2)


def today_ist() -> str:
    return datetime.now(IST).date().isoformat()


class Ledger:
    """Append-only JSONL record of every paid call, with daily and per-run caps."""

    def __init__(self, path: Path, daily_cap: float, run_cap: float):
        self.path = path
        self.daily_cap = daily_cap
        self.run_cap = run_cap
        self.run_spent = 0.0

    def _entries(self):
        if not self.path.exists():
            return
        with self.path.open(encoding="utf-8") as f:
            for line in f:
                if line.strip():
                    yield json.loads(line)

    def spent_today(self) -> float:
        day = today_ist()
        return sum(e["inr"] for e in self._entries() if e["day"] == day)

    def check(self, estimate: float, product: str) -> None:
        if self.run_spent + estimate > self.run_cap:
            raise BudgetExceeded(
                f"{product}: run cap ₹{self.run_cap:.2f} would be passed "
                f"(spent ₹{self.run_spent:.2f} this run, next call up to ₹{estimate:.3f})"
            )
        today = self.spent_today()
        if today + estimate > self.daily_cap:
            raise BudgetExceeded(
                f"{product}: daily cap ₹{self.daily_cap:.2f} would be passed "
                f"(spent ₹{today:.2f} today, next call up to ₹{estimate:.3f})"
            )

    def record(self, product: str, inr: float, detail: dict) -> None:
        self.run_spent += inr
        self.path.parent.mkdir(parents=True, exist_ok=True)
        entry = {
            "ts": datetime.now(IST).isoformat(timespec="seconds"),
            "day": today_ist(),
            "product": product,
            "inr": round(inr, 5),
            **detail,
        }
        with self.path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(entry, ensure_ascii=False) + "\n")

    def summary(self, day: str | None = None) -> dict[str, float]:
        day = day or today_ist()
        totals: dict[str, float] = defaultdict(float)
        for e in self._entries():
            if e["day"] == day:
                totals[e["product"]] += e["inr"]
        return dict(totals)


def main() -> None:
    import sys

    from rishta.config import Settings

    sys.stdout.reconfigure(encoding="utf-8")
    s = Settings.from_env()
    ledger = Ledger(s.log_dir / "cost.jsonl", s.daily_cap_inr, s.run_cap_inr)
    totals = ledger.summary()
    print(f"Spending on {today_ist()} (IST):")
    for product, inr in sorted(totals.items()):
        print(f"  {product:<10} ₹{inr:.3f}")
    print(f"  {'total':<10} ₹{sum(totals.values()):.3f}  (daily cap ₹{s.daily_cap_inr:.2f})")


if __name__ == "__main__":
    main()
