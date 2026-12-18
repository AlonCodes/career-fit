"""Decides whether a job is a student role and how well it fits, using the CVs as the profile.

Scoring has two stages:
1. The model lists every hard requirement in the posting (experience, degree completed, schedule,
   field of study, language, location) and whether the candidate meets it, with a quote.
2. The code applies caps: one unmet hard requirement keeps the job out of the "worth a look" range,
   however good the skill overlap is. (Calibrated against a 4-judge review of 30 real jobs, eval/.)
"""
import hashlib
import json
import re
from datetime import date
from typing import Literal

from pydantic import BaseModel, Field

from . import cvs, db, llm, preferences

# Titles that are clearly not student jobs. Skipping them saves LLM calls.
SENIOR = re.compile(r"\b(senior|sr\.?|lead|head|principal|director|manager|vp|architect|staff)\b|בכיר|ראש צוות|מנהל|מנוסה", re.I)
STUDENT = re.compile(r"student|intern|junior|entry[- ]level|סטודנט|מתמח|ג'וניור|ג׳וניור", re.I)
# Part-time scope, Hebrew or English: "part-time", "משרה חלקית", "50%-60%", "משרה 60%", "60% position".
# A bare percentage ("cut costs by 60%") does not count: it needs a range or a job word next to it.
PART_TIME = re.compile(
    r"part[- ]time|משרה חלקית|היקף משרה חלקי"
    r"|\b[1-8]\d\s*%?\s*[-–]\s*[1-9]\d\s*%"
    r"|(?:משרה|היקף|position|scope|FTE)\D{0,12}\b[1-8]\d\s*%"
    r"|\b[1-8]\d\s*%\s*(?:משרה|position|job|FTE|scope)", re.I)

BATCH_SIZE = 8          # jobs per model call: keeps a daily scan inside the free-tier request limit
CAP_ONE_GATE = 30       # one unmet hard requirement
CAP_TWO_GATES = 25      # two or more
CAP_NOT_STUDENT = 35    # not a student role at all


class Breakdown(BaseModel):
    skills: int = Field(ge=0, le=100)
    experience: int = Field(ge=0, le=100)
    degree: int = Field(ge=0, le=100)
    logistics: int = Field(ge=0, le=100)


class Point(BaseModel):
    point: str = Field(description="Short claim, max 10 words")
    detail: str = Field(description="One sentence: evidence from the CV for a fit, or practical advice for a gap")


class Gate(BaseModel):
    kind: Literal["experience_years", "degree_completed", "schedule", "field_of_study", "language", "location", "domain_experience", "other"]
    requirement: str = Field(description="The requirement in English, max 12 words")
    mandatory: bool = Field(description="False if the posting marks it as an advantage (יתרון) or nice-to-have")
    candidate_meets: bool
    quote: str = Field(description="Short quote from the posting, original language")


class JobAnalysis(BaseModel):
    key: str = Field(description="The job key given in the input, e.g. J3")
    gates: list[Gate] = Field(description="Every hard requirement in the posting. Empty list if none.")
    is_student_role: bool = Field(description="True only if a 3rd-year student studying full-time could hold it part-time (roughly 2-3 days or up to ~120 hours a month)")
    student_reason: str
    track: Literal["data", "product", "ai", "ie", "other"]
    score: int = Field(ge=0, le=100, description="Honest overall fit INCLUDING the gates: a job the candidate cannot realistically get or hold scores low (below 20 if clearly irrelevant)")
    breakdown: Breakdown
    cv_version: str = Field(description="The letter of the best base CV, e.g. A")
    cv_reason: str = Field(description="One sentence")
    fits: list[Point] = Field(description="2-4 strongest matches, each backed by the CV")
    gaps: list[Point] = Field(description="0-3 requirements the CV does not show")
    keywords: list[str] = Field(description="Up to 10 key skills/terms from the posting, in English")
    summary: str = Field(description="One-sentence English summary of the role")


class BatchAnalysis(BaseModel):
    jobs: list[JobAnalysis]


