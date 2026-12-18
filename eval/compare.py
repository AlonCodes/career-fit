"""Compare the app with every judge (council, other AIs) and with your own labels.

Usage: .venv/Scripts/python eval/compare.py <round>
Reads eval/results/round<round>_*.json and eval/my_labels.csv (if filled in).
Judge files from other AIs: save their JSON array as eval/results/round<round>_<name>.json
(either the bare array or {"jobs": [...]}).
"""
import csv
import json
import statistics as st
import sys
from pathlib import Path

EVAL = Path(__file__).resolve().parent
LABEL_SCORE = {"apply": 85, "maybe": 65, "no": 25}


def load(path: Path) -> dict:
    raw = json.loads(path.read_text(encoding="utf-8"))
    jobs = raw["jobs"] if isinstance(raw, dict) else raw
    return {j["key"]: j for j in jobs}


def load_labels() -> dict:
    p = EVAL / "my_labels.csv"
    if not p.exists():
        return {}
    out = {}
    with open(p, encoding="utf-8-sig") as f:
        for row in csv.reader(f):
            if row and row[0].startswith("J") and len(row) > 4 and row[4].strip().lower() in LABEL_SCORE:
                lab = row[4].strip().lower()
                out[row[0]] = {"key": row[0], "score": LABEL_SCORE[lab], "student_role": lab != "no", "label": lab}
    return out


def agreement(app: dict, ref: dict) -> dict:
    keys = [k for k in ref if k in app and app[k].get("score") is not None and ref[k].get("score") is not None]
    if not keys:
        return {}
    diffs = [app[k]["score"] - ref[k]["score"] for k in keys]
    student = [k for k in keys if ref[k].get("student_role") is not None]
    cv = [k for k in keys if ref[k].get("cv") and app[k].get("cv")]
    return {
        "n": len(keys),
        "mean_abs_diff": round(st.mean(abs(d) for d in diffs), 1),
        "within_15": f"{sum(abs(d) <= 15 for d in diffs)}/{len(keys)}",
        "bias": round(st.mean(diffs), 1),          # + = app scores higher than the judge
        "student_agree": f"{sum(bool(app[k]['student_role']) == bool(ref[k]['student_role']) for k in student)}/{len(student)}",
        "cv_agree": f"{sum(app[k]['cv'] == ref[k]['cv'] for k in cv)}/{len(cv)}" if cv else "-",
    }


if __name__ == "__main__":
    rnd = sys.argv[1] if len(sys.argv) > 1 else "1"
    files = sorted((EVAL / "results").glob(f"round{rnd}_*.json"))
    judges = {f.stem.split("_", 1)[1]: load(f) for f in files}
    app = judges.pop("app", None)
    labels = load_labels()
    if labels:
        judges["YOU"] = labels
    if not judges:
        sys.exit("No judge results yet")

    # Council consensus = median of the AI judges
    ai = [j for n, j in judges.items() if n != "YOU"]
    consensus = {}
    for k in set().union(*ai):
        sc = [j[k]["score"] for j in ai if k in j and j[k].get("score") is not None]
        sr = [bool(j[k]["student_role"]) for j in ai if k in j]
        cvs = [j[k]["cv"] for j in ai if k in j and j[k].get("cv")]
        consensus[k] = {"score": st.median(sc) if sc else None, "student_role": sum(sr) > len(sr) / 2,
                        "cv": max(set(cvs), key=cvs.count) if cvs else None,
                        "spread": (max(sc) - min(sc)) if sc else 0}
    if app:
        print(f"Round {rnd}: app vs each judge")
        for name, ref in {**judges, "CONSENSUS": consensus}.items():
            print(f"  {name:<12} {agreement(app, ref)}")
        print("\nBiggest disagreements (app vs consensus):")
        rows = sorted((k for k in consensus if k in app and app[k].get("score") is not None and consensus[k]["score"] is not None),
                      key=lambda k: -abs(app[k]["score"] - consensus[k]["score"]))
        for k in rows[:8]:
            print(f"  {k}: app {app[k]['score']:>3} vs council {consensus[k]['score']:>5}  (judges spread {consensus[k]['spread']})"
                  f"{'  you: ' + labels[k]['label'] if k in labels else ''}")
    print("\nJudges that disagree most with each other:")
    for k in sorted(consensus, key=lambda k: -consensus[k]["spread"])[:5]:
        print(f"  {k}: spread {consensus[k]['spread']}, " + ", ".join(f"{n} {j[k]['score']}" for n, j in judges.items() if k in j))
