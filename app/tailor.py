"""Tailor a CV version to one job, in a chat. The model proposes edits; the user accepts or rejects each one.

Hard rule: edits only reword or surface facts that the CV or the approved profile already contain. Anything new the
user mentions in the chat goes to Profile review first, never straight onto the CV.
"""
import json
import re
from typing import Literal

from pydantic import BaseModel, Field

from . import cvs, db, llm
from .profile import norm

EDITABLE = {"role", "bullet", "para"}


# ---------- Chat ----------
class Keyword(BaseModel):
    term: str = Field(description="A skill or term from the posting, in English, 1-3 words")
    status: Literal["match", "can", "miss"] = Field(
        description="match = already on this CV; can = not on this CV but the profile or another CV version backs it; miss = no evidence anywhere")
    evidence: str = Field(description="For 'can': the profile fact that backs it. Otherwise empty")


class Edit(BaseModel):
    block_id: str
    action: Literal["replace", "insert_after", "remove"] = Field(
        description="replace = new text for that block; insert_after = a new line right after that block; remove = delete that block")
    line_type: Literal["role", "bullet", "para"] = Field(description="For insert_after: the new line's type. Otherwise the block's own type")
    new_text: str = Field(description="replace: the full new text of the block. insert_after: the new line. remove: empty")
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
   Prefer short additions to an existing line over new lines; when you add a line (insert_after), suggest removing or
   shortening a weaker one. A new project or role is a role line followed by 1-3 bullets: several insert_after edits on
   the same block, listed in reading order. A new line goes after the last line of the section it belongs to.
   Keep the CV's tone: concise, past tense, no buzzwords.
4. Use the posting's exact words for a skill when the evidence supports it (e.g. "stakeholder management").
Answer in English. On the first turn (no user message), list which keywords are covered and propose nothing yet."""

BASE_SYSTEM = SYSTEM.replace("tailor one version of their CV to one job posting", "improve one of their general (base) CVs")\
    .replace("never from the posting. If the posting asks for something with\n   no evidence, say so plainly and suggest nothing.",
             "never from anything else.")\
    + """
There is no job posting here: the CV targets the focus given. Keywords are the 6-10 terms most important for that focus."""


def _context(job: dict | None, letter: str, blocks: list[dict]) -> str:
    with db.connect() as c:
        facts = c.execute("SELECT kind, text, detail FROM profile_facts WHERE status = 'approved'").fetchall()
    others = "\n\n".join(f"--- CV version {k} ---\n{v['text']}" for k, v in cvs.all_versions().items() if k != letter)
    cv = "\n".join(f"[{b['id']}|{b['type']}] {b['text']}" for b in blocks)
    if job:
        analysis = json.loads(job["analysis"]) if job.get("analysis") else {}
        target = f"""JOB: {job['title']} at {job['company'] or '?'}
Key terms found earlier: {', '.join(analysis.get('keywords', []))}
POSTING:
{(job['description'] or '')[:4000]}"""
    else:
        v = cvs.all_versions()[letter]
        target = f"BASE CV \"{v['name']}\". ITS FOCUS: {v['focus'] or v['name']}"
    return f"""{target}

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


def base_first_turn(letter: str, blocks: list[dict]) -> dict:
    """Opening a base CV: say what's new in the profile for it. No model call."""
    from .cvbuilder import new_facts
    fresh = new_facts(letter)
    if fresh:
        names = ", ".join(f["text"] for f in fresh[:6]) + (f" and {len(fresh) - 6} more" if len(fresh) > 6 else "")
        reply = (f"Your profile has {len(fresh)} item{'s' if len(fresh) > 1 else ''} this CV doesn't show yet: {names}. "
                 "Click \"Update with new facts\" and I'll suggest where they fit, or tell me what to change.")
    else:
        reply = "This CV is up to date with your profile. Tell me what to change: for example, sharpen the summary for its focus."
    return {"reply": reply, "keywords": [], "edits": [], "facts_sent": 0, "blocks": blocks, "new_facts": len(fresh)}


def _already_known(text: str, known_text: str) -> bool:
    words = [w for w in WORD.findall(norm(text).lower()) if len(w) > 2]
    return bool(words) and sum(w in known_text for w in words) / len(words) >= 0.8


def check_edits(raw: list, blocks: list[dict]) -> tuple[list[dict], int]:
    """Keep the edits that are well formed and backed. Returns (edits, how many were dropped as unbacked)."""
    by_id = {b["id"]: b for b in blocks}
    known, known_text = _known_words(), _known_text()
    edits, dropped = [], 0
    for e in raw:
        b = by_id.get(e.block_id)
        if not b:
            continue
        if e.action == "remove":
            if b["type"] in EDITABLE:
                edits.append(e.model_dump())
            continue
        if not e.new_text.strip() or (e.action == "replace" and (b["type"] not in EDITABLE or e.new_text == b["text"])):
            continue
        # Never shown: "evidence" that isn't in the CVs or profile (often a quote from the posting),
        # or a title / degree the candidate doesn't have
        old = b["text"] if e.action == "replace" else ""
        if not backed(e.evidence, known) or claims_new_title(e.new_text, old, known_text):
            dropped += 1
            continue
        edits.append(e.model_dump())
    return edits, dropped


def chat(job_id: int | None, letter: str, blocks: list[dict] | None, history: list[dict], message: str) -> dict:
    """One chat turn. With a job: tailoring for it. Without (job_id None): improving the base CV itself."""
    job = None
    if job_id is not None:
        with db.connect() as c:
            job = c.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
        if not job:
            raise ValueError("No such job")
        job = dict(job)
    blocks = blocks or cvs.blocks(letter)
    if not message.strip() and not history:
        return first_turn(job, letter, blocks) if job else base_first_turn(letter, blocks)
    talk = "\n".join(f"{m['who'].upper()}: {m['text']}" for m in history[-12:])
    prompt = _context(job, letter, blocks) + f"\n\nCHAT SO FAR:\n{talk or '(none)'}\n\nUSER: {message or '(first turn: no message)'}"
    r = llm.generate(prompt, Reply, system=SYSTEM if job else BASE_SYSTEM)
    edits, dropped = check_edits(r.edits, blocks)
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
    # Only what the user actually told us that the profile doesn't have yet: the model sometimes lists items it already
    # knows (e.g. the ones it chose to skip), and those would only clutter the review list
    known_text = _known_text()
    fresh = [f for f in r.new_facts if not _already_known(f.text, known_text)]
    if fresh:
        with db.connect() as c:
            for f in fresh:
                c.execute("INSERT INTO profile_facts (kind, text, detail, sources, evidence, status) VALUES (?, ?, '', ?, ?, 'pending')",
                          (f.kind, f.text, json.dumps(["Tailor chat"]), f.evidence))
                sent += 1
    return {"reply": reply, "keywords": [k.model_dump() for k in r.keywords], "edits": edits, "facts_sent": sent, "blocks": blocks}


def save_draft(job_id: int, letter: str, blocks: list[dict]) -> int:
    with db.connect() as c:
        return c.execute("INSERT INTO cv_drafts (job_id, letter, blocks) VALUES (?, ?, ?)",
                         (job_id, letter, json.dumps(blocks, ensure_ascii=False))).lastrowid
