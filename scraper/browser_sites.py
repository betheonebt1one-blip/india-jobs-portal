"""Careers sites that only show jobs after JavaScript runs (e.g. TCS iBegin).

A real headless browser opens the public search pages the way a visitor would.
The page fetches its own data; we read the job list it receives for display.
We never handle the site's tokens or call its private endpoints ourselves.
Polite by design: one browser, a pause between pages, once per run.
"""
import os
import time
from urllib.parse import urlparse

PAGE_SIZE = 50
PAUSE = float(os.environ.get("BROWSER_PAGE_PAUSE", "3"))
MAX_PAGES = int(os.environ.get("BROWSER_MAX_PAGES", "60"))


# ---------------------------------------------------------------- TCS iBegin
TCS_HOST = "ibegin.tcsapps.com"


def parse_tcs(payload: dict, base: str = f"https://{TCS_HOST}") -> list:
    out = []
    for j in (payload or {}).get("content", []) or []:
        jid = j.get("id")
        if not jid:
            continue
        lo, hi = j.get("minimumExperienceInYears"), j.get("maximumExperienceInYears")
        exp = f"{lo}-{hi} yrs" if lo is not None and hi is not None else ""
        out.append({
            "id": f"tcs:{jid}",
            "title": (j.get("title") or "").strip() + (" (Walk-in)" if j.get("walkIn") else ""),
            "location": (j.get("location") or "").strip(),
            "posted": "",
            "experience": exp,
            "apply_by": str(j.get("applyBy") or "")[:10],
            "url": f"{base}/candidate/next/en-IN/jobs/{jid}",
            "source": "tcs-ibegin",
        })
    return out


def _is_tcs_page(resp, page_no: int) -> bool:
    """The search page may load more than once; take the response for this page at our page size."""
    import json
    if "/search/jobs" not in resp.url or resp.request.method != "POST" or resp.status != 200:
        return False
    try:
        body = json.loads(resp.request.post_data or "{}")
    except ValueError:
        return False
    return body.get("page") == page_no and body.get("resultsPerPage") == PAGE_SIZE


def _launch(p):
    """Use the Chrome already installed on GitHub's runners; download Chromium only if missing."""
    try:
        return p.chromium.launch(channel="chrome", headless=True)
    except Exception:
        try:
            return p.chromium.launch(headless=True)
        except Exception:
            import subprocess, sys
            subprocess.run([sys.executable, "-m", "playwright", "install", "--with-deps", "chromium"], check=False)
            return p.chromium.launch(headless=True)


def fetch_tcs(url: str, base: str | None = None) -> list:
    from playwright.sync_api import sync_playwright

    p_url = urlparse(url)
    base = base or f"{p_url.scheme}://{p_url.netloc}"
    jobs, seen = [], set()
    with sync_playwright() as p:
        browser = _launch(p)
        page = browser.new_page(user_agent=os.environ.get("BROWSER_UA") or None)
        try:
            page_no, total_pages = 1, 1
            while page_no <= min(total_pages, MAX_PAGES):
                search = (f"{base}/candidate/next/en-IN/jobs/search?page={page_no}&size={PAGE_SIZE}"
                          "&regular=true&walkin=true&sort=relevance%20desc")
                with page.expect_response(
                    lambda r, n=page_no: _is_tcs_page(r, n),
                    timeout=45000,
                ) as resp_info:
                    page.goto(search, wait_until="domcontentloaded", timeout=60000)
                data = resp_info.value.json()
                payload = data.get("payload") or {}
                total_pages = int(payload.get("totalPages") or 1)
                new = [j for j in parse_tcs(payload, base) if j["id"] not in seen]
                if not new:
                    break
                for j in new:
                    seen.add(j["id"])
                jobs.extend(new)
                page_no += 1
                time.sleep(PAUSE)
        finally:
            browser.close()
    return jobs


# ---------------------------------------------------------------- Param.ai (e.g. Maruti Suzuki)
PARAM_SUFFIX = ".app.param.ai"


def _months_to_years(v):
    if v is None:
        return None
    y = round(float(v) / 12, 1)
    return int(y) if y == int(y) else y


def parse_param(data: dict, base: str) -> list:
    """Response of /api/career/get_job/: {"data": {category: {"jobs": [...]}}}. Recruiter details are not kept."""
    out = []
    groups = (data or {}).get("data") or {}
    for category, group in groups.items():
        for j in (group or {}).get("jobs", []) or []:
            if not j.get("id"):
                continue
            lo, hi = _months_to_years(j.get("min_exp")), _months_to_years(j.get("max_exp"))
            exp = f"{lo}-{hi} yrs" if lo is not None and hi is not None else ""
            locs = ", ".join(j.get("locations") or [])
            if j.get("is_remote"):
                locs = (locs + " (Remote)").strip()
            out.append({
                "id": f"param:{urlparse(base).netloc}:{j['id']}",
                "title": (j.get("title") or "").strip(),
                "location": locs,
                "posted": str(j.get("created_at") or "")[:10],
                "experience": exp,
                "apply_by": "",
                "url": j.get("apply_url") or f"{base}/jobs/{j.get('slug', '')}",
                "source": "param.ai",
            })
    return out


def fetch_param(url: str, base: str | None = None) -> list:
    from playwright.sync_api import sync_playwright

    p_url = urlparse(url)
    base = base or f"{p_url.scheme}://{p_url.netloc}"
    with sync_playwright() as p:
        browser = _launch(p)
        page = browser.new_page(user_agent=os.environ.get("BROWSER_UA") or None)
        try:
            with page.expect_response(lambda r: "/api/career/get_job/" in r.url and r.status == 200,
                                      timeout=45000) as resp_info:
                page.goto(f"{base}/jobs/", wait_until="domcontentloaded", timeout=60000)
            return parse_param(resp_info.value.json(), base)
        finally:
            browser.close()


# host match -> fetcher
SITES = {TCS_HOST: fetch_tcs, PARAM_SUFFIX: fetch_param}


def match(url: str):
    host = urlparse(url or "").netloc.lower()
    for key, fn in SITES.items():
        if (key.startswith(".") and host.endswith(key)) or key == host:
            return fn
    return None
