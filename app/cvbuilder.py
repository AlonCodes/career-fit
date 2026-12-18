"""Creates base CVs from the profile, and suggests which ones to have.

Same rule as tailoring: nothing is invented. Every line the model writes must quote its evidence from the approved
profile or an existing CV, and lines that fail the check in code are dropped before the user sees them.
"""
import re
from typing import Literal

from pydantic import BaseModel, Field

from . import cvs, db, llm
from .tailor import _known_text, _known_words, backed, claims_new_title


def _facts() -> list[dict]:
    with db.connect() as c:
        return [dict(r) for r in c.execute(
            "SELECT id, kind, text, detail FROM profile_facts WHERE status = 'approved' ORDER BY kind, id")]


def _profile_block(facts: list[dict] | None = None) -> str:
    return "\n".join(f"- [{f['kind']}] {f['text']}" + (f" ({f['detail']})" if f["detail"] else "")
                     for f in (facts if facts is not None else _facts())) or "(empty)"


def _about() -> str:
    s = db.get_settings()
    return "; ".join(f"{k}: {s[k]}" for k in ("field", "campus", "home") if s.get(k)) or "(not set)"


# ---------- Which CVs to have ----------
class CvType(BaseModel):
    name: str = Field(description="Short name, 1-3 words, e.g. 'Data Analyst'")
    focus: str = Field(description="The student / junior roles it targets, e.g. 'student data analyst, BI student, junior analyst'")
    why: str = Field(description="One sentence: which facts in the profile make this direction realistic")
    lead_with: list[str] = Field(description="2-4 profile items this CV should put first")


class CvTypes(BaseModel):
    types: list[CvType]


TYPES_SYSTEM = """You advise a university student on which general CV versions to keep, so that together they cover every
kind of student or junior job they can realistically get. Base it only on the profile. Each version targets a
distinct family of roles (e.g. data analysis; operations & projects; technical AI). Prefer 2-3 versions; 4 only if the
profile clearly supports four different directions. Never suggest a direction with no evidence in the profile.
If the student already has CVs, suggest only directions those don't cover (possibly none). Answer in English."""


def suggest_types() -> list[dict]:
    if len(_facts()) < 3:
        raise ValueError("Your profile is almost empty. Add a few things about yourself in Profile first.")
    have = cvs.all_versions()
    existing = "\n".join(f"- {v['name']}: {v['focus'] or v['text'][:300]}" for v in have.values()) or "(none yet)"
    prompt = f"STUDENT\n{_about()}\n\nPROFILE\n{_profile_block()}\n\nCVS THEY ALREADY HAVE\n{existing}"
    room = len(cvs.LETTERS) - len(have)
    return [t.model_dump() for t in llm.generate(prompt, CvTypes, system=TYPES_SYSTEM).types][:max(room, 0)]


# ---------- Write one CV ----------
class Line(BaseModel):
    type: Literal["role", "bullet", "para"] = Field(description="role = a position / project / degree line with dates; "
                                                                 "bullet = an achievement under it; para = a free line (summary, skills)")
    text: str
    evidence: str = Field(description="An exact quote (5-25 words) from the profile or an existing CV that makes this line "
                                      "true. For a short line, quote the profile item it comes from.")


class Section(BaseModel):
    heading: str = Field(description="ALL CAPS, e.g. EDUCATION, EXPERIENCE, PROJECTS, SKILLS, LANGUAGES")
    lines: list[Line]


class Draft(BaseModel):
    summary: str = Field(description="2-3 sentences aimed at the CV's focus, built only from profile facts")
    summary_evidence: str
    sections: list[Section]