SYSTEM = """You screen job postings for one specific candidate, an Israeli university student, the way an experienced recruiter would.
Postings may be in Hebrew or English; always answer in English.

Read the requirements block, not just the title. Titles mislead in both directions: "student" or "junior" in a title can still
require years of experience or a finished degree, and the body text always wins.

Step 1, gates. List every hard requirement and whether the candidate meets it, based ONLY on the CVs:
- experience_years: a required number of years of work experience (students usually have none in the field).
- degree_completed: a finished degree, "graduates", or limits like "no more than one semester left".
- schedule: full-time (משרה מלאה), fixed 5-day or 08:00-16:00 hours, or shifts that clash with full-time studies.
  Fixed hours every weekday (even part-time mornings, e.g. 08:00-14:00 Sunday-Thursday) also clash with a full course load.
- field_of_study: a required major other than the candidate's own (given with the profile) (e.g. electrical, chemistry, civil, geography).
  If a student role is aimed at students of another major ("for geography / architecture students"), that counts too, even if not called mandatory.
  Urban or statutory planning (תכנון עירוני / סטטוטורי) is a different field from operations or production planning.
- language: a required language the CVs do not show (e.g. Arabic).
- location: an on-site workplace far (more than about an hour) from both the candidate's home and campus (given with the profile).
- domain_experience: mandatory experience in a specific industry or tool the CVs do not show (e.g. "ניסיון בשילוח - חובה").
  Words like חובה / must / required make it mandatory even in an otherwise student-friendly posting.
Mark requirements written as an advantage (יתרון) as mandatory=false.

Step 2, score the fit as if you were deciding whether this candidate should apply:
80-100 strong fit and realistic; 60-79 partial, worth a look; 40-59 weak; below 40 not relevant.
Strong positives: explicitly a student position, the candidate's major named as a target major, 2-3 days a week or
flexible hours, no experience required, and work that builds toward data, AI, product, project or operations careers.
Work outside those directions (content writing, website editing, customer service, sales, admin, tutoring, technician work)
scores at most 50, even when every student criterion fits: it is easy to get but does little for the candidate's career.
Never invent experience: base every fit only on facts in the CVs.

Tracks: data = data/BI/analytics; product = product, project, operations coordination; ai = AI solutions, implementation, technical
customer roles; ie = industrial engineering, planning, quality, supply chain; other = anything else.
Pick the CV version whose emphasis best matches the work (the versions are listed with the profile)."""


def _profile_text() -> str:
    versions = cvs.all_versions()
    parts = ["CV versions available: " + ", ".join(f"{k} = {v['name']}" for k, v in versions.items())]
    parts += [f"--- CV version {k} ({v['name']}) ---\n{v['text']}" for k, v in versions.items()]
    with db.connect() as c:
        facts = c.execute("SELECT kind, text, detail FROM profile_facts WHERE status = 'approved'").fetchall()
    if facts:
        parts.append("--- Extra approved profile facts ---\n" + "\n".join(f"- [{f['kind']}] {f['text']} {f['detail'] or ''}" for f in facts))
    return "\n\n".join(parts)


GRADUATION = re.compile(r"expected\s*(?:graduation\s*)?(?:[A-Za-z]+\s+)?(20\d\d)", re.I)


def about_candidate() -> str:
    s = db.get_settings()
    parts = []
    if s.get("field"):
        parts.append(f"The candidate's major is {s['field']}.")
    if s.get("campus"):
        parts.append(f"They study full-time in {s['campus']}.")
    if s.get("home"):
        parts.append(f"They live in {s['home']}.")
    return " ".join(parts) or "The candidate is a full-time university student (major and location: see the CVs)."


def semesters_left(profile: str, today: date | None = None) -> int | None:
    """Semesters still to start before graduation (fall starts in October, spring in March). None if the CV has no date."""
    m = GRADUATION.search(profile)
    if not m:
        return None
    today, grad = today or date.today(), date(int(m.group(1)), 7, 31)
    return sum(1 for y in range(today.year, grad.year + 1) for mo in (3, 10) if today < date(y, mo, 1) < grad)


