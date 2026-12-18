"""Tailor a CV version to one job, in a chat. The model proposes edits; the user accepts or rejects each one.

Hard rule: edits only reword or surface facts that the CV or the approved profile already contain. Anything new the
user mentions in the chat goes to Profile review first, never straight onto the CV.
"""
import hashlib
import json
import re
from typing import Literal

from pydantic import BaseModel, Field

from . import cvs, db, llm
from .profile import norm

EDITABLE = {"role", "bullet", "para"}


# ---------- CV layout: the PDF text split into blocks the UI can show and edit ----------
MONTH = r"(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\.?"
DATES = re.compile(rf"({MONTH}\s+)?(19|20)\d\d\s*[–-]\s*(({MONTH}\s+)?(19|20)\d\d|Present|Expected\s+(19|20)\d\d)\s*$|\b(19|20)\d\d\s*$", re.I)
HEADING = re.compile(r"^[A-Z][A-Z &/,-]{2,}$")
PARA_SECTIONS = ("SKILLS", "LANGUAGES", "SUMMARY", "PROFILE")


def split_cv(text: str) -> list[dict]:
    """Split PDF text into blocks: name, contact, headings, role lines, bullets, paragraphs.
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


def layout(letter: str) -> list[dict]:
    """Blocks for one CV version, cached until the CV text changes."""
    text = norm(cvs.all_versions()[letter]["text"])
    digest = hashlib.sha1(text.encode()).hexdigest()
    with db.connect() as c:
        row = c.execute("SELECT blocks, digest FROM cv_layouts WHERE letter = ?", (letter,)).fetchone()
    if row and row["digest"] == digest:
        return json.loads(row["blocks"])
    blocks = split_cv(text)
    with db.connect() as c:
        c.execute("INSERT INTO cv_layouts (letter, blocks, digest) VALUES (?, ?, ?) ON CONFLICT(letter) DO UPDATE "
                  "SET blocks = excluded.blocks, digest = excluded.digest", (letter, json.dumps(blocks, ensure_ascii=False), digest))
    return blocks


# ---------- Chat ----------
class Keyword(BaseModel):
    term: str = Field(description="A skill or term from the posting, in English, 1-3 words")
    status: Literal["match", "can", "miss"] = Field(
        description="match = already on this CV; can = not on this CV but the profile or another CV version backs it; miss = no evidence anywhere")
    evidence: str = Field(description="For 'can': the profile fact that backs it. Otherwise empty")


class Edit(BaseModel):
    block_id: str
    new_text: str = Field(description="The full new text of that block")
    keywords: list[str] = Field(description="Posting keywords this edit adds")
    evidence: str = Field(description="An exact quote (5-25 words) copied from a CV version or an approved profile fact that makes "
                                      "the new text true. Never from the posting.")


class NewFact(BaseModel):
    kind: Literal["experience", "education", "skill", "language", "strength", "project"]
    text: str
    evidence: str = Field(description="The user's own words from this chat")


class Reply(BaseModel):
    reply: str = Field(description="Your chat answer, plain text, 1-4 short sentences")
    keywords: list[Keyword] = Field(description="The 6-10 most important posting keywords, re-checked against the CV as it is now (with the edits you propose applied)")
    edits: list[Edit] = Field(description="Proposed edits. Empty if the user only asked a question")
    new_facts: list[NewFact] = Field(description="Experience or skills the user just told you about that are not in the profile. They go to review, never onto the CV directly")


SYSTEM = """You help a student tailor one version of their CV to one job posting, in a chat.
Rules, in order of importance:
1. Never invent. An edit may only reword a CV line or bring in a fact from the approved profile or another CV version.
   Every edit quotes its evidence from the CV or profile, never from the posting. If the posting asks for something with
   no evidence, say so plainly and suggest nothing. Never change the candidate's degree, major, titles, employers or dates.
   "Match the job title" means stating the role they are looking for (e.g. "...student seeking a production engineering
   student role"), never claiming they already study or do that.
2. If the user tells you about experience that is not in the profile, put it in new_facts (it goes to their review)
   and do NOT add it to the CV in this reply.
3. Edit only blocks of type role, bullet or para, and keep the CV about the same length: it must stay one page.
   Prefer short additions to an existing line over new lines. Keep the CV's tone: concise, past tense, no buzzwords.
4. Use the posting's exact words for a skill when the evidence supports it (e.g. "stakeholder management").
Answer in English. On the first turn (no user message), list which keywords are covered and propose nothing yet."""


def _context(job: dict, letter: str, blocks: list[dict]) -> str:
    with db.connect() as c:
        facts = c.execute("SELECT kind, text, detail FROM profile_facts WHERE status = 'approved'").fetchall()
    others = "\n\n".join(f"--- CV version {k} ---\n{v['text']}" for k, v in cvs.all_versions().items() if k != letter)
    cv = "\n".join(f"[{b['id']}|{b['type']}] {b['text']}" for b in blocks)
    analysis = json.loads(job["analysis"]) if job.get("analysis") else {}
    return f"""JOB: {job['title']} at {job['company'] or '?'}
Key terms found earlier: {', '.join(analysis.get('keywords', []))}
POSTING:
{(job['description'] or '')[:4000]}

CV VERSION {letter}, AS IT IS NOW (block id | type):
{cv}

APPROVED PROFILE FACTS:
{chr(10).join(f"- [{f['kind']}] {f['text']} {f['detail'] or ''}" for f in facts) or '(none yet)'}

OTHER CV VERSIONS (facts there may be used too):
{others}"""


WORD = re.compile(r"[a-z0-9]+(?:[-'][a-z0-9]+)*")


def _known_words() -> set[str]:
    """Every word in the CV versions and approved profile facts: the only allowed source of evidence."""
    with db.connect() as c:
        facts = " ".join(f"{r['text']} {r['detail'] or ''} {r['evidence'] or ''}"
                         for r in c.execute("SELECT text, detail, evidence FROM profile_facts WHERE status = 'approved'"))
    text = " ".join(v["text"] for v in cvs.all_versions().values()) + " " + facts
    return set(WORD.findall(norm(text).lower()))


def backed(evidence: str, known: set[str]) -> bool:
    """True if the evidence reads as a quote from the CVs or profile: at least 4 content words, 85% of them found there.
    Word-level rather than exact, because the model often quotes with small changes."""
    words = [w for w in WORD.findall(norm(evidence).lower()) if len(w) > 3]
    return len(words) >= 4 and sum(w in known for w in words) / len(words) >= 0.85


TITLE = re.compile(r"\b(?:[a-z&/-]+\s+){1,2}(?:student|engineer|analyst|manager|developer|intern|specialist|coordinator|"
                   r"scientist|graduate|major|degree|officer|lead|consultant)s?\b")
INTEREST = re.compile(r"(seeking|looking for|interested in|aiming for|applying for|toward|towards|pursuing)\b[^.]{0,30}$")


def claims_new_title(new_text: str, old_text: str, known_text: str) -> str | None:
    """A title or degree phrase the CV doesn't have ("production engineering student"), unless it is framed as the role
    the candidate is looking for ("seeking a production engineering student role"). Returns the phrase, or None."""
    new, old = norm(new_text).lower(), norm(old_text).lower()
    for m in TITLE.finditer(new):
        phrase = m.group(0)
        if phrase in old or phrase in known_text or INTEREST.search(new[:m.start()]):
            continue
        return phrase
    return None


def _known_text() -> str:
    with db.connect() as c:
        facts = " ".join(f"{r['text']} {r['detail'] or ''}" for r in c.execute("SELECT text, detail FROM profile_facts WHERE status = 'approved'"))
    return re.sub(r"\s+", " ", norm(" ".join(v["text"] for v in cvs.all_versions().values()) + " " + facts).lower())


def _source_line(term: str) -> str:
    """The profile fact or line of another CV that mentions a term, as evidence for a 'can' keyword."""
    t = term.lower()
    with db.connect() as c:
        for r in c.execute("SELECT text, detail FROM profile_facts WHERE status = 'approved'"):
            line = f"{r['text']} {r['detail'] or ''}".strip()
            if t in line.lower():
                return line
    for v in cvs.all_versions().values():
        for line in norm(v["text"]).splitlines():
            if t in line.lower():
                return line.strip()[:160]
    return ""


def first_turn(job: dict, letter: str, blocks: list[dict]) -> dict:
    """The opening message, worked out in code from the keywords found at scoring time: instant and no model call."""
    terms = (json.loads(job["analysis"]).get("keywords", []) if job.get("analysis") else [])[:10]
    on_cv = re.sub(r"\s+", " ", " ".join(b["text"] for b in blocks)).lower()
    known = _known_text()
    keywords = []
    for t in terms:
        low = t.lower()
        if low in on_cv:
            keywords.append({"term": t, "status": "match", "evidence": ""})
        elif low in known:
            keywords.append({"term": t, "status": "can", "evidence": _source_line(t)})
        else:
            keywords.append({"term": t, "status": "miss", "evidence": ""})
    match = [k["term"] for k in keywords if k["status"] == "match"]
    can = [k["term"] for k in keywords if k["status"] == "can"]
    miss = [k["term"] for k in keywords if k["status"] == "miss"]
    if not keywords:
        reply = "Tell me what to change: for example, which skill from the posting to bring forward."
    else:
        parts = [f"This CV already shows {len(match)} of the posting's {len(keywords)} key terms."]
        if can:
            parts.append(f"Your profile or another CV version backs {', '.join(can)}: click one to add it.")
        if miss:
            parts.append(f"I found no evidence for {', '.join(miss)}. If you have it, tell me and I'll send it to your Profile review.")
        reply = " ".join(parts)
    return {"reply": reply, "keywords": keywords, "edits": [], "facts_sent": 0, "blocks": blocks}


def chat(job_id: int, letter: str, blocks: list[dict] | None, history: list[dict], message: str) -> dict:
    with db.connect() as c:
        job = c.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
    if not job:
        raise ValueError("No such job")
    blocks = blocks or layout(letter)
    if not message.strip() and not history:
        return first_turn(dict(job), letter, blocks)
    talk = "\n".join(f"{m['who'].upper()}: {m['text']}" for m in history[-12:])
    prompt = _context(dict(job), letter, blocks) + f"\n\nCHAT SO FAR:\n{talk or '(none)'}\n\nUSER: {message or '(first turn: no message)'}"
    r = llm.generate(prompt, Reply, system=SYSTEM)

    by_id = {b["id"]: b for b in blocks}
    known, known_text = _known_words(), _known_text()
    edits, dropped = [], 0
    for e in r.edits:
        if not (e.block_id in by_id and by_id[e.block_id]["type"] in EDITABLE and e.new_text.strip() and e.new_text != by_id[e.block_id]["text"]):
            continue
        # Never shown: "evidence" that isn't in the CVs or profile (often a quote from the posting),
        # or a title / degree the candidate doesn't have
        if not backed(e.evidence, known) or claims_new_title(e.new_text, by_id[e.block_id]["text"], known_text):
            dropped += 1
            continue
        edits.append(e.model_dump())
    reply = r.reply
    if dropped and not edits and r.edits:
        # The model's reply describes edits the user will never see: replace it rather than contradict it
        reply = ("I couldn't find a change I can back up. What I drafted claimed a title, degree or skill that isn't in "
                 "your CVs or profile, so I held it back. You can ask me to say which role you're seeking instead "
                 "(e.g. \"say in my summary that I'm looking for this role\").")
    elif dropped:
        reply += (f"\n\n(I held back {dropped} suggestion{'s' if dropped > 1 else ''} because I couldn't back "
                  f"{'them' if dropped > 1 else 'it'} with a quote from your CVs or profile.)")
    sent = 0
    if r.new_facts:
        with db.connect() as c:
            for f in r.new_facts:
                c.execute("INSERT INTO profile_facts (kind, text, detail, sources, evidence, status) VALUES (?, ?, '', ?, ?, 'pending')",
                          (f.kind, f.text, json.dumps(["Tailor chat"]), f.evidence))
                sent += 1
    return {"reply": reply, "keywords": [k.model_dump() for k in r.keywords], "edits": edits, "facts_sent": sent, "blocks": blocks}


def save_draft(job_id: int, letter: str, blocks: list[dict]) -> int:
    with db.connect() as c:
        return c.execute("INSERT INTO cv_drafts (job_id, letter, blocks) VALUES (?, ?, ?)",
                         (job_id, letter, json.dumps(blocks, ensure_ascii=False))).lastrowid
