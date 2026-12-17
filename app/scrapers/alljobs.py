"""AllJobs guest search. The result list already includes the full job text."""
from selectolax.lexbor import LexborHTMLParser

from .base import Fetcher, RawJob, clean, hebrew_age_to_iso

SEARCH_URL = "https://www.alljobs.co.il/SearchResultsGuest.aspx"


def search(fetch: Fetcher, keyword: str) -> list[RawJob]:
    html = fetch.get(SEARCH_URL, {"page": 1, "position": "", "type": "", "freetxt": keyword})
    jobs = []
    for top in LexborHTMLParser(html).css("div.job-content-top"):
        link = top.css_first(".job-content-top-title a[href*='JobID=']")
        if not link:
            continue
        href = link.attributes.get("href", "")
        job_id = href.split("JobID=")[-1].split("&")[0]
        company = top.css_first(".job-content-top-title .T14 a")
        location = top.css_first(".job-content-top-location a")
        date = top.css_first(".job-content-top-date")
        desc = top.css_first(".job-content-top-desc")
        posted = clean(date.text()) if date else ""
        jobs.append(RawJob(
            source="alljobs",
            external_id=job_id,
            title=clean(link.text()),
            url=f"https://www.alljobs.co.il/Search/UploadSingle.aspx?JobID={job_id}",
            company=clean(company.text()) if company else "",
            location=clean(location.text()) if location else "",
            description=clean(desc.text(separator=" ")) if desc else "",
            posted_text=posted,
            posted_at=hebrew_age_to_iso(posted),
        ))
    return jobs
