"""Decides whether a job is a student role and how well it fits, using the CVs as the profile."""
import json
import re
from typing import Literal

from pydantic import BaseModel, Field

from . import cvs, db, llm

# Titles that are clearly not student jobs. Skipping them saves LLM calls.
SENIOR = re.compile(r"\b(senior|sr\.?|lead|head|principal|director|manager|vp|architect|staff)\b|בכיר|ראש צוות|מנהל|מנוסה", re.I)
STUDENT = re.compile(r"student|intern|junior|סטודנט|מתמח|ג'וניור|ג׳וניור", re.I)


class Breakdown(BaseModel):
    skills: int = Field(ge=0, le=100)
    experience: int = Field(ge=0, le=100)
    degree: int = Field(ge=0, le=100)
    logistics: int = Field(ge=0, le=100)


class Point(BaseModel):
    point: str = Field(description="Short claim, max 10 words")
    detail: str = Field(description="One sentence: evidence from the CV for a fit, or practical advice for a gap")


class JobAnalysis(BaseModel):
    is_student_role: bool = Field(description="True if a 3rd-year B.Sc. student working part-time could realistically hold this job")
    student_reason: str
    track: Literal["data", "product", "ai", "ie", "other"]
    score: int = Field(ge=0, le=100, description="Overall fit of this candidate for this job")
    breakdown: Breakdown
    cv_version: Literal["A", "B", "C"]
    cv_reason: str = Field(description="One sentence")
    fits: list[Point] = Field(description="2-4 strongest matches, each backed by the CV")
    gaps: list[Point] = Field(description="0-3 requirements the CV does not show")
    keywords: list[str] = Field(description="Up to 10 key skills/terms from the posting, in English")
    summary: str = Field(description="One-sentence English summary of the role")


SYSTEM = """You assess job postings for one specific candidate, an Israeli university student.
Postings may be in Hebrew or English; always answer in English.
Base every fit only on facts in the candidate's CVs. Never invent experience.
Scoring guide: 80-100 strong fit and realistic to get; 60-79 partial fit; below 60 weak.
A role needing 2+ years of experience or a finished degree is not a student role, and its score must stay below 50.
Tracks: data = data/BI/analytics; product = product, project, operations coordination; ai = AI solutions, implementation, technical customer roles; ie = industrial engineering, planning, supply chain; other = anything else.
CV versions: A = operations & projects, B = technical AI, C = data analyst. Pick the one whose emphasis best matches the posting."""


def _profile_text() -> str:
    parts = [f"--- CV version {k} ({v['name']}) ---\n{v['text']}" for k, v in cvs.all_versions().items()]
    with db.connect() as c:
        facts = c.execute("SELECT kind, text, detail FROM profile_facts WHERE status = 'approved'").fetchall()
    if facts:
        parts.append("--- Extra approved profile facts ---\n" + "\n".join(f"- [{f['kind']}] {f['text']} {f['detail'] or ''}" for f in facts))
    return "\n\n".join(parts)


FULL_TIME = re.compile(r"משרה מלאה|full[- ]time", re.I)
EXPERIENCE = re.compile(r"(\d+)\+?\s*(?:years|שנות|שנים)|ניסיון של\s*(\d+)", re.I)


def prefilter(title: str, description: str = "") -> bool | None:
    """False = clearly not a student job, skip the LLM. None = let the model decide."""
    if STUDENT.search(title):
        return None
    if SENIOR.search(title):
        return False
    if STUDENT.search(description or ""):
        return None
    if FULL_TIME.search(description or ""):
        return False
    years = [int(a or b) for a, b in EXPERIENCE.findall(description or "")]
    if years and min(years) >= 2:
        return False
    return None


def analyze(job: dict, profile: str) -> JobAnalysis:
    prompt = f"""CANDIDATE PROFILE
{profile}

JOB POSTING
Title: {job['title']}
Company: {job['company']}
Location: {job['location']}
Source: {job['source']}
Text: {job['description'] or '(only the title is available)'}

The candidate studies at Ben-Gurion University (Be'er Sheva) and lives in Tel Aviv."""
    return llm.generate(prompt, JobAnalysis, system=SYSTEM)


def score_pending(limit: int = 40, on_progress=None) -> dict:
    """Score jobs that haven't been scored yet. Returns counts."""
    with db.connect() as c:
        rows = [dict(r) for r in c.execute(
            "SELECT * FROM jobs WHERE scored_at IS NULL ORDER BY first_seen DESC LIMIT ?", (limit,))]
    profile = _profile_text()
    done = skipped = failed = 0
    for i, job in enumerate(rows):
        if on_progress:
            on_progress(f"Scoring {i + 1} of {len(rows)}: {job['title'][:60]}")
        if prefilter(job["title"], job["description"]) is False:
            with db.connect() as c:
                c.execute("UPDATE jobs SET is_student = 0, scored_at = datetime('now') WHERE id = ?", (job["id"],))
            skipped += 1
            continue
        try:
            a = analyze(job, profile)
        except llm.LLMError as e:
            failed += 1
            if "GEMINI_API_KEY" in str(e):
                break
            continue
        analysis = a.model_dump(include={"breakdown", "fits", "gaps", "keywords", "summary", "cv_reason", "student_reason"})
        with db.connect() as c:
            c.execute("""UPDATE jobs SET is_student = ?, score = ?, cv_version = ?, track = ?, analysis = ?,
                         scored_at = datetime('now') WHERE id = ?""",
                      (int(a.is_student_role), a.score, a.cv_version, a.track, json.dumps(analysis, ensure_ascii=False), job["id"]))
        done += 1
    return {"scored": done, "skipped_senior": skipped, "failed": failed, "remaining": max(0, len(rows) - done - skipped - failed)}
