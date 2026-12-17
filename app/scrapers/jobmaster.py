"""JobMaster search. Cards carry a short description; that's what we score on."""
from selectolax.lexbor import LexborHTMLParser

from .base import Fetcher, RawJob, clean, hebrew_age_to_iso

SEARCH_URL = "https://www.jobmaster.co.il/jobs/"


def search(fetch: Fetcher, keyword: str) -> list[RawJob]:
    html = fetch.get(SEARCH_URL, {"q": keyword})
    jobs = []
    for card in LexborHTMLParser(html).css("article.JobItem"):
        job_id = (card.attributes.get("id") or "").replace("misra", "")
        title = card.css_first("a.CardHeader")
        if not (job_id.isdigit() and title):
            continue
        company = card.css_first(".CompanyNameLink")
        location = card.css_first(".jobLocation")
        job_type = card.css_first(".jobType")
        posted = card.css_first(".paddingTop10px .Gray")
        desc = card.css_first(".jobShortDescription")
        posted_text = clean(posted.text()) if posted else ""
        jobs.append(RawJob(
            source="jobmaster",
            external_id=job_id,
            title=clean(title.text()),
            url=f"https://www.jobmaster.co.il/jobs/checknum.asp?key={job_id}",
            company=clean(company.text()) if company else "",
            location=clean(location.text()) if location else "",
            description=" · ".join(filter(None, [clean(job_type.text()) if job_type else "", clean(desc.text()) if desc else ""])),
            posted_text=posted_text,
            posted_at=hebrew_age_to_iso(posted_text),
        ))
    return jobs
