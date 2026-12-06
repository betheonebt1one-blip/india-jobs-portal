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


# host substring -> fetcher
SITES = {TCS_HOST: fetch_tcs}


def match(url: str):
    host = urlparse(url or "").netloc.lower()
    for key, fn in SITES.items():
        if key in host:
            return fn
    return None