TIME_LEFT = re.compile(r"יתרת לימודים|left|remaining|נותר", re.I)
REQUIRED_SEMESTERS = [(re.compile(r"שנתיים|\b2\s*(?:years?|שנים)|two years|4 semesters|4 סמסטרים", re.I), 4),
                      (re.compile(r"שנה וחצי|1\.5\s*years?|3 semesters|3 סמסטרים", re.I), 3),
                      (re.compile(r"שנה אחת|\bשנה\b|\b1\s*year|one year|2 semesters|2 סמסטרים", re.I), 2)]


def soften_near_miss(gates: list, left: int | None) -> None:
    """A "N semesters left" requirement the candidate misses by exactly one semester becomes a warning (mandatory=False)
    instead of a dealbreaker. Done in code so it doesn't depend on the model following the prompt."""
    if left is None:
        return
    for g in gates:
        text = f"{g.requirement} {g.quote}"
        if g.kind != "degree_completed" or g.candidate_meets or not TIME_LEFT.search(text):
            continue
        need = next((n for rx, n in REQUIRED_SEMESTERS if rx.search(text)), None)
        if need is not None and need - left == 1:
            g.mandatory = False


def study_time_left(profile: str, today: date | None = None) -> str:
    """Turn the CV's "Expected 2028" into how much of the degree is left, so the model can judge
    requirements like "at least two years of studies left" instead of guessing."""
    m = GRADUATION.search(profile)
    if not m:
        return ""
    today = today or date.today()
    grad = date(int(m.group(1)), 7, 31)           # Israeli academic years end in June-July
    months = (grad.year - today.year) * 12 + grad.month - today.month
    if months <= 0:
        return f"Today is {today.isoformat()}. The CV says the degree should already be finished ({m.group(1)})."
    # Semesters still to start: fall starts in October, spring in March
    starts = [date(y, mo, 1) for y in range(today.year, grad.year + 1) for mo in (3, 10)]
    later = sum(1 for s in starts if today < s < grad)
    years = months / 12

    # Spell out the verdicts: small models get "1.6 >= 2" wrong when left to compare themselves.
    # One semester short is a near miss that employers often accept (all 7 reviewers rated such a job ~80),
    # so it is reported as unmet but not mandatory: a visible warning, not a dealbreaker.
    def at_least(semesters: int) -> str:
        if later >= semesters:
            return "MET"
        if later == semesters - 1:
            return "NOT met, but only one semester short: record it with mandatory=false (a near miss, not a dealbreaker)"
        return "NOT met"

    return (f"Today is {today.isoformat()}. Expected graduation is {m.group(1)} (assume July), so about {years:.1f} years "
            f"of studies are left: the rest of the current semester plus {later} more.\n"
            f"Time-left requirements (יתרת לימודים), as degree_completed gates: "
            f"\"at least 2 years / 4 semesters left\" is {at_least(4)}; "
            f"\"at least 1.5 years / 3 semesters left\" is {at_least(3)}; "
            f"\"at least 1 year / 2 semesters left\" is {at_least(2)}; "
            f"\"graduates or at most one semester left\" is {'MET' if later <= 1 else 'NOT met'}.")


# Places too far for on-site work, from Settings. Checked in code because the model sometimes misses a Hebrew city name.
def far_places() -> re.Pattern | None:
    names = [n.strip() for n in re.split(r"[,\n]", db.get_settings().get("far_places") or "") if n.strip()]
    if not names:
        return None
    # English names as whole words ("acre" not in "acres"); Hebrew without: a city often carries a prefix (בחיפה = in Haifa)
    alts = [rf"\b{re.escape(n)}\b" if n.isascii() else re.escape(n) for n in sorted(names, key=len, reverse=True)]
    return re.compile("|".join(alts), re.I)


