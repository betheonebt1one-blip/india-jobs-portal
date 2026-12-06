"""Detect which hiring platform (ATS) a careers URL uses, and read its public job list.

Each platform has a parse_* function (pure, testable) and a fetch_* function (does HTTP).
Every job comes back as a dict with: id, title, location, posted, url, source.
"""
import os
import re
from urllib.parse import urlparse

from . import net

MAX_JOBS = int(os.environ.get("MAX_JOBS_PER_COMPANY", "2000"))

# Platforms we can read through their public job-board endpoints.
SUPPORTED = ("workday", "greenhouse", "lever", "smartrecruiters", "ashby")
# Platforms we recognise but read only through the generic page reader for now.
KNOWN_OTHER = {
    "successfactors": ("successfactors.com", "successfactors.eu", "sapsf.com", "jobs.sap.com"),
    "oracle": ("oraclecloud.com",),
    "taleo": ("taleo.net",),
    "darwinbox": ("darwinbox.in", "darwinbox.com"),
    "keka": ("keka.com",),
    "zoho": ("zohorecruit.com", "zohorecruit.in"),
    "icims": ("icims.com",),
    "phenom": ("phenompeople.com",),
    "ripplehire": ("ripplehire.com",),
    "freshteam": ("freshteam.com",),
    "eightfold": ("eightfold.ai",),
}


def detect(url: str) -> str:
    if not url:
        return ""
    host = urlparse(url).netloc.lower()
    if "myworkdayjobs.com" in host or "myworkdaysite.com" in host:
        return "workday"
    if host.endswith("greenhouse.io"):
        return "greenhouse"
    if host.endswith("lever.co"):
        return "lever"
    if host.endswith("smartrecruiters.com"):
        return "smartrecruiters"
    if host.endswith("ashbyhq.com"):
        return "ashby"
    for name, domains in KNOWN_OTHER.items():
        if any(host == d or host.endswith("." + d) for d in domains):
            return name
    return "custom"


def _first_path_part(url: str, skip_lang: bool = False) -> str:
    parts = [p for p in urlparse(url).path.split("/") if p]
    if skip_lang and parts and re.fullmatch(r"[a-z]{2}(-[A-Za-z]{2})?", parts[0]):
        parts = parts[1:]
    return parts[0] if parts else ""


# ---------------------------------------------------------------- Workday
def workday_endpoint(url: str):
    p = urlparse(url)
    host = p.netloc.lower()
    tenant = host.split(".")[0]
    site = _first_path_part(url, skip_lang=True)
    if not site:
        return None
    return host, tenant, site, f"https://{host}/wday/cxs/{tenant}/{site}/jobs"


def parse_workday(data: dict, host: str, site: str) -> list:
    out = []
    for j in data.get("jobPostings", []) or []:
        path = j.get("externalPath") or ""
        if not path:
            continue
        out.append({
            "id": "workday:" + host + path,
            "title": (j.get("title") or "").strip(),
            "location": (j.get("locationsText") or "").strip(),
            "posted": (j.get("postedOn") or "").strip(),  # e.g. "Posted 3 Days Ago"
            "url": f"https://{host}/{site}{path}",
            "source": "workday",
        })
    return out


def fetch_workday(url: str) -> list:
    ep = workday_endpoint(url)
    if not ep:
        raise ValueError("cannot read Workday site name from URL")
    host, _tenant, site, api = ep
    jobs, offset, total = [], 0, None
    while offset < MAX_JOBS:
        body = {"appliedFacets": {}, "limit": 20, "offset": offset, "searchText": ""}
        data = net.post(api, json=body, headers={"Accept": "application/json"}).json()
        if total is None:
            total = data.get("total") or 0
        page = parse_workday(data, host, site)
        if not page:
            break
        jobs.extend(page)
        offset += 20
        if offset >= total:
            break
    return jobs


# ---------------------------------------------------------------- Greenhouse
def greenhouse_token(url: str) -> str:
    p = urlparse(url)
    if "for=" in p.query:  # embed URLs: ...embed/job_board?for=token
        m = re.search(r"for=([A-Za-z0-9_-]+)", p.query)
        if m:
            return m.group(1)
    return _first_path_part(url)


