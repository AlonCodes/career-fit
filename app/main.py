"""HTTP API for the Career Fit UI. Run: .venv/Scripts/python -m uvicorn app.main:app --port 8000"""
import json
from contextlib import asynccontextmanager
from typing import Literal

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel

from . import cvs, db, preferences, scan


@asynccontextmanager
async def lifespan(app: FastAPI):
    db.init()
    if not cvs.all_versions():
        cvs.load_from_folder()
    yield


app = FastAPI(title="Career Fit", lifespan=lifespan)


def _job_out(r) -> dict:
    j = dict(r)
    j["analysis"] = json.loads(j["analysis"]) if j["analysis"] else None
    return j


# ---------- Jobs ----------
@app.get("/api/jobs")
def list_jobs(track: str = "all", sort: Literal["fit", "new"] = "fit", q: str = "", include_hidden: bool = False):
    s = db.get_settings()
    where = ["score IS NOT NULL", "score >= ?"]
    args: list = [s["min_score"]]
    if s["student_only"]:
        where.append("is_student = 1")
    if not include_hidden:
        where.append("status != 'hidden'")
    if track != "all":
        where.append("track = ?")
        args.append(track)
    if q:
        where.append("(title LIKE ? OR company LIKE ? OR description LIKE ?)")
        args += [f"%{q}%"] * 3
    order = "score DESC" if sort == "fit" else "COALESCE(posted_at, first_seen) DESC"
    with db.connect() as c:
        rows = c.execute(f"SELECT * FROM jobs WHERE {' AND '.join(where)} ORDER BY {order}", args).fetchall()
        counts = {
            "scanned": c.execute("SELECT COUNT(*) FROM jobs").fetchone()[0],
            "unscored": c.execute("SELECT COUNT(*) FROM jobs WHERE scored_at IS NULL").fetchone()[0],
        }
    return {"jobs": [_job_out(r) for r in rows], "counts": counts}


class StatusIn(BaseModel):
    status: Literal["new", "seen", "applied", "hidden"]


@app.post("/api/jobs/{job_id}/status")
def set_job_status(job_id: int, body: StatusIn):
    with db.connect() as c:
        if not c.execute("UPDATE jobs SET status = ? WHERE id = ?", (body.status, job_id)).rowcount:
            raise HTTPException(404, "No such job")
    return {"ok": True}


class DismissIn(BaseModel):
    reason: str
    note: str | None = None


@app.get("/api/dismiss-reasons")
def dismiss_reasons():
    return [{"key": k, "label": v[0]} for k, v in preferences.REASONS.items()]


@app.post("/api/jobs/{job_id}/dismiss")
def dismiss_job(job_id: int, body: DismissIn):
    """"Not relevant" with a reason: hides the job and teaches the ranking."""
    if body.reason not in preferences.REASONS:
        raise HTTPException(422, f"Unknown reason. Use one of: {', '.join(preferences.REASONS)}")
    with db.connect() as c:
        if not c.execute("UPDATE jobs SET status = 'hidden' WHERE id = ?", (job_id,)).rowcount:
            raise HTTPException(404, "No such job")
        c.execute("DELETE FROM dismissals WHERE job_id = ?", (job_id,))
        c.execute("INSERT INTO dismissals (job_id, reason, note) VALUES (?, ?, ?)", (job_id, body.reason, body.note))
    preferences.rescore_all()
    return {"ok": True, "preferences": preferences.learned()}


@app.delete("/api/jobs/{job_id}/dismiss")
def undo_dismiss(job_id: int):
    with db.connect() as c:
        c.execute("DELETE FROM dismissals WHERE job_id = ?", (job_id,))
        c.execute("UPDATE jobs SET status = 'new' WHERE id = ? AND status = 'hidden'", (job_id,))
    preferences.rescore_all()
    return {"ok": True, "preferences": preferences.learned()}


@app.get("/api/preferences")
def get_preferences():
    return preferences.learned()


@app.post("/api/preferences/reset")
def reset_preferences():
    """Forget the learned weights. Dismissed jobs stay hidden."""
    with db.connect() as c:
        c.execute("DELETE FROM dismissals")
    preferences.rescore_all()
    return preferences.learned()


# ---------- Scanning ----------
@app.post("/api/scan")
def start_scan():
    if not scan.run_in_background():
        raise HTTPException(409, "A scan is already running")
    return {"started": True}


@app.get("/api/scan")
def scan_status():
    with db.connect() as c:
        last = [dict(r) for r in c.execute(
            "SELECT source, finished, found, new, error FROM scan_log WHERE id IN (SELECT MAX(id) FROM scan_log GROUP BY source)")]
    return {**scan.state, "last_by_source": last}


# ---------- Settings & keywords ----------
@app.get("/api/settings")
def get_settings():
    return {"settings": db.get_settings(), "keywords": db.get_keywords()}


class SettingsIn(BaseModel):
    student_only: bool | None = None
    min_score: int | None = None
    scan_time: str | None = None
    scan_enabled: bool | None = None
    sources: dict[str, bool] | None = None


@app.put("/api/settings")
def put_settings(body: SettingsIn):
    for k, v in body.model_dump(exclude_none=True).items():
        db.set_setting(k, v)
    return db.get_settings()


class KeywordIn(BaseModel):
    track: Literal["data", "product", "ai", "ie"]
    word: str


@app.post("/api/keywords")
def add_keyword(body: KeywordIn):
    with db.connect() as c:
        c.execute("INSERT OR IGNORE INTO keywords (track, word, auto) VALUES (?, ?, 0)", (body.track, body.word.strip()))
    return db.get_keywords()


@app.delete("/api/keywords/{kw_id}")
def delete_keyword(kw_id: int):
    with db.connect() as c:
        c.execute("DELETE FROM keywords WHERE id = ?", (kw_id,))
    return db.get_keywords()


# ---------- CVs ----------
@app.get("/api/cvs")
def get_cvs():
    return cvs.all_versions()


@app.post("/api/cvs/reload")
def reload_cvs():
    return {"loaded": cvs.load_from_folder()}