REMOTE = re.compile(r"remote|hybrid|work from home|מהבית|היברידי|היברידית|עבודה מרחוק", re.I)


def far_location(job: dict) -> str | None:
    """The far place named in the job's location (or title), unless the posting allows remote or hybrid work."""
    pattern = far_places()
    m = pattern.search(f"{job.get('location') or ''} {job.get('title') or ''}") if pattern else None
    if not m or REMOTE.search(job.get("description") or ""):
        return None
    return m.group(0)


FULL_TIME = re.compile(r"משרה מלאה|full[- ]time", re.I)
EXPERIENCE = re.compile(r"(\d+)\+?\s*(?:years|שנות|שנים)|ניסיון של\s*(\d+)", re.I)


def prefilter(title: str, description: str = "") -> bool | None:
    """False = clearly not a student job, skip the LLM. None = let the model decide."""
    if STUDENT.search(title) or PART_TIME.search(title):
        return None
    if SENIOR.search(title):
        return False
    if STUDENT.search(description or "") or PART_TIME.search(description or ""):
        return None
    if FULL_TIME.search(description or ""):
        return False
    years = [int(a or b) for a, b in EXPERIENCE.findall(description or "")]
    if years and min(years) >= 2:
        return False
    return None


def final_score(a: JobAnalysis) -> int:
    """Apply the hard caps the model's raw score has to respect."""
    unmet = sum(1 for g in a.gates if g.mandatory and not g.candidate_meets)
    score = a.score
    if unmet >= 2:
        score = min(score, CAP_TWO_GATES)
    elif unmet == 1:
        score = min(score, CAP_ONE_GATE)
    if not a.is_student_role:
        score = min(score, CAP_NOT_STUDENT)
    return score


def analyze_batch(jobs: list[dict], profile: str) -> dict[str, JobAnalysis]:
    """Score several jobs in one model call. Returns {key: analysis}; keys are J1..Jn in input order."""
    blocks = []
    for i, job in enumerate(jobs, 1):
        blocks.append(f"""=== JOB J{i} ===
Title: {job['title']}
Company: {job['company'] or '?'}
Location: {job['location'] or '?'}
Text: {(job['description'] or '(only the title is available)')[:3000]}""")
    prompt = f"""CANDIDATE PROFILE
{profile}

{about_candidate()}
{study_time_left(profile)}
{preferences.prompt_note()}

Assess each of the {len(jobs)} jobs below independently. Return one entry per job, using its key (J1..J{len(jobs)}).

{chr(10).join(blocks)}"""
    result = llm.generate(prompt, BatchAnalysis, system=SYSTEM)
    left = semesters_left(profile)
    out = {}
    for a in result.jobs:
        soften_near_miss(a.gates, left)
        key = a.key.strip().upper()
        idx = int(key[1:]) - 1 if key[1:].isdigit() else -1
        place = far_location(jobs[idx]) if 0 <= idx < len(jobs) else None
        if place and not any(g.kind == "location" and g.mandatory and not g.candidate_meets for g in a.gates):
            a.gates.append(Gate(kind="location", requirement=f"On site in {place}, too far from home and campus",
                                mandatory=True, candidate_meets=False, quote=place))
        a.score = final_score(a)
        out[key] = a
    return out


def score_pending(limit: int = 40, on_progress=None) -> dict:
    """Score jobs that haven't been scored yet. Returns counts."""
    with db.connect() as c:
        rows = [dict(r) for r in c.execute(
            "SELECT * FROM jobs WHERE scored_at IS NULL ORDER BY first_seen DESC LIMIT ?", (limit,))]
    profile = _profile_text()
    prefs = preferences.learned()
    done = skipped = failed = 0
    todo = []
    for job in rows:
        if job["source"] != "manual" and prefilter(job["title"], job["description"]) is False:
            with db.connect() as c:
                c.execute("UPDATE jobs SET is_student = 0, scored_at = datetime('now') WHERE id = ?", (job["id"],))
            skipped += 1
        else:
            todo.append(job)
    for start in range(0, len(todo), BATCH_SIZE):
        batch = todo[start:start + BATCH_SIZE]
        if on_progress:
            on_progress(f"Scoring jobs {start + 1}-{start + len(batch)} of {len(todo)}")
        try:
            results = analyze_batch(batch, profile)
        except llm.LLMError as e:
            failed += len(batch)
            if "API key" in str(e) or "RESOURCE_EXHAUSTED" in str(e):
                break
            continue
        for i, job in enumerate(batch, 1):
            a = results.get(f"J{i}")
            if not a:
                failed += 1
                continue
            save(job["id"], a, prefs)
            done += 1
    return {"scored": done, "skipped_prefilter": skipped, "failed": failed}


