# Career Fit

A personal job-matching agent. Every day it searches Israeli job boards for student roles, reads each posting with an LLM, scores how well it fits my profile, and recommends which of my three CV versions to send, with the reasons and the gaps. It also tailors a CV to a chosen job in a chat, using only facts I have confirmed.

It never applies to anything. The point is to find the few roles that actually fit.

## Screenshots

*Shown with placeholder contact details.*

**Ranked job list:** every scanned job scored and grouped into strong, partial and weak fit, with the selected job beside it.

![Ranked job list](docs/screenshots/jobs.png)

<table><tr>
<td width="38%" valign="top"><b>Job detail:</b> the fit score, the recommended CV version, a breakdown by skills, experience, degree and logistics, and why it fits plus the gaps to address.<br><br><img src="docs/screenshots/job-detail.png" alt="Job detail with fit score, fits and gaps"></td>
<td width="62%" valign="top"><b>CV tailor chat:</b> keyword coverage for the chosen posting, a live preview of the CV, and an assistant that only uses facts from the profile.<br><br><img src="docs/screenshots/tailor.png" alt="CV tailor chat"></td>
</tr></table>

## How it works

```
LinkedIn ─┐                         ┌─ hard requirements (gates): experience, degree status, hours, field, language, location
AllJobs  ─┼─▶ scrapers ─▶ SQLite ─▶ pre-filter ─▶ Gemini, 8 jobs per call ─┤
JobMaster ┘   (polite, deduped)                                    └─ fit score, CV version (A / B / C), fits and gaps
                                         ▼
                              caps in code ─▶ learned penalties ─▶ ranked list in the UI
```

- **Scrapers** (`app/scrapers/`) read public search pages with a fixed delay between requests. If a site refuses (403/429 or a bot check), the scan stops for that site instead of working around it.
- **Pre-filter** (`app/scoring.py`): senior titles, full-time roles and 2+ years of required experience are dropped before any model call. Student signals in Hebrew or English ("סטודנט", "student", "intern", "junior", "part-time", "משרה 60%") always reach the model.
- **Two-stage scoring:** the model lists every hard requirement in the posting with a quote and whether I meet it. The code then caps the score: one unmet requirement keeps a job out of the "worth a look" range, however good the skill overlap. Facts the model gets wrong are computed in code instead: how much of my degree is left (from "Expected 2028" on the CV and today's date) and whether the workplace is too far to commute.
- **Learning from "Not relevant"** (`app/preferences.py`): dismissing a job asks why (too far, hours, experience, field…). After enough dismissals, a reason I keep choosing becomes a small score penalty on jobs with that problem, and a hint in the scoring prompt.
- **Profile** (`app/profile.py`): free text and project files (PDF, Word, PowerPoint, code) are mined for experience, skills, strengths and projects. Each finding comes with a quote and waits for my approval. Files are never stored.
- **Tailor** (`app/tailor.py`): a chat that proposes edits line by line, each with the fact that backs it. Anything new I mention goes to Profile review first, never straight onto the CV. Export is through the browser's print-to-PDF.
- **Daily scan** (`app/scheduler.py`) at the time set in Settings, or as soon as the app starts if that time has passed.

## Evaluation

The scoring was tuned against a frozen set of 30 real postings (`eval/`), each rated independently by four LLM judges with different viewpoints (recruiter, data lead, operations manager, career advisor). The app's score is compared with the judges' median.

| Round | Change | Avg. gap | Within 15 pts | Bias |
|---|---|---|---|---|
| 1 | One job per call, free-form score | 22.9 | 10/24 | +22.0 |
| 2 | Gates and caps, 8 jobs per call | 13.0 | 18/24 | +7.3 |
| 4 | Score must include the gates | 14.2 | 17/24 | +4.9 |
| 5 | Degree time computed in code, English student signals | 12.0 | 21/25 | +1.5 |

To check the app wasn't just tuned to agree with one model family, the same anonymized packet went to ChatGPT, Grok and Le Chat. They ranked the jobs much like the Claude panel and agreed on the CV version in 24 of 25 jobs, but scored about 12 points higher overall: they are more lenient than the app on jobs with exactly one unmet requirement (a missing language, another major, required experience). Their one shared objection was a strong job the candidate misses by a single semester of "time left in the degree", so near misses like that are now a warning instead of a dealbreaker.

Hand labels were dropped in favour of learning from real use: every "Not relevant" click carries a reason that becomes a small penalty, and every "Mark as applied" teaches it which kinds of work and skills to rank a little higher (never past a dealbreaker).

```powershell
.venv\Scripts\python eval\build_testset.py 30   # freeze a test set and write the packet for outside reviewers
.venv\Scripts\python eval\score_app.py 6        # score it with the current algorithm
.venv\Scripts\python eval\compare.py 6          # compare with every judge in eval\results\round6_*.json
```

## Run it

First time? [BEFORE_YOU_START.md](BEFORE_YOU_START.md) lists what to prepare: mainly a free Gemini key (Python installs itself).
Prefer a guide? Give [SETUP_WITH_CLAUDE.md](SETUP_WITH_CLAUDE.md) to Claude and it walks you through the launch.

On Windows, double-click `start.bat`. The first time, it installs the packages (asks nothing) and opens the app,
which asks for a free Gemini key and walks through the rest: About you, Profile, CVs, first scan.
`HOW_TO_START.txt` has the same steps in plain words.

Nothing personal is built in. CVs live in the app as editable blocks: it suggests which CV directions fit the
profile, writes each one only from approved profile facts (every line must quote its evidence), and when the profile
gains something new, offers to add it to the base CVs once. Existing CVs can be uploaded as PDF or Word instead.

## Status

- [x] Scrapers: AllJobs, JobMaster; LinkedIn when it doesn't rate-limit
- [x] LLM scoring with gates, caps and learned preferences
- [x] UI connected to the API: jobs, profile, tailor, settings
- [x] Daily scan
- [x] Evaluation against an LLM judge panel
- [x] Evaluation against outside models (ChatGPT, Grok, Le Chat)
- [ ] Mobile layout
