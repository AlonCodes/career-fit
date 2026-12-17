"""One scan: search every enabled site for every keyword, store new jobs, then score them."""
import re
import threading
from datetime import datetime

from . import db, scoring
from .scrapers import SOURCES
from .scrapers.base import Fetcher, SourceBlocked

# Progress of the scan that's running (read by the API)
state = {"running": False, "message": "", "started": None, "result": None}
_lock = threading.Lock()


def _norm(s: str) -> str:
    return re.sub(r"[^\w]+", " ", (s or "").lower()).strip()


def _store(c, job, track: str) -> bool:
    """Insert a job unless we already have it (same site id, or same title + company from another site)."""
    if c.execute("SELECT 1 FROM jobs WHERE source = ? AND external_id = ?", (job.source, job.external_id)).fetchone():
        return False
    for r in c.execute("SELECT title, company FROM jobs WHERE company = ?", (job.company,)):
        if _norm(r["title"]) == _norm(job.title):
            return False
    c.execute("""INSERT INTO jobs (source, external_id, title, company, location, url, description, posted_text, posted_at, track)
                 VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
              (job.source, job.external_id, job.title, job.company, job.location, job.url,
               job.description, job.posted_text, job.posted_at, track))
    return True


def run(score: bool = True, max_score: int = 40) -> dict:
    if not _lock.acquire(blocking=False):
        return {"error": "A scan is already running"}
    state.update(running=True, started=datetime.now().isoformat(timespec="seconds"), result=None)
    summary = {"sources": {}, "new": 0}
    try:
        settings = db.get_settings()
        keywords = db.get_keywords()
        fetch = Fetcher()
        for name, module in SOURCES.items():
            if not settings["sources"].get(name, True):
                continue
            found = new = 0
            error = None
            with db.connect() as c:
                log_id = c.execute("INSERT INTO scan_log (source) VALUES (?)", (name,)).lastrowid
            try:
                for track, words in keywords.items():
                    for w in words:
                        state["message"] = f"Searching {name} for “{w['word']}”"
                        jobs = module.search(fetch, w["word"])
                        found += len(jobs)
                        for job in jobs:
                            with db.connect() as c:
                                is_new = _store(c, job, track)
                            new += is_new
                            if is_new and name == "linkedin":
                                # LinkedIn's list has no text: fetch it for new jobs only
                                state["message"] = f"Reading {job.title[:50]} on LinkedIn"
                                desc = module.fetch_description(fetch, job)
                                with db.connect() as c:
                                    c.execute("UPDATE jobs SET description = ? WHERE source = ? AND external_id = ?",
                                              (desc, name, job.external_id))
            except SourceBlocked as e:
                error = str(e)
            except Exception as e:                      # one broken site must not stop the others
                error = f"{type(e).__name__}: {e}"
            with db.connect() as c:
                c.execute("UPDATE scan_log SET finished = datetime('now'), found = ?, new = ?, error = ? WHERE id = ?",
                          (found, new, error, log_id))
            summary["sources"][name] = {"found": found, "new": new, "error": error}
            summary["new"] += new
        fetch.close()
        if score:
            summary["scoring"] = scoring.score_pending(limit=max_score, on_progress=lambda m: state.update(message=m))
        return summary
    finally:
        state.update(running=False, message="", result=summary)
        _lock.release()


def run_in_background(**kw) -> bool:
    if state["running"]:
        return False
    threading.Thread(target=run, kwargs=kw, daemon=True).start()
    return True