def save(job_id: int, a: JobAnalysis, prefs: dict) -> None:
    """Store one analysis, with the user's learned penalties and boosts applied on top of the capped score."""
    analysis = a.model_dump(include={"breakdown", "fits", "gaps", "gates", "keywords", "summary", "cv_reason", "student_reason"})
    analysis["base_score"] = a.score     # after the hard caps, before the user's learned penalties and boosts
    have = list(cvs.all_versions())
    if have and a.cv_version not in have:       # someone with fewer than three CV versions
        a.cv_version = have[0]
    score, analysis["adjustments"] = preferences.adjust(a.score, analysis["gates"], a.track, prefs, a.keywords)
    with db.connect() as c:
        c.execute("""UPDATE jobs SET is_student = ?, score = ?, cv_version = ?, track = ?, analysis = ?,
                     scored_at = datetime('now') WHERE id = ?""",
                  (int(a.is_student_role), score, a.cv_version, a.track, json.dumps(analysis, ensure_ascii=False), job_id))


# ---------- Jobs the user pastes in (from LinkedIn, SecretTLV, anywhere the scan can't reach) ----------
class Pasted(BaseModel):
    title: str = Field(description="The job title as written in the posting")
    company: str = Field(description="Company name, or empty if not stated")
    location: str = Field(description="City or 'Remote', or empty if not stated")
    description: str = Field(description="The posting's own text: role, responsibilities, requirements, hours. "
                                         "Copied as written, in its original language. Drop page clutter such as "
                                         "menus, 'Apply' buttons, similar-jobs lists and applicant counts.")


PASTE_SYSTEM = """You receive text a user copied from a job page (LinkedIn, a job board or a company site).
Pull out the posting itself. Never translate, summarize or reword the posting text."""


def add_pasted(text: str, url: str = "") -> int:
    """Store a pasted posting and score it right away. Returns the job id. The pre-filter is skipped:
    the user chose this job, so it always gets a full analysis."""
    text = text.strip()
    digest = hashlib.sha1(re.sub(r"\s+", " ", text).encode()).hexdigest()[:16]
    with db.connect() as c:
        row = c.execute("SELECT id FROM jobs WHERE source = 'manual' AND external_id = ?", (digest,)).fetchone()
    if row:
        return row["id"]
    p = llm.generate(text[:12000], Pasted, system=PASTE_SYSTEM)
    # The model must copy the posting, not rewrite it: if most of its words aren't in the paste, keep the paste
    words = re.findall(r"\w+", p.description.lower())
    source_words = set(re.findall(r"\w+", text.lower()))
    description = p.description if words and sum(w in source_words for w in words) / len(words) > 0.9 else text
    with db.connect() as c:
        job_id = c.execute("""INSERT INTO jobs (source, external_id, title, company, location, url, description, track, status)
                              VALUES ('manual', ?, ?, ?, ?, ?, ?, 'other', 'new')""",
                           (digest, p.title.strip() or text.splitlines()[0][:120], p.company.strip(), p.location.strip(),
                            url.strip(), description)).lastrowid
        job = dict(c.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone())
    a = analyze_batch([job], _profile_text()).get("J1")
    if not a:
        raise llm.LLMError("The model returned no analysis for this job")
    save(job_id, a, preferences.learned())
    return job_id