def parse_greenhouse(data: dict) -> list:
    out = []
    for j in data.get("jobs", []) or []:
        out.append({
            "id": f"greenhouse:{j.get('id')}",
            "title": (j.get("title") or "").strip(),
            "location": ((j.get("location") or {}).get("name") or "").strip(),
            "posted": (j.get("first_published") or j.get("updated_at") or "")[:10],
            "url": j.get("absolute_url") or "",
            "source": "greenhouse",
        })
    return out


def fetch_greenhouse(url: str) -> list:
    token = greenhouse_token(url)
    data = net.get(f"https://boards-api.greenhouse.io/v1/boards/{token}/jobs").json()
    return parse_greenhouse(data)[:MAX_JOBS]


# ---------------------------------------------------------------- Lever
def parse_lever(data: list) -> list:
    import datetime as dt
    out = []
    for j in data or []:
        cats = j.get("categories") or {}
        created = j.get("createdAt")
        posted = dt.datetime.fromtimestamp(created / 1000, dt.timezone.utc).date().isoformat() if isinstance(created, (int, float)) else ""
        out.append({
            "id": f"lever:{j.get('id')}",
            "title": (j.get("text") or "").strip(),
            "location": (cats.get("location") or "").strip(),
            "posted": posted,
            "url": j.get("hostedUrl") or "",
            "source": "lever",
        })
    return out


def fetch_lever(url: str) -> list:
    host = urlparse(url).netloc.lower()
    company = _first_path_part(url)
    api_host = "api.eu.lever.co" if ".eu." in host else "api.lever.co"
    data = net.get(f"https://{api_host}/v0/postings/{company}?mode=json").json()
    return parse_lever(data)[:MAX_JOBS]


# ---------------------------------------------------------------- SmartRecruiters
def parse_smartrecruiters(data: dict, company: str) -> list:
    out = []
    for j in data.get("content", []) or []:
        loc = j.get("location") or {}
        loc_txt = ", ".join(x for x in (loc.get("city"), loc.get("region"), (loc.get("country") or "").upper()) if x)
        if loc.get("remote"):
            loc_txt = (loc_txt + " (Remote)").strip()
        out.append({
            "id": f"smartrecruiters:{j.get('id')}",
            "title": (j.get("name") or "").strip(),
            "location": loc_txt,
            "posted": (j.get("releasedDate") or "")[:10],
            "url": f"https://jobs.smartrecruiters.com/{company}/{j.get('id')}",
            "source": "smartrecruiters",
        })
    return out


def fetch_smartrecruiters(url: str) -> list:
    company = _first_path_part(url)
    jobs, offset = [], 0
    while offset < MAX_JOBS:
        data = net.get(f"https://api.smartrecruiters.com/v1/companies/{company}/postings",
                       params={"limit": 100, "offset": offset}).json()
        page = parse_smartrecruiters(data, company)
        jobs.extend(page)
        offset += 100
        if not page or offset >= (data.get("totalFound") or 0):
            break
    return jobs


# ---------------------------------------------------------------- Ashby
def parse_ashby(data: dict) -> list:
    out = []
    for j in data.get("jobs", []) or []:
        out.append({
            "id": "ashby:" + (j.get("id") or j.get("jobUrl") or ""),
            "title": (j.get("title") or "").strip(),
            "location": (j.get("location") or "").strip(),
            "posted": (j.get("publishedAt") or "")[:10],
            "url": j.get("jobUrl") or "",
            "source": "ashby",
        })
    return out


def fetch_ashby(url: str) -> list:
    org = _first_path_part(url)
    data = net.get(f"https://api.ashbyhq.com/posting-api/job-board/{org}").json()
    return parse_ashby(data)[:MAX_JOBS]


FETCHERS = {
    "workday": fetch_workday,
    "greenhouse": fetch_greenhouse,
    "lever": fetch_lever,
    "smartrecruiters": fetch_smartrecruiters,
    "ashby": fetch_ashby,
}
