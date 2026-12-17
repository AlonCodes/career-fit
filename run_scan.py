"""Run one scan from the command line: .venv/Scripts/python run_scan.py [max jobs to score]"""
import json
import sys

from app import cvs, db, scan

if __name__ == "__main__":
    db.init()
    if not cvs.all_versions():
        print("Loaded CV versions:", cvs.load_from_folder())
    limit = int(sys.argv[1]) if len(sys.argv) > 1 else 40
    print(json.dumps(scan.run(score=True, max_score=limit), indent=2, ensure_ascii=False))
