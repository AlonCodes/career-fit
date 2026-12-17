"""LinkedIn public (logged-out) job search. Personal use, one small search per keyword."""
from selectolax.lexbor import LexborHTMLParser

from .base import Fetcher, RawJob, clean

# LinkedIn rate-limits quickly: wait longer between its requests
DELAY = 8.0
SEARCH_URL = "https://www.linkedin.com/jobs-guest/jobs/api/seeMoreJobPostings/search"
DETAIL_URL = "https://www.linkedin.com/jobs-guest/jobs/api/jobPosting/{id}"


def search(fetch: Fetcher, keyword: str) -> list[RawJob]:
    html = fetch.get(SEARCH_URL, {
        "keywords": keyword,
        "location": "Israel",
        "f_E": "1,2",            # experience level: internship, entry level
        "f_TPR": "r604800",      # posted in the past week
        "start": 0,
    }, delay=DELAY)
    jobs = []
    for card in LexborHTMLParser(html).css("div.base-search-card"):
        urn = card.attributes.get("data-entity-urn") or ""
        job_id = urn.rsplit(":", 1)[-1]
        link = card.css_first("a.base-card__full-link")
        title = card.css_first(".base-search-card__title")
        if not (job_id and link and title):
            continue
        company = card.css_first(".base-search-card__subtitle")
        location = card.css_first(".job-search-card__location")
        time_el = card.css_first("time")
        jobs.append(RawJob(
            source="linkedin",
            external_id=job_id,
            title=clean(title.text()),
            url=f"https://www.linkedin.com/jobs/view/{job_id}/",
            company=clean(company.text()) if company else "",
            location=clean(location.text()) if location else "",
            posted_text=clean(time_el.text()) if time_el else "",
            posted_at=time_el.attributes.get("datetime") if time_el else None,
        ))
    return jobs


def fetch_description(fetch: Fetcher, job: RawJob) -> str:
    html = fetch.get(DETAIL_URL.format(id=job.external_id), delay=DELAY)
    node = LexborHTMLParser(html).css_first(".show-more-less-html__markup")
    return clean(node.text(separator=" ")) if node else ""
