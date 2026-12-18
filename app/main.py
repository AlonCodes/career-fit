"""HTTP API for the Career Fit UI. Run: .venv/Scripts/python -m uvicorn app.main:app --port 8000"""
import json
from contextlib import asynccontextmanager
from typing import Annotated, Literal

from fastapi import FastAPI, HTTPException
from fastapi.responses import PlainTextResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import config, cvbuilder, cvs, db, llm, preferences, profile, scan, scheduler, scoring, tailor
from .config import ROOT


@asynccontextmanager
async def lifespan(app: FastAPI):
    db.init()
    cvs.migrate()          # first run after an update: CVs from the old PDF folder become base CVs in the app
    scheduler.start()
    yield


app = FastAPI(title="Career Fit", lifespan=lifespan)


def _job_out(r) -> dict:
    j = dict(r)
    j["analysis"] = json.loads(j["analysis"]) if j["analysis"] else None
    return j


# ---------- Jobs ----------
@app.get("/api/jobs")
def list_jobs(track: str = "all", sort: Literal["fit", "new"] = "fit", q: str = "", include_hidden: bool = False,
              min_score: int | None = None):
    """min_score defaults to the saved setting; the UI passes 0 and filters live while the slider moves."""
    s = db.get_settings()
    where = ["score IS NOT NULL", "score >= ?"]
    args: list = [s["min_score"] if min_score is None else min_score]
    if s["student_only"]:
        where.append("(is_student = 1 OR source = 'manual')")     # a job you added yourself always shows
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


class PasteIn(BaseModel):
    text: str
    url: str = ""


@app.post("/api/jobs/paste")
def paste_job(body: PasteIn):
    """A posting copied from anywhere (LinkedIn, SecretTLV, a company site): stored, scored and ready to tailor."""
    if len(body.text.strip()) < 80:
        raise HTTPException(422, "Paste the whole posting: title, description and requirements")
    job_id = _llm_call(scoring.add_pasted, body.text, body.url)
    with db.connect() as c:
        return _job_out(c.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone())


class StatusIn(BaseModel):
    status: Literal["new", "seen", "applied", "hidden"]


@app.post("/api/jobs/{job_id}/status")
def set_job_status(job_id: int, body: StatusIn):
    with db.connect() as c:
        row = c.execute("SELECT status FROM jobs WHERE id = ?", (job_id,)).fetchone()
        if not row:
            raise HTTPException(404, "No such job")
        c.execute("UPDATE jobs SET status = ? WHERE id = ?", (body.status, job_id))
    if "applied" in (row["status"], body.status) and row["status"] != body.status:
        preferences.rescore_all()      # applied jobs teach the ranking what you want more of
        return {"ok": True, "rescored": True, "preferences": preferences.learned()}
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
    home: str | None = None
    campus: str | None = None
    field: str | None = None
    far_places: str | None = None
    full_name: str | None = None
    email: str | None = None
    phone: str | None = None
    linkedin: str | None = None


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


def _llm_call(fn, *args, **kw):
    """Run a model call and turn its failures into a readable 503 for the UI."""
    try:
        return fn(*args, **kw)
    except llm.LLMError as e:
        msg = str(e)
        if ("RESOURCE_EXHAUSTED" in msg or "429" in msg) and "per day" in msg.lower():
            msg = "Gemini's free daily limit is used up, for the fallback model too. Try again tomorrow."
        elif "RESOURCE_EXHAUSTED" in msg or "429" in msg:
            msg = "Gemini is rate-limiting requests. Try again in a minute."
        elif any(s in msg for s in ("503", "504", "UNAVAILABLE", "DEADLINE")):
            msg = "Gemini is overloaded right now. Try again in a minute."
        raise HTTPException(503, msg)


@app.post("/api/keywords/suggest")
def suggest_keywords():
    return {"added": _llm_call(profile.suggest_keywords), "keywords": db.get_keywords()}


# ---------- Profile ----------
@app.get("/api/profile")
def get_profile():
    return profile.overview()


class TextIn(BaseModel):
    text: str
    source: str = "your notes"


@app.post("/api/profile/extract")
def extract_text(body: TextIn):
    if len(body.text.strip()) < 15:
        raise HTTPException(422, "Write a sentence or two first")
    return {"added": _llm_call(profile.extract, body.text, body.source), **profile.overview()}


class FileIn(BaseModel):
    name: str
    data: str        # base64; the file itself is never stored


@app.post("/api/profile/files")
def extract_files(files: list[FileIn]):
    added, unreadable = 0, []
    for f in files:
        try:
            text = profile.file_text(f.name, profile.decode_upload(f.data))
        except Exception:
            unreadable.append(f.name)
            continue
        if len(text) < 30:
            unreadable.append(f.name)
            continue
        added += _llm_call(profile.extract, text, f.name)
    return {"added": added, "unreadable": unreadable, **profile.overview()}


@app.post("/api/profile/import-cvs")
def import_cvs():
    return {"added": _llm_call(profile.import_cvs), **profile.overview()}


class ApproveIn(BaseModel):
    text: str | None = None


@app.post("/api/profile/facts/{fact_id}/approve")
def approve_fact(fact_id: int, body: ApproveIn):
    res = profile.approve(fact_id, body.text)
    if not res:
        raise HTTPException(404, "No such finding")
    return {**res, **profile.overview()}