WRITE_SYSTEM = """You write a one-page student CV in English from the candidate's approved profile, aimed at a focus.
Rules:
1. Never invent. Every line must be supported by a profile item or an existing CV line, and quote it as evidence.
   Keep degree, titles, employers and dates exactly as the profile gives them. No numbers the profile doesn't have.
2. Choose and order for the focus: lead with what matters most for it, and leave out what doesn't help.
3. One page: about 5 sections, 2-4 bullets per role or project, concise, past tense for finished work, no buzzwords.
4. Use plain role lines like "Mechanics Department NCO, Israeli Navy · Jan 2021 – Sep 2023"."""


def _header() -> list[dict]:
    s = db.get_settings()
    contact = " • ".join(x for x in (s.get("home"), s.get("email"), s.get("phone"), s.get("linkedin")) if x)
    out = [{"type": "name", "text": s.get("full_name") or "Your Name"}]
    if contact:
        out.append({"type": "contact", "text": contact})
    return out


def create(name: str, focus: str) -> dict:
    """Write a new base CV for a focus. Returns {letter, dropped}."""
    facts = _facts()
    if len(facts) < 3:
        raise ValueError("Your profile is almost empty. Add a few things about yourself in Profile first.")
    others = "\n\n".join(f"--- {v['name']} ---\n{v['text']}" for v in cvs.all_versions().values())
    prompt = (f"FOCUS: {name}: {focus}\nSTUDENT: {_about()}\n\nPROFILE\n{_profile_block(facts)}"
              + (f"\n\nEXISTING CVS (their lines may be reused)\n{others}" if others else ""))
    d = llm.generate(prompt, Draft, system=WRITE_SYSTEM)
    known, known_text = _known_words(), _known_text()
    out, dropped = _header(), 0
    if d.summary.strip() and backed(d.summary_evidence, known) and not claims_new_title(d.summary, "", known_text):
        out += [{"type": "heading", "text": "SUMMARY"}, {"type": "para", "text": d.summary.strip()}]
    for sec in d.sections:
        kept = []
        for line in sec.lines:
            if line.text.strip() and backed(line.evidence, known) and not claims_new_title(line.text, "", known_text):
                kept.append({"type": line.type, "text": line.text.strip()})
            else:
                dropped += 1
        if kept:
            out += [{"type": "heading", "text": re.sub(r"\s+", " ", sec.heading).upper().strip()}] + kept
    if len(out) < 6:
        raise ValueError("I couldn't back enough lines with your profile to make a CV. Add more about yourself first.")
    return {"letter": cvs.add(name, focus, out), "dropped": dropped}


# ---------- Keeping base CVs current ----------
CONTENT = re.compile(r"[a-z0-9+#]{2,}")
FILLER = {"the", "and", "for", "with", "of", "in", "at", "on", "to", "an", "course", "courses", "project", "personal"}


def new_facts(letter: str) -> list[dict]:
    """Approved facts added since this CV was last updated that it doesn't already show."""
    text = cvs.all_versions()[letter]["text"].lower()
    have = set(CONTENT.findall(text))
    out = []
    for f in _facts():
        if f["id"] <= cvs.facts_seen(letter):
            continue
        words = [w for w in CONTENT.findall(f["text"].lower()) if w not in FILLER]
        if words and sum(w in have for w in words) / len(words) >= 0.7:
            continue      # already on this CV, in some wording
        out.append(f)
    return out


def updates() -> list[dict]:
    """Per base CV: how many new profile facts could improve it."""
    return [{"letter": k, "name": v["name"], "facts": [f["text"] for f in new_facts(k)]}
            for k, v in cvs.all_versions().items() if new_facts(k)]


def update_request(letter: str) -> str:
    """The Tailor message that asks for an update of a base CV with its new facts."""
    items = "\n".join(f"- [{f['kind']}] {f['text']}" + (f" ({f['detail']})" if f["detail"] else "") for f in new_facts(letter))
    return ("These are new in my profile since this CV was last updated:\n" + items +
            "\nAdd the ones that matter for this CV's focus, as new lines where they fit or short additions to existing "
            "lines. Skip the ones that don't help it, and say which you skipped. Keep it to one page: suggest what to "
            "shorten if needed.")
