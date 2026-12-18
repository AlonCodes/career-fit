"""Settings loaded from the local .env file. Nothing here is user-editable in the UI."""
from pathlib import Path
import os

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")

DATA_DIR = ROOT / "data"
DATA_DIR.mkdir(exist_ok=True)
DB_PATH = DATA_DIR / "career_fit.db"

LLM_PROVIDER = os.getenv("LLM_PROVIDER", "gemini").lower()
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-3.5-flash")
# Used for the rest of the day once the main model's free daily quota (about 20 requests) runs out. Empty = no fallback.
GEMINI_FALLBACK_MODEL = os.getenv("GEMINI_FALLBACK_MODEL", "gemini-3.5-flash-lite")

# Optional: a folder with CV PDFs to import on first run. CVs can also be created or uploaded in the app.
CV_DIR = Path(os.getenv("CV_DIR")) if os.getenv("CV_DIR", "").strip() else None
ENV_FILE = ROOT / ".env"


def api_key() -> str:
    """Read on every call, so a key entered in the app works at once."""
    return os.getenv("GEMINI_API_KEY", "").strip()


def save_api_key(key: str) -> None:
    """Store the key in .env (git-ignored, stays on this computer) and use it from now on."""
    lines = ENV_FILE.read_text(encoding="utf-8").splitlines() if ENV_FILE.exists() else []
    lines = [l for l in lines if not l.startswith("GEMINI_API_KEY=")] + [f"GEMINI_API_KEY={key}"]
    ENV_FILE.write_text("\n".join(lines) + "\n", encoding="utf-8")
    os.environ["GEMINI_API_KEY"] = key

# Be polite to job sites: pause between requests
REQUEST_DELAY_SECONDS = float(os.getenv("REQUEST_DELAY_SECONDS", "2.5"))
USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0 Safari/537.36"
)
