"""Profile facts: pulled from free text, project files and the CVs by the model, confirmed by the user.

Only approved facts reach scoring and tailoring. Files are read into text, mined, and never stored:
a fact keeps a short evidence quote and the file's name, nothing else.
"""
import base64
import io
import json
import re
import unicodedata
import zipfile
from typing import Literal

from pydantic import BaseModel, Field
from pypdf import PdfReader

from . import cvs, db, llm

KINDS = ("experience", "education", "skill", "language", "strength", "project")
MAX_SOURCE_CHARS = 30_000


class Fact(BaseModel):
    kind: Literal["experience", "education", "skill", "language", "strength", "project"]
    text: str = Field(description="For a skill: its usual name (e.g. 'Power BI'). Otherwise a short claim, max 12 words")
    detail: str = Field(description="Context: where, when, numbers. For a project: what it does, the main tools and methods, "
                                    "and results with numbers, in up to 40 words. Empty string if none")
    evidence: str = Field(description="Exact short quote from the source that proves it, max 25 words")


class Extraction(BaseModel):
    facts: list[Fact]


SYSTEM = """You build a student's career profile from material they give you (notes, project files, a CV).
Extract only what the source actually shows. Never infer a skill from a topic: "a course about databases" is not "SQL"
unless SQL use is described. Every fact needs an exact quote from the source as evidence.
Kinds: experience = a role or position held (military service and volunteering count); education = a degree, school,
expected graduation, GPA, honors or relevant courses (one fact each); project = something built or delivered; skill = a tool,
programming language, or method / practice the candidate applied (e.g. prompt engineering, LLM evaluation, web scraping,
working with AI coding agents), one fact each, named the way a job posting would name it; language = a spoken language and its level; strength = a trait demonstrated
by a concrete example (quote the example).
Skip anything already in the existing profile unless the source adds evidence; then return it with exactly the same text
so it is merged. Answer in English."""

PICKY = ("Prefer few solid facts over many weak ones. But when the source describes the candidate's own work (a project "
         "write-up, notes), return every distinct skill and method it shows hands-on, not only tool names.")
COMPLETE = ("This is the candidate's own CV: be complete. Return every role, degree, course, project, skill, language "
            "and achievement it lists, with dates and numbers in detail. Include items already in the existing profile "
            "too, with exactly the same text, so they are merged rather than duplicated.")


def norm(text: str) -> str:
    return unicodedata.normalize("NFKC", text or "")


def _key(text: str) -> str:
    return re.sub(r"[^\w]+", " ", norm(text).lower()).strip()


def file_text(name: str, data: bytes) -> str:
    """Plain text from an uploaded file. PDF, Word, PowerPoint, or any text file (SQL, Python, CSV, Markdown)."""
    low = name.lower()
    if low.endswith(".pdf"):
        text = "\n".join(p.extract_text() or "" for p in PdfReader(io.BytesIO(data)).pages)
    elif low.endswith((".docx", ".pptx")):
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            parts = [n for n in z.namelist() if re.match(r"word/document\.xml|ppt/slides/slide\d+\.xml", n)]
            parts.sort(key=lambda n: int(re.sub(r"\D", "", n) or 0))
            xml = " ".join(z.read(n).decode("utf-8", "ignore") for n in parts)
        text = re.sub(r"<[^>]+>", " ", re.sub(r"</(w:p|a:p)>", "\n", xml))
    else:
        text = data.decode("utf-8", "ignore")
    return norm(re.sub(r"[ \t]+", " ", text)).strip()[:MAX_SOURCE_CHARS]


def decode_upload(b64: str) -> bytes:
    return base64.b64decode(b64.split(",", 1)[-1])


def _approved() -> list[dict]:
    with db.connect() as c:
        return [dict(r) for r in c.execute("SELECT * FROM profile_facts WHERE status = 'approved' ORDER BY id")]


def extract(text: str, source: str, status: str = "pending") -> int:
    """Mine one source. New facts go to review (or straight in, for the user's own CVs). Returns how many."""
    existing = "\n".join(f"- [{f['kind']}] {f['text']}" for f in _approved()) or "(empty)"
    prompt = f"EXISTING PROFILE\n{existing}\n\nSOURCE: {source}\n{norm(text)[:MAX_SOURCE_CHARS]}"
    facts = llm.generate(prompt, Extraction, system=SYSTEM + "\n" + (COMPLETE if source == "CV" else PICKY)).facts
    added = 0
    with db.connect() as c:
        for f in facts:
            if not f.text.strip():
                continue
            same = c.execute("SELECT id, text, sources FROM profile_facts WHERE kind = ? AND status = ?", (f.kind, status)).fetchall()
            dup = next((r for r in same if _key(r["text"]) == _key(f.text)), None)
            if dup and status == "approved":
                srcs = json.loads(dup["sources"])
                if source not in srcs:
                    c.execute("UPDATE profile_facts SET sources = ? WHERE id = ?", (json.dumps(srcs + [source]), dup["id"]))
                continue
            if dup:      # the same finding is already waiting for review
                continue
            c.execute("INSERT INTO profile_facts (kind, text, detail, sources, evidence, status) VALUES (?, ?, ?, ?, ?, ?)",
                      (f.kind, f.text.strip(), f.detail.strip(), json.dumps([source]), f.evidence.strip(), status))
            added += 1
    return added


