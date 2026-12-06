"""Daily run: read every known careers page, merge with yesterday's data, write outputs.

Outputs (in docs/data/, served by GitHub Pages):
  jobs.json            all open jobs + jobs closed in the last KEEP_CLOSED_DAYS days
  jobs.csv             the same as a spreadsheet
  companies.csv        per-company status: careers page, platform, open jobs, last result
"""
import csv
import datetime as dt
import json
import os
import sys
import time
import traceback
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

from . import ats, browser_sites, generic
from .discover import COMPANIES, MAP, load_csv

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "docs" / "data"
WORKERS = int(os.environ.get("WORKERS", "8"))
SHARDS = max(1, int(os.environ.get("SHARDS", "1")))  # 5 = each company every 5th day
KEEP_CLOSED_DAYS = int(os.environ.get("KEEP_CLOSED_DAYS", "30"))
MAX_MINUTES = float(os.environ.get("MAX_MINUTES", "300"))
JOB_FIELDS = ["company", "rank", "title", "location", "experience", "posted", "apply_by", "source", "url",
              "status", "first_seen", "last_seen", "closed_on", "id"]
STATUS_FIELDS = ["rank", "company", "category", "careers_url", "platform", "open_jobs",
                 "last_run", "last_result", "last_success"]


def scrape_company(row: dict) -> tuple[list, str]:
    url = row["careers_url"]
    special = browser_sites.match(url)
    if special:
        return special(url), "browser"
    kind = ats.detect(url)
    if kind in ats.FETCHERS:
        return ats.FETCHERS[kind](url), kind
    return generic.fetch_generic(url)


def merge(previous: list, fresh: dict, scraped_ok: set, today: str) -> list:
    """fresh: {rank: [jobs]} for companies scraped successfully today."""
    by_id = {j["id"]: j for j in previous}
    for rank, jobs in fresh.items():
        for j in jobs:
            old = by_id.get(j["id"])
            j = dict(j)
            j["first_seen"] = (old or {}).get("first_seen") or today
            j["last_seen"] = today
            j["status"] = "open"
            j["closed_on"] = ""
            by_id[j["id"]] = j
    seen_today = {j["id"] for jobs in fresh.values() for j in jobs}
    cutoff = (dt.date.fromisoformat(today) - dt.timedelta(days=KEEP_CLOSED_DAYS)).isoformat()
    out = []
    for j in by_id.values():
        if j.get("status") == "open" and j["rank"] in scraped_ok and j["id"] not in seen_today:
            j["status"], j["closed_on"] = "closed", today
        if j.get("status") == "closed" and (j.get("closed_on") or today) < cutoff:
            continue
        out.append(j)
    out.sort(key=lambda j: (j["status"] != "open", int(j["rank"]), j.get("title", "")))
    return out


def main() -> None:
    started = time.monotonic()
    today = dt.date.today().isoformat()
    companies = {c["rank"]: c for c in load_csv(COMPANIES)}
    careers = {r["rank"]: r for r in load_csv(MAP) if r.get("careers_url")}
    prev_jobs = json.loads((OUT / "jobs.json").read_text(encoding="utf-8"))["jobs"] if (OUT / "jobs.json").exists() else []
    prev_status = {r["rank"]: r for r in load_csv(OUT / "companies.csv")}

    shard = dt.date.today().toordinal() % SHARDS
    todo = [careers[r] for r in sorted(careers, key=int) if (int(r) % SHARDS) == shard]
    print(f"{len(careers)} companies with careers pages; scraping {len(todo)} today (shard {shard + 1}/{SHARDS})")

    fresh, ok, results = {}, set(), {}
    with ThreadPoolExecutor(max_workers=WORKERS) as pool:
        futures = {}
        for row in todo:
            futures[pool.submit(scrape_company, row)] = row
        for fut in as_completed(futures):
            row = futures[fut]
            rank = row["rank"]
            name = companies.get(rank, {}).get("company", row.get("company", ""))
            try:
                jobs, used = fut.result()
                for j in jobs:
                    j["company"], j["rank"] = name, rank
                fresh[rank], results[rank] = jobs, (f"ok via {used}: {len(jobs)} jobs", used)
                ok.add(rank)
            except PermissionError as e:
                results[rank] = (f"skipped: {e}", ats.detect(row["careers_url"]))
            except Exception as e:  # keep going; one bad site must not stop the run
                results[rank] = (f"error: {type(e).__name__}: {str(e)[:150]}", ats.detect(row["careers_url"]))
                if os.environ.get("DEBUG"):
                    traceback.print_exc()
            if (time.monotonic() - started) / 60 > MAX_MINUTES:
                print("time budget reached; saving what we have", file=sys.stderr)
                for f in futures:
                    f.cancel()
                break

    jobs = merge(prev_jobs, fresh, ok, today)
    OUT.mkdir(parents=True, exist_ok=True)
    payload = {"updated": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
               "open_jobs": sum(1 for j in jobs if j["status"] == "open"), "jobs": jobs}
    (OUT / "jobs.json").write_text(json.dumps(payload, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    with open(OUT / "jobs.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=JOB_FIELDS, extrasaction="ignore")
        w.writeheader()
        w.writerows(jobs)

    open_count = {}
    for j in jobs:
        if j["status"] == "open":
            open_count[j["rank"]] = open_count.get(j["rank"], 0) + 1
    status_rows = []
    for rank in sorted(companies, key=int):
        c, prev = companies[rank], prev_status.get(rank, {})
        url = careers.get(rank, {}).get("careers_url", "")
        res = results.get(rank)
        status_rows.append({
            "rank": rank, "company": c["company"], "category": c["category"], "careers_url": url,
            "platform": res[1] if res else (prev.get("platform") or ats.detect(url)),
            "open_jobs": open_count.get(rank, 0),
            "last_run": today if res else prev.get("last_run", ""),
            "last_result": res[0] if res else (prev.get("last_result") or ("no careers page found yet" if not url else "")),
            "last_success": today if rank in ok else prev.get("last_success", ""),
        })
    with open(OUT / "companies.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=STATUS_FIELDS)
        w.writeheader()
        w.writerows(status_rows)
    errors = sum(1 for r in results.values() if not r[0].startswith("ok"))
    print(f"done in {(time.monotonic() - started) / 60:.1f} min: {len(ok)} ok, {errors} failed/skipped, "
          f"{payload['open_jobs']} open jobs in total")


if __name__ == "__main__":
    main()
