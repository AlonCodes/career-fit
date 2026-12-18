"""Base CVs: the user's general CV versions, stored in the app as editable blocks.

A base CV is created in the app from the profile, uploaded as a PDF or Word file, or (on first run) imported from
CV_DIR. Scoring recommends one per job, and Tailor adapts a copy of it to a posting; the base itself changes only when
the user saves an update to it.
"""
import json
import re
import unicodedata

from pypdf import PdfReader

from . import db
from .config import CV_DIR

LETTERS = "ABCDE"     # at most five base CVs

# Names for the first-run import, matched on the end of the file name
KNOWN_FILES = {
    "A": ("Operations & Projects", "_CV.pdf"),
    "B": ("Technical AI", "_B_Technical_AI.pdf"),
    "C": ("Data Analyst", "_C_Data_Analyst.pdf"),
}


def norm(text: str) -> str:
    return unicodedata.normalize("NFKC", text or "")


# ---------- Text <-> blocks ----------
MONTH = r"(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\.?"
DATES = re.compile(rf"({MONTH}\s+)?(19|20)\d\d\s*[–-]\s*(({MONTH}\s+)?(19|20)\d\d|Present|Expected\s+(19|20)\d\d)\s*$|\b(19|20)\d\d\s*$", re.I)
HEADING = re.compile(r"^[A-Z][A-Z &/,-]{2,}$")
PARA_SECTIONS = ("SKILLS", "LANGUAGES", "SUMMARY", "PROFILE")


def split_cv(text: str) -> list[dict]:
    """Split CV text (from a PDF) into blocks: name, contact, headings, role lines, bullets, paragraphs.
    Done in code, not by the model, so the wording can never change. Lines wrapped at the page edge are joined:
    a line that starts lowercase (or with a number mid-sentence), or follows one ending in "&", "," or "(", continues it."""
    lines = [l.strip() for l in norm(text).splitlines() if l.strip()]
    joined: list[str] = []
    for line in lines:
        wrapped = (line[0].islower() or joined and joined[-1].endswith(("&", ",", "(", "-", "/"))
                   or (line[0].isdigit() and joined and not joined[-1].endswith((".", ":")) and not DATES.search(joined[-1])))
        if joined and not HEADING.match(line) and wrapped:
            joined[-1] += " " + line
        else:
            joined.append(line)
    blocks, section, prev = [], "", ""
    for i, line in enumerate(joined):
        if i == 0:
            kind = "name"
        elif i == 1 and ("@" in line or "linkedin" in line.lower() or "•" in line):
            kind = "contact"
        elif HEADING.match(line):
            kind, section = "heading", line
        elif DATES.search(line) or (prev == "role" and ("•" in line or " – " in line) and len(line) < 140):
            kind = "role"
        elif not section or any(w in section for w in PARA_SECTIONS) or line.lower().startswith(("relevant coursework", "languages:")):
            kind = "para"
        else:
            kind = "bullet"
        blocks.append({"id": f"b{len(blocks) + 1}", "type": kind, "text": line})
        prev = kind
    return blocks


def to_text(blocks: list[dict]) -> str:
    return "\n".join(b["text"] for b in blocks)


def renumber(blocks: list[dict]) -> list[dict]:
    return [{"id": f"b{i}", "type": b["type"], "text": b["text"].strip()}
            for i, b in enumerate([b for b in blocks if b["text"].strip()], 1)]


# ---------- Storage ----------
def all_versions() -> dict[str, dict]:
    """Every base CV: {letter: {name, focus, text, updated_at}}."""
    with db.connect() as c:
        rows = c.execute("SELECT * FROM base_cvs ORDER BY letter").fetchall()
    return {r["letter"]: {"name": r["name"], "focus": r["focus"] or "", "text": to_text(json.loads(r["blocks"])),
                          "updated_at": r["updated_at"]} for r in rows}


def blocks(letter: str) -> list[dict]:
    with db.connect() as c:
        row = c.execute("SELECT blocks FROM base_cvs WHERE letter = ?", (letter,)).fetchone()
    if not row:
        raise ValueError(f"No base CV {letter}")
    return json.loads(row["blocks"])


