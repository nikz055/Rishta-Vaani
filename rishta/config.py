"""Settings read from the environment (and .env in the repo root)."""

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

REPO_ROOT = Path(__file__).resolve().parent.parent
load_dotenv(REPO_ROOT / ".env")


def _flag(name: str, default: str) -> bool:
    return os.getenv(name, default).strip().lower() in {"1", "true", "yes"}


@dataclass(frozen=True)
class Settings:
    api_key: str
    mock: bool
    use_cache: bool
    daily_cap_inr: float
    run_cap_inr: float
    log_dir: Path
    cache_dir: Path

    @classmethod
    def from_env(cls) -> "Settings":
        return cls(
            api_key=os.getenv("SARVAM_API_KEY", "").strip(),
            mock=_flag("MOCK", "0"),
            use_cache=_flag("USE_CACHE", "1"),
            daily_cap_inr=float(os.getenv("DAILY_CAP_INR", "150")),
            run_cap_inr=float(os.getenv("RUN_CAP_INR", "50")),
            log_dir=Path(os.getenv("LOG_DIR", REPO_ROOT / "logs")),
            cache_dir=Path(os.getenv("CACHE_DIR", REPO_ROOT / ".cache")),
        )
