# Career Fit

A personal job-matching agent. Every day it searches Israeli job boards for student roles, reads each posting with an LLM, scores how well it fits my profile, and recommends which of my three CV versions to send, with the reasons and the gaps.

It doesn't apply to anything. The point is to find the few roles that actually fit.

## How it works

```
LinkedIn ─┐                       ┌─ is it really a student role?
AllJobs  ─┼─▶ scrapers ─▶ SQLite ─▶ Gemini ─┼─ fit score 0–100 + breakdown
JobMaster ┘   (polite, deduped)          ├─ which CV version (A / B / C) and why
                                         └─ fits (backed by the CV) and gaps
```

- **Scrapers** (`app/scrapers/`) read public search pages with a fixed delay between requests. If a site refuses (403/429 or a bot check), the scan stops for that site instead of working around it.
- **Deduplication:** the same job posted on two sites is stored once.
- **Pre-filter:** obviously senior titles are dropped before any LLM call.
- **Scoring** (`app/scoring.py`) sends the CV texts and the posting to the model and gets back strict JSON (Pydantic schema): student check, score, breakdown, CV choice, fits, gaps and posting keywords. Every fit has to be supported by the CV.
- **API** (`app/main.py`, FastAPI) serves the jobs, settings, keywords and scan control to the UI.

## Run it

```powershell
python -m venv .venv
.venv\Scripts\pip install -r requirements.txt
copy .env.example .env     # then add your GEMINI_API_KEY and CV_DIR
.venv\Scripts\python run_scan.py 10                       # scan + score up to 10 jobs
.venv\Scripts\python -m uvicorn app.main:app --port 8000  # API at http://localhost:8000/docs
```

## Status

- [x] Scrapers: LinkedIn, AllJobs, JobMaster
- [x] Storage, dedupe, scan log
- [x] LLM scoring with structured output
- [x] REST API
- [ ] Connect the UI (design in `mockups/`)
- [ ] Profile: extract facts from free text and project files, with review
- [ ] Tailor CV chat
- [ ] Daily schedule
- [ ] Evaluation against hand-labeled jobs
