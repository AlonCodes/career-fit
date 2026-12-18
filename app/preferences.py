"""Learns what this user cares about from what they do with jobs.

Negative signal: why they dismiss jobs ("Not relevant" → a reason).
Positive signal: which jobs they mark as applied (their track and posting keywords).

Dismissals have two effects, both mild and both reversible (they come from the dismissals table and nothing else):
1. A score penalty: when a job has an unmet requirement of a kind the user often rejects (e.g. a far commute),
   its score goes down by up to MAX_PENALTY points. Applied in code, so stored jobs are re-ranked at once.
2. A note in the scoring prompt, so the model flags that kind of requirement more readily in new jobs.

Nothing is learned until MIN_DISMISSALS dismissals exist, and a reason needs MIN_REASON_COUNT uses before it
counts, so a few clicks can't swing the ranking.
"""
import json

from . import db

# key -> (label shown in the UI, gate kinds it maps to, hint added to the prompt)
REASONS: dict[str, tuple[str, list[str], str]] = {
    "distance": ("Too far to commute", ["location"],
                 "be strict about commute: flag an on-site role more than about an hour from both the candidate's home and campus as a location gate"),
    "schedule": ("Hours don't fit my studies", ["schedule"],
                 "be strict about hours: flag fixed daily hours, shifts, or more than 3 days a week as a schedule gate"),
    "experience": ("Needs experience I don't have", ["experience_years", "domain_experience"],
                   "be strict about required experience: flag any required prior experience the CVs do not show"),
    "degree": ("Needs a finished degree or more time left", ["degree_completed"],
               "be strict about degree status: flag graduation or time-left-in-degree requirements the candidate does not meet"),
    "field": ("Not my field of study", ["field_of_study"],
              "be strict about field: flag roles aimed at other majors"),
    "language": ("Needs a language I don't have", ["language"], "flag required languages the CVs do not show"),
    "work": ("Not the kind of work I want", [], ""),
    "other": ("Other", [], ""),
}

MIN_DISMISSALS = 5
MIN_REASON_COUNT = 3
MAX_PENALTY = 15
PRIOR = 5      # shrinks shares toward zero while there are few dismissals: share = count / (total + PRIOR)

# Applied jobs: a mild boost for jobs that look like them. Never lifts a job past a dealbreaker (unmet mandatory requirement).
MIN_APPLIED = 3
MIN_KEYWORD_COUNT = 2     # a keyword must appear in this many applied jobs to count
MAX_TRACK_BOOST = 8
MAX_KEYWORD_BOOST = 6
APPLIED_PRIOR = 3

TRACK_NAMES = {"data": "data", "product": "product & project", "ai": "AI", "ie": "industrial engineering", "other": "other"}


def _counts() -> tuple[int, dict[str, int], dict[str, int]]:
    """Total dismissals, count per reason, and per track for "not the kind of work I want"."""
    with db.connect() as c:
        rows = c.execute("""SELECT d.reason, j.track FROM dismissals d JOIN jobs j ON j.id = d.job_id""").fetchall()
    by_reason: dict[str, int] = {}
    by_track: dict[str, int] = {}
    for r in rows:
        by_reason[r["reason"]] = by_reason.get(r["reason"], 0) + 1
        if r["reason"] == "work" and r["track"]:
            by_track[r["track"]] = by_track.get(r["track"], 0) + 1
    return len(rows), by_reason, by_track


def _applied() -> tuple[int, dict[str, int], dict[str, int]]:
    """Applied jobs: total, count per track, and how many of them mention each posting keyword."""
    with db.connect() as c:
        rows = c.execute("SELECT track, analysis FROM jobs WHERE status = 'applied' AND analysis IS NOT NULL").fetchall()
    by_track: dict[str, int] = {}
    by_kw: dict[str, int] = {}
    for r in rows:
        if r["track"]:
            by_track[r["track"]] = by_track.get(r["track"], 0) + 1
        for k in {k.strip().lower() for k in json.loads(r["analysis"]).get("keywords", []) if k.strip()}:
            by_kw[k] = by_kw.get(k, 0) + 1
    return len(rows), by_track, by_kw