def facts_seen(letter: str) -> int:
    with db.connect() as c:
        row = c.execute("SELECT facts_seen FROM base_cvs WHERE letter = ?", (letter,)).fetchone()
    return row["facts_seen"] if row else 0


def max_fact_id() -> int:
    with db.connect() as c:
        return c.execute("SELECT COALESCE(MAX(id), 0) FROM profile_facts WHERE status = 'approved'").fetchone()[0]


def add(name: str, focus: str, new_blocks: list[dict], up_to_date: bool = True) -> str:
    """Store a new base CV under the next free letter. Returns the letter."""
    with db.connect() as c:
        taken = {r[0] for r in c.execute("SELECT letter FROM base_cvs")}
        free = [l for l in LETTERS if l not in taken]
        if not free:
            raise ValueError(f"You already have {len(LETTERS)} base CVs: delete one first")
        c.execute("INSERT INTO base_cvs (letter, name, focus, blocks, facts_seen) VALUES (?, ?, ?, ?, ?)",
                  (free[0], name.strip() or "My CV", focus.strip(), json.dumps(renumber(new_blocks), ensure_ascii=False),
                   max_fact_id() if up_to_date else 0))
    return free[0]


def save(letter: str, new_blocks: list[dict] | None = None, name: str | None = None, focus: str | None = None,
         mark_seen: bool = False) -> None:
    with db.connect() as c:
        if not c.execute("SELECT 1 FROM base_cvs WHERE letter = ?", (letter,)).fetchone():
            raise ValueError(f"No base CV {letter}")
        if new_blocks is not None:
            c.execute("UPDATE base_cvs SET blocks = ?, updated_at = datetime('now') WHERE letter = ?",
                      (json.dumps(renumber(new_blocks), ensure_ascii=False), letter))
        if name is not None:
            c.execute("UPDATE base_cvs SET name = ? WHERE letter = ?", (name.strip() or "My CV", letter))
        if focus is not None:
            c.execute("UPDATE base_cvs SET focus = ? WHERE letter = ?", (focus.strip(), letter))
        if mark_seen:
            c.execute("UPDATE base_cvs SET facts_seen = (SELECT COALESCE(MAX(id), 0) FROM profile_facts "
                      "WHERE status = 'approved') WHERE letter = ?", (letter,))


def delete(letter: str) -> None:
    with db.connect() as c:
        c.execute("DELETE FROM base_cvs WHERE letter = ?", (letter,))


def import_file(name: str, filename: str, data: bytes) -> str:
    """A CV the user already has, as PDF or Word. Its wording is kept exactly; it can be improved later in the app."""
    from .profile import file_text
    text = file_text(filename, data)
    if len(text) < 200:
        raise ValueError("Couldn't read text from that file. Is it a scanned image? Try a PDF exported from Word.")
    # Not "up to date": the profile may already hold facts this CV doesn't show, and those are worth suggesting
    return add(name or re.sub(r"[_-]+", " ", filename.rsplit(".", 1)[0]).strip(), "", split_cv(text), up_to_date=False)


# ---------- First run: carry over CVs from the old PDF folder ----------
def _pdf_text(path) -> str:
    text = "\n".join(page.extract_text() or "" for page in PdfReader(path).pages)
    return re.sub(r"[ \t]+", " ", text).strip()


def migrate() -> list[str]:
    """Fill an empty CV list once: from CV texts stored by older versions of the app, else from the CV_DIR folder."""
    if all_versions():
        return []
    with db.connect() as c:
        old = c.execute("SELECT letter, name, text FROM cv_versions ORDER BY letter").fetchall()
    sources = [(r["name"], r["text"]) for r in old]
    if not sources and CV_DIR and CV_DIR.exists():
        pdfs = sorted(CV_DIR.glob("*.pdf"))
        named = []
        for name, suffix in KNOWN_FILES.values():
            match = next((p for p in pdfs if p.name.endswith(suffix) and p not in [m for _, m in named]), None)
            if match:
                named.append((name, match))
        named += [(re.sub(r"[_-]+", " ", p.stem).strip(), p) for p in pdfs if p not in [m for _, m in named]]
        sources = [(name, _pdf_text(p)) for name, p in named[:len(LETTERS)]]
    return [add(name, "", split_cv(text), up_to_date=False) for name, text in sources if text.strip()]
