"""Pick a fixed test set of real jobs and write the review packet (.md) for human and AI judges.

Usage: .venv/Scripts/python eval/build_testset.py [size]
Writes eval/testset.json (frozen once created; delete it to rebuild) and eval/round_<n>.md
"""
import json
import random
import re
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from app import cvs  # noqa: E402
from app.config import DB_PATH  # noqa: E402
from app.scoring import prefilter  # noqa: E402

EVAL = ROOT / "eval"
TESTSET = EVAL / "testset.json"


def anonymize(text: str) -> str:
    lines = text.splitlines()
    # line 1 = name, line 2 = city / email / phone / LinkedIn
    body = "\n".join(lines[2:])
    body = re.sub(r"\S+@\S+|\+?\d[\d\- ]{7,}\d|linkedin\.com/\S+", "[removed]", body)
    return "Candidate (name and contact details removed), lives in Tel Aviv\n" + body


def pick(size: int) -> list[dict]:
    c = sqlite3.connect(DB_PATH)
    c.row_factory = sqlite3.Row
    rows = [dict(r) for r in c.execute("SELECT id, source, title, company, location, description, posted_text, url FROM jobs")]
    rng = random.Random(7)
    passed = [r for r in rows if prefilter(r["title"], r["description"] or "") is not False]
    rejected = [r for r in rows if r not in passed]
    # Mostly jobs that reach the model, plus some the rules drop (to check the rules too)
    n_rej = min(len(rejected), max(3, size // 5))
    chosen = rng.sample(passed, min(len(passed), size - n_rej)) + rng.sample(rejected, n_rej)
    rng.shuffle(chosen)
    for i, j in enumerate(chosen, 1):
        j["key"] = f"J{i:02d}"
    return chosen


def write_md(jobs: list[dict], round_no: int) -> Path:
    profile = "\n\n".join(f"### CV version {k}: {v['name']}\n{anonymize(v['text'])}" for k, v in cvs.all_versions().items())
    out = [f"""# Job-fit review packet (round {round_no})

You are helping calibrate a job-matching tool for one candidate: a 3rd-year Industrial Engineering & Management
student at Ben-Gurion University, looking for a **student position** (part-time, alongside studies) in Israel.
Target areas: data analysis / BI, technical AI roles, product & project / operations, or other roles that fit an
IEM degree. The candidate has three CV versions (A, B, C), shown below.

For **every** job, judge it independently and honestly. Postings may be in Hebrew.

## What to return

Return one JSON array (inside a ```json code block), one object per job, in this exact shape:

```json
[{{"key": "J01", "student_role": true, "score": 72, "cv": "C", "reason": "one or two sentences"}}]
```

- `student_role`: could a 3rd-year student working part-time realistically get and hold this job?
- `score` (0-100): overall fit for THIS candidate. 80+ = strong, should apply. 60-79 = partial, worth a look.
  Below 60 = weak. A job that is not a student role should stay below 50.
- `cv`: which CV version (A, B or C) the candidate should send.
- `reason`: the main reason for your score.

After the JSON, add a short paragraph: what patterns did you notice that a scoring tool should learn?

## Candidate profile

{profile}

## Jobs
"""]
    for j in jobs:
        desc = (j["description"] or "(no description available, title only)").strip()
        out.append(f"### {j['key']}: {j['title']}\n**Company:** {j['company'] or '?'} · **Location:** {j['location'] or '?'} "
                   f"· **Site:** {j['source']}\n\n{desc[:2500]}\n")
    path = EVAL / f"round_{round_no}.md"
    path.write_text("\n".join(out), encoding="utf-8")
    return path


if __name__ == "__main__":
    size = int(sys.argv[1]) if len(sys.argv) > 1 else 30
    if TESTSET.exists():
        jobs = json.loads(TESTSET.read_text(encoding="utf-8"))
    else:
        jobs = pick(size)
        TESTSET.write_text(json.dumps(jobs, ensure_ascii=False, indent=1), encoding="utf-8")
    rounds = sorted(EVAL.glob("round_*.md"))
    print(write_md(jobs, len(rounds) + 1), f"({len(jobs)} jobs)")
