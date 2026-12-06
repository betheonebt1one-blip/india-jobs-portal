"""Reader for company-built careers pages.

1. If the careers page links out to a known platform (Workday, Greenhouse, ...), use that.
2. Otherwise read schema.org JobPosting data (the tags companies add for Google Jobs)
   from the careers page and from up to GENERIC_MAX_PAGES job pages it links to.
"""
import datetime as dt
import hashlib
import json
import os
import re
from urllib.parse import urljoin, urlparse

from bs4 import BeautifulSoup

from . import ats, net

MAX_PAGES = int(os.environ.get("GENERIC_MAX_PAGES", "25"))
JOB_LINK = re.compile(r"/(job|jobs|job-details|jobdetail|position|positions|opening|openings|vacanc|requisition|career/\w+|careers/[\w-]*\d)", re.I)


def _base_domain(host: str) -> str:
    parts = host.lower().split(".")
    if len(parts) >= 3 and parts[-2] in ("co", "com", "net", "org", "gov", "ac") and len(parts[-1]) == 2:
        return ".".join(parts[-3:])
    return ".".join(parts[-2:])


def find_platform_link(html: str, page_url: str) -> str:
    """Return the first link on the page that points to a supported hiring platform."""
    soup = BeautifulSoup(html, "lxml")
    for tag in soup.find_all(["a", "iframe"], href=True) + soup.find_all("iframe", src=True):
        href = urljoin(page_url, tag.get("href") or tag.get("src"))
        if ats.detect(href) in ats.SUPPORTED:
            return href
    return ""


def _iter_ld(obj):
    if isinstance(obj, list):
        for x in obj:
            yield from _iter_ld(x)
    elif isinstance(obj, dict):
        if "@graph" in obj:
            yield from _iter_ld(obj["@graph"])
        yield obj


def _is_jobposting(o: dict) -> bool:
    t = o.get("@type")
    return t == "JobPosting" or (isinstance(t, list) and "JobPosting" in t)


def _location(o: dict) -> str:
    if str(o.get("jobLocationType", "")).upper() == "TELECOMMUTE":
        return "Remote"
    locs = o.get("jobLocation") or []
    if isinstance(locs, dict):
        locs = [locs]
    names = []
    for loc in locs:
        if not isinstance(loc, dict):
            continue
        addr = loc.get("address") or {}
        if isinstance(addr, str):
            names.append(addr)
            continue
        country = addr.get("addressCountry")
        if isinstance(country, dict):
            country = country.get("name")
        bits = [addr.get("addressLocality"), addr.get("addressRegion"), country]
        txt = ", ".join(b for b in bits if isinstance(b, str) and b)
        if txt and txt not in names:
            names.append(txt)
    return "; ".join(names)


def parse_jobpostings(html: str, page_url: str, today: dt.date | None = None) -> list:
    today = today or dt.date.today()
    soup = BeautifulSoup(html, "lxml")
    out = []
    for s in soup.find_all("script", type=re.compile(r"ld\+json", re.I)):
        raw = (s.string or s.get_text() or "").strip()
        if not raw:
            continue
        try:
            data = json.loads(raw)
        except ValueError:
            try:
                data = json.loads(re.sub(r"[\x00-\x1f]", " ", raw))
            except ValueError:
                continue
        for o in _iter_ld(data):
            if not _is_jobposting(o):
                continue
            valid = str(o.get("validThrough") or "")[:10]
            if valid:
                try:
                    if dt.date.fromisoformat(valid) < today:
                        continue  # expired posting
                except ValueError:
                    pass
            url = o.get("url") or page_url
            ident = o.get("identifier")
            if isinstance(ident, dict):
                ident = ident.get("value")
            key = str(ident or url)
            out.append({
                "id": "page:" + hashlib.sha1((urlparse(page_url).netloc + key).encode()).hexdigest()[:16],
                "title": BeautifulSoup(str(o.get("title") or ""), "lxml").get_text(" ").strip(),
                "location": _location(o),
                "posted": str(o.get("datePosted") or "")[:10],
                "url": url,
                "source": "careers-page",
            })
    return out


def job_links(html: str, page_url: str) -> list:
    soup = BeautifulSoup(html, "lxml")
    base = _base_domain(urlparse(page_url).netloc)
    seen, links = set(), []
    for a in soup.find_all("a", href=True):
        href = urljoin(page_url, a["href"]).split("#")[0]
        p = urlparse(href)
        if p.scheme not in ("http", "https") or _base_domain(p.netloc) != base:
            continue
        if href.rstrip("/") == page_url.rstrip("/") or href in seen:
            continue
        if JOB_LINK.search(p.path):
            seen.add(href)
            links.append(href)
    return links


def fetch_generic(url: str) -> tuple[list, str]:
    """Returns (jobs, platform_used)."""
    html = net.get(url).text
    linked = find_platform_link(html, url)
    if linked:
        kind = ats.detect(linked)
        return ats.FETCHERS[kind](linked), kind
    jobs = {j["id"]: j for j in parse_jobpostings(html, url)}
    for link in job_links(html, url)[:MAX_PAGES]:
        try:
            for j in parse_jobpostings(net.get(link).text, link):
                jobs.setdefault(j["id"], j)
        except Exception:
            continue
    return list(jobs.values()), "careers-page"
