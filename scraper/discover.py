"""Find each company's official careers page with the Serper.dev Google search API.

Runs only for companies that have no careers URL yet (or whose last search found
nothing more than REDISCOVER_DAYS ago), so the 1,000 searches are spent once.
Manual fixes in data/careers_overrides.csv always win.
"""
import csv
import datetime as dt
import os
import re
import sys
from pathlib import Path
from urllib.parse import urlparse

import requests

from . import ats

ROOT = Path(__file__).resolve().parent.parent
COMPANIES = ROOT / "data" / "companies.csv"
OVERRIDES = ROOT / "data" / "careers_overrides.csv"
MAP = ROOT / "state" / "careers_map.csv"
MAP_FIELDS = ["rank", "company", "careers_url", "platform", "how", "checked_on"]
REDISCOVER_DAYS = int(os.environ.get("REDISCOVER_DAYS", "30"))
MAX_SEARCHES = int(os.environ.get("MAX_SEARCHES_PER_RUN", "1000"))

# Job boards and other sites that are never the company's own careers page.
NOT_OFFICIAL = (
    "linkedin.", "naukri.", "indeed.", "glassdoor.", "ambitionbox.", "foundit.", "monsterindia.",
    "shine.com", "timesjobs.", "instahyre.", "apna.co", "internshala.", "wikipedia.", "facebook.",
    "twitter.", "x.com", "youtube.", "instagram.", "quora.", "reddit.", "cutshort.", "hirist.",
    "freshersworld.", "workindia.", "jobhai.", "iimjobs.", "simplyhired.", "careerjet.", "jooble.",
    "talent.com", "unstop.", "geeksforgeeks.", "prepinsta.", "medium.com", "moneycontrol.",
    "economictimes.", "livemint.", "business-standard.", "ndtv.", "zaubacorp.", "tofler.",
    "screener.in", "nseindia.", "bseindia.", "tracxn.", "crunchbase.", "comparably.", "kununu.",
)
CAREER_WORDS = re.compile(r"career|jobs?\b|job-|vacanc|opening|join-?us|work-?with-?us|recruit|talent|hiring", re.I)


def _tokens(name: str) -> list:
    stop = {"india", "indian", "limited", "ltd", "the", "and", "of", "company", "corporation",
            "industries", "services", "bank", "finance", "financial", "international", "group", "co"}
    return [t for t in re.findall(r"[a-z0-9]+", name.lower()) if len(t) >= 3 and t not in stop]


def score(url: str, company: str) -> int:
    host = urlparse(url).netloc.lower()
    if not host or any(b in host for b in NOT_OFFICIAL):
        return -1
    s = 0
    kind = ats.detect(url)
    if kind in ats.SUPPORTED:
        s += 5
    elif kind != "custom":
        s += 4
    if CAREER_WORDS.search(url):
        s += 3
    toks = _tokens(company)
    if any(t in host for t in toks) or any(t in url.lower() for t in toks):
        s += 2
    return s


def pick(results: list, company: str) -> str:
    best, best_s = "", 0
    for r in results:
        url = r.get("link") or ""
        s = score(url, company)
        if s > best_s:
            best, best_s = url, s
    return best if best_s >= 5 else ""


def serper_search(q: str, key: str) -> list:
    r = requests.post("https://google.serper.dev/search",
                      headers={"X-API-KEY": key, "Content-Type": "application/json"},
                      json={"q": q, "gl": "in", "hl": "en", "num": 10}, timeout=30)
    r.raise_for_status()
    return r.json().get("organic", [])


def load_csv(path: Path) -> list:
    if not path.exists():
        return []
    with open(path, newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def main() -> None:
    key = os.environ.get("SERPER_API_KEY", "").strip()
    companies = load_csv(COMPANIES)
    current = {r["rank"]: r for r in load_csv(MAP)}
    overrides = {r["rank"]: r["careers_url"].strip() for r in load_csv(OVERRIDES) if r.get("careers_url", "").strip()}
    today = dt.date.today()
    searches = 0
    for c in companies:
        rank = c["rank"]
        if rank in overrides:
            url = overrides[rank]
            current[rank] = {"rank": rank, "company": c["company"], "careers_url": url,
                             "platform": ats.detect(url), "how": "override", "checked_on": today.isoformat()}
            continue
        row = current.get(rank)
        if row and row.get("careers_url"):
            continue
        if row and row.get("checked_on"):
            try:
                if (today - dt.date.fromisoformat(row["checked_on"])).days < REDISCOVER_DAYS:
                    continue
            except ValueError:
                pass
        if not key:
            print("SERPER_API_KEY not set; skipping search", file=sys.stderr)
            break
        if searches >= MAX_SEARCHES:
            break
        try:
            results = serper_search(f"{c['search_name']} careers jobs official", key)
            searches += 1
        except requests.RequestException as e:
            print(f"search failed for {c['company']}: {e}", file=sys.stderr)
            continue
        url = pick(results, c["search_name"])
        current[rank] = {"rank": rank, "company": c["company"], "careers_url": url,
                         "platform": ats.detect(url), "how": "serper" if url else "not_found",
                         "checked_on": today.isoformat()}
    MAP.parent.mkdir(parents=True, exist_ok=True)
    rows = sorted(current.values(), key=lambda r: int(r["rank"]))
    with open(MAP, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=MAP_FIELDS)
        w.writeheader()
        w.writerows(rows)
    found = sum(1 for r in rows if r.get("careers_url"))
    print(f"discovery: {searches} searches this run, careers pages known for {found}/{len(companies)} companies")


if __name__ == "__main__":
    main()