def learned() -> dict:
    """Penalty points per reason and per track, and boosts from applied jobs. Empty until there is enough data."""
    total, by_reason, by_track = _counts()
    out = {"dismissals": total, "counts": by_reason, "penalties": {}, "track_penalties": {}, "active": total >= MIN_DISMISSALS,
           "applied": 0, "track_boosts": {}, "liked_keywords": []}
    applied, applied_tracks, kw = _applied()
    out["applied"] = applied
    if applied >= MIN_APPLIED:
        for track, n in applied_tracks.items():
            out["track_boosts"][track] = round(MAX_TRACK_BOOST * n / (applied + APPLIED_PRIOR))
        out["track_boosts"] = {t: p for t, p in out["track_boosts"].items() if p}
        out["liked_keywords"] = sorted((k for k, n in kw.items() if n >= MIN_KEYWORD_COUNT), key=lambda k: -kw[k])[:15]
    if not out["active"]:
        return out
    for reason, n in by_reason.items():
        if n >= MIN_REASON_COUNT and REASONS.get(reason, ("", [], ""))[1]:
            out["penalties"][reason] = round(MAX_PENALTY * n / (total + PRIOR))
    for track, n in by_track.items():
        if n >= MIN_REASON_COUNT:
            out["track_penalties"][track] = round(MAX_PENALTY * n / (total + PRIOR))
    return out


def adjust(score: int, gates: list[dict], track: str | None, prefs: dict, keywords: list[str] | None = None) -> tuple[int, list[str]]:
    """Apply the learned penalties and boosts to one job. Returns the new score and one line per change, for the UI."""
    notes = []
    dealbreaker = any(g.get("mandatory", True) and not g["candidate_meets"] for g in gates)
    if not dealbreaker:
        points = prefs.get("track_boosts", {}).get(track or "", 0)
        if points:
            score += points
            notes.append(f"+{points}: you often apply to {TRACK_NAMES.get(track, track)} jobs")
        liked = set(prefs.get("liked_keywords", []))
        shared = sorted({k.strip().lower() for k in keywords or []} & liked)
        if shared:
            points = min(MAX_KEYWORD_BOOST, 2 * len(shared))
            score += points
            notes.append(f"+{points}: mentions {', '.join(shared[:3])}, like jobs you applied to")
    unmet_kinds = {g["kind"] for g in gates if not g["candidate_meets"]}
    for reason, points in prefs["penalties"].items():
        if points and unmet_kinds & set(REASONS[reason][1]):
            score -= points
            notes.append(f"-{points}: you often dismiss jobs for \"{REASONS[reason][0].lower()}\"")
    points = prefs["track_penalties"].get(track or "", 0)
    if points:
        score -= points
        notes.append(f"-{points}: you often dismiss {TRACK_NAMES.get(track, track)} jobs as not the work you want")
    return max(0, min(score, 100)), notes


def prompt_note() -> str:
    prefs = learned()
    notes = []
    hints = [REASONS[r][2] for r in prefs["penalties"] if REASONS[r][2]]
    if prefs["active"] and hints:
        top = ", ".join(f"{REASONS[r][0].lower()} ({n})" for r, n in sorted(prefs["counts"].items(), key=lambda x: -x[1]) if r in REASONS)
        notes.append(f"This user has dismissed {prefs['dismissals']} jobs. Their reasons: {top}. So {'; '.join(hints)}.")
    if prefs["track_boosts"] or prefs["liked_keywords"]:
        tracks = ", ".join(TRACK_NAMES.get(t, t) for t in sorted(prefs["track_boosts"], key=lambda t: -prefs["track_boosts"][t]))
        kws = ", ".join(prefs["liked_keywords"][:8])
        notes.append(f"This user has applied to {prefs['applied']} jobs" + (f", mostly {tracks} roles" if tracks else "")
                     + (f", often involving {kws}" if kws else "") + ". Treat similar work as a positive, but never above a dealbreaker.")
    return "\n".join(notes)


def rescore_all() -> int:
    """Re-apply penalties and boosts to every scored job, from the score before them. No model calls."""
    prefs = learned()
    changed = 0
    with db.connect() as c:
        rows = c.execute("SELECT id, score, track, analysis FROM jobs WHERE analysis IS NOT NULL").fetchall()
        for r in rows:
            a = json.loads(r["analysis"])
            base = a.setdefault("base_score", r["score"])     # jobs scored before this feature: score had no penalties
            new, notes = adjust(base, a.get("gates", []), r["track"], prefs, a.get("keywords"))
            a["adjustments"] = notes
            if new != r["score"] or notes:
                changed += 1
            c.execute("UPDATE jobs SET score = ?, analysis = ? WHERE id = ?", (new, json.dumps(a, ensure_ascii=False), r["id"]))
    return changed