def import_cvs() -> int:
    """Seed the profile from the CV versions. They are the user's own words, so the facts skip review."""
    # All versions in one call: fewer requests, and the model sees which lines repeat across versions
    text = "\n\n".join(f"--- CV version {k} ---\n{v['text']}" for k, v in cvs.all_versions().items())
    return extract(text, "CV", status="approved") if text else 0


def overview() -> dict:
    with db.connect() as c:
        rows = [dict(r) for r in c.execute("SELECT * FROM profile_facts ORDER BY id")]
    approved = {k: [] for k in KINDS}
    pending = []
    keys = {(r["kind"], _key(r["text"])): r["id"] for r in rows if r["status"] == "approved"}
    for r in rows:
        r["sources"] = json.loads(r["sources"])
        if r["status"] == "approved":
            approved[r["kind"]].append(r)
        else:
            r["merge"] = (r["kind"], _key(r["text"])) in keys
            pending.append(r)
    return {"facts": approved, "pending": pending}


def approve(fact_id: int, text: str | None = None) -> dict:
    """Approve a finding. If it matches an approved fact, merge it into that one (its source counts as more evidence)."""
    with db.connect() as c:
        f = c.execute("SELECT * FROM profile_facts WHERE id = ? AND status = 'pending'", (fact_id,)).fetchone()
        if not f:
            return {}
        new_text = (text or f["text"]).strip()
        for r in c.execute("SELECT id, text, sources FROM profile_facts WHERE kind = ? AND status = 'approved'", (f["kind"],)):
            if _key(r["text"]) == _key(new_text):
                srcs = json.loads(r["sources"])
                srcs += [s for s in json.loads(f["sources"]) if s not in srcs]
                c.execute("UPDATE profile_facts SET sources = ? WHERE id = ?", (json.dumps(srcs), r["id"]))
                c.execute("DELETE FROM profile_facts WHERE id = ?", (fact_id,))
                return {"merged_into": r["id"], "kind": f["kind"]}
        c.execute("UPDATE profile_facts SET status = 'approved', text = ? WHERE id = ?", (new_text, fact_id))
        return {"id": fact_id, "kind": f["kind"]}


def export_text() -> str:
    data = overview()["facts"]
    out = []
    for kind in KINDS:
        if data[kind]:
            out.append(kind.upper() + ("S" if kind != "experience" else ""))
            out += [f"- {f['text']}" + (f" ({f['detail']})" if f["detail"] else "") for f in data[kind]]
            out.append("")
    return "\n".join(out)


# ---------- Search keywords from the profile ----------
class TrackWords(BaseModel):
    data: list[str]
    ai: list[str]
    product: list[str]
    ie: list[str]


KEYWORD_SYSTEM = """You choose job-board search terms that find STUDENT positions for one candidate, on Israeli job sites
(AllJobs, JobMaster: Hebrew works best, e.g. "סטודנט דאטה") and LinkedIn (English, e.g. "data analyst student").
Give 2-3 new terms per track that match the candidate's real skills. Each term is 1-3 words and must contain a student word
(סטודנט / student / intern / junior). Do not repeat existing terms.
Tracks: data = data/BI/analytics; ai = AI solutions, implementation; product = product, project, operations; ie = industrial engineering, planning, supply chain."""


def suggest_keywords() -> list[dict]:
    existing = db.get_keywords()
    profile = "\n".join(f"- [{f['kind']}] {f['text']}" for f in _approved())
    if not profile:
        profile = "\n\n".join(v["text"][:3000] for v in cvs.all_versions().values())
    have = "; ".join(f"{t}: " + ", ".join(w["word"] for w in ws) for t, ws in existing.items())
    words = llm.generate(f"PROFILE\n{profile}\n\nEXISTING TERMS\n{have}", TrackWords, system=KEYWORD_SYSTEM)
    added = []
    with db.connect() as c:
        for track, terms in words.model_dump().items():
            taken = {w["word"].lower() for w in existing.get(track, [])}
            for t in terms[:3]:
                t = t.strip()
                if t and t.lower() not in taken:
                    c.execute("INSERT OR IGNORE INTO keywords (track, word, auto) VALUES (?, ?, 1)", (track, t))
                    added.append({"track": track, "word": t})
                    taken.add(t.lower())
    return added
