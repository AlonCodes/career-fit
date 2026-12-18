"""Score the frozen test set with the app's current algorithm (pre-filter + model + caps).

Usage: .venv/Scripts/python eval/score_app.py <round>
Writes eval/results/round<round>_app.json in the same shape the judges use.
Jobs the pre-filter drops get score None (left out of score metrics) and student_role False.
"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from app import db, llm, scoring  # noqa: E402
from app.config import GEMINI_MODEL  # noqa: E402

EVAL = ROOT / "eval"

if __name__ == "__main__":
    rnd = int(sys.argv[1]) if len(sys.argv) > 1 else 1
    db.init()
    jobs = json.loads((EVAL / "testset.json").read_text(encoding="utf-8"))
    profile = scoring._profile_text()
    out = {}
    todo = []
    for j in jobs:
        if scoring.prefilter(j["title"], j["description"] or "") is False:
            out[j["key"]] = {"key": j["key"], "student_role": False, "score": None, "cv": None, "reason": "dropped by pre-filter"}
        else:
            todo.append(j)
    for s in range(0, len(todo), scoring.BATCH_SIZE):
        batch = todo[s:s + scoring.BATCH_SIZE]
        try:
            res = scoring.analyze_batch(batch, profile)
        except llm.LLMError as e:
            sys.exit(f"Model error: {e}")
        for i, j in enumerate(batch, 1):
            a = res.get(f"J{i}")
            out[j["key"]] = ({"key": j["key"], "student_role": a.is_student_role, "score": a.score, "cv": a.cv_version,
                              "reason": a.student_reason + " " + a.cv_reason,
                              "unmet_gates": [g.requirement for g in a.gates if g.mandatory and not g.candidate_meets]}
                             if a else {"key": j["key"], "student_role": None, "score": None, "cv": None, "reason": "missing from batch"})
        print(f"scored {min(s + len(batch), len(todo))}/{len(todo)}", flush=True)
    (EVAL / "results").mkdir(exist_ok=True)
    (EVAL / "results" / f"round{rnd}_app.json").write_text(
        json.dumps({"judge": "app", "model": GEMINI_MODEL, "jobs": [out[j["key"]] for j in jobs]}, ensure_ascii=False, indent=1),
        encoding="utf-8")