@app.delete("/api/profile/facts/{fact_id}")
def delete_fact(fact_id: int):
    with db.connect() as c:
        row = c.execute("SELECT * FROM profile_facts WHERE id = ?", (fact_id,)).fetchone()
        c.execute("DELETE FROM profile_facts WHERE id = ?", (fact_id,))
    return {"deleted": dict(row) if row else None, **profile.overview()}


class RestoreIn(BaseModel):
    kind: str
    text: str
    detail: str | None = ""
    sources: str
    evidence: str | None = ""
    status: str = "pending"


@app.post("/api/profile/facts/restore")
def restore_fact(body: RestoreIn):
    """Undo for a discard."""
    with db.connect() as c:
        c.execute("INSERT INTO profile_facts (kind, text, detail, sources, evidence, status) VALUES (?, ?, ?, ?, ?, ?)",
                  (body.kind, body.text, body.detail, body.sources, body.evidence, body.status))
    return profile.overview()


@app.get("/api/profile/export", response_class=PlainTextResponse)
def export_profile():
    return profile.export_text()


# ---------- Tailor ----------
CvLetter = Annotated[str, Field(pattern="^[A-E]$")]


class ChatIn(BaseModel):
    job_id: int | None = None          # None: working on the base CV itself
    cv: CvLetter
    blocks: list[dict] | None = None
    history: list[dict] = []
    message: str = ""


@app.post("/api/tailor/chat")
def tailor_chat(body: ChatIn):
    try:
        return _llm_call(tailor.chat, body.job_id, body.cv, body.blocks, body.history, body.message)
    except ValueError as e:
        raise HTTPException(404, str(e))


# ---------- First run ----------
@app.get("/api/setup")
def setup_state():
    with db.connect() as c:
        facts = c.execute("SELECT COUNT(*) FROM profile_facts WHERE status = 'approved'").fetchone()[0]
    s = db.get_settings()
    return {"has_key": bool(config.api_key()), "cvs": len(cvs.all_versions()), "facts": facts,
            "about": bool(s.get("field") and s.get("full_name"))}


class KeyIn(BaseModel):
    key: str


@app.post("/api/setup/key")
def setup_key(body: KeyIn):
    key = body.key.strip().strip('"')
    if len(key) < 20 or " " in key:
        raise HTTPException(422, "That doesn't look like a Gemini key. Copy the whole key from AI Studio.")
    problem = llm.check_key(key)
    if problem:
        raise HTTPException(422, problem)
    config.save_api_key(key)
    return {"ok": True}


# ---------- Base CVs ----------
@app.get("/api/cvs")
def get_cvs():
    out = cvs.all_versions()
    for letter, v in out.items():
        v["new_facts"] = [f["text"] for f in cvbuilder.new_facts(letter)]
    return out


@app.get("/api/cvs/{letter}")
def get_cv(letter: CvLetter):
    try:
        return {**cvs.all_versions()[letter], "blocks": cvs.blocks(letter)}
    except (KeyError, ValueError):
        raise HTTPException(404, "No such CV")


class CvIn(BaseModel):
    blocks: list[dict] | None = None
    name: str | None = None
    focus: str | None = None
    mark_seen: bool = False        # the user went through the new profile facts for this CV


@app.put("/api/cvs/{letter}")
def put_cv(letter: CvLetter, body: CvIn):
    try:
        cvs.save(letter, body.blocks, body.name, body.focus, body.mark_seen)
    except ValueError as e:
        raise HTTPException(404, str(e))
    return get_cvs()


@app.delete("/api/cvs/{letter}")
def delete_cv(letter: CvLetter):
    cvs.delete(letter)
    return get_cvs()


class CvFileIn(BaseModel):
    name: str = ""
    filename: str
    data: str            # base64


@app.post("/api/cvs/import")
def import_cv(body: CvFileIn):
    """A CV the user already has: kept as a base CV, and mined for profile facts."""
    data = profile.decode_upload(body.data)
    try:
        letter = cvs.import_file(body.name, body.filename, data)
    except ValueError as e:
        raise HTTPException(422, str(e))
    added, note = 0, ""
    try:
        added = profile.extract(profile.file_text(body.filename, data), "CV", status="approved")
    except llm.LLMError:
        note = "The CV is in. Reading it into your profile failed (Gemini busy): use Profile > Re-read my CVs later."
    return {"letter": letter, "facts_added": added, "note": note, "cvs": get_cvs()}


@app.post("/api/cvs/suggest")
def suggest_cv_types():
    try:
        return {"types": _llm_call(cvbuilder.suggest_types)}
    except ValueError as e:
        raise HTTPException(422, str(e))


class NewCvIn(BaseModel):
    name: str
    focus: str = ""


@app.post("/api/cvs/create")
def create_cv(body: NewCvIn):
    try:
        out = _llm_call(cvbuilder.create, body.name, body.focus)
    except ValueError as e:
        raise HTTPException(422, str(e))
    return {**out, "cvs": get_cvs()}


@app.get("/api/cvs/{letter}/update-request")
def cv_update_request(letter: CvLetter):
    return {"message": cvbuilder.update_request(letter)}


class DraftIn(BaseModel):
    job_id: int
    cv: CvLetter
    blocks: list[dict]


@app.post("/api/tailor/drafts")
def save_draft(body: DraftIn):
    return {"id": tailor.save_draft(body.job_id, body.cv, body.blocks)}


# The UI. Mounted last so it never shadows an /api route.
app.mount("/", StaticFiles(directory=ROOT / "web", html=True), name="web")
