# Careers-page jobs aggregator (India top 1000)

Collects open jobs every day from the **official careers pages** of India's top 1,000 listed
companies (AMFI market-cap list, Jan–Jun 2026) and publishes them as a searchable page plus
JSON/CSV files your portal can read. Everything runs on GitHub's servers (GitHub Actions), not your PC.

## How it works

1. **Find careers pages** (`scraper/discover.py`): one Serper.dev Google search per company,
   picking the official careers page and skipping job boards (LinkedIn, Naukri, Glassdoor...).
   Each company is searched once and the result is saved in `state/careers_map.csv`;
   companies with no result are retried every 30 days.
2. **Read jobs** (`scraper/run.py`) through each hiring platform's public job-board endpoint:
   Workday, Greenhouse, Lever, SmartRecruiters, Ashby. Company-built pages are read via the
   schema.org `JobPosting` tags that companies publish for Google Jobs, and via any link they
   make to one of the supported platforms. Platforms not yet supported (SuccessFactors, Oracle,
   Taleo, Darwinbox, ...) fall back to that page reader; `docs/data/companies.csv` shows which
   platform each company uses and whether it worked, so you can see where to add a reader next.
3. **Track changes**: new jobs get `first_seen`; jobs that disappear are marked `closed` and
   removed 30 days later.

Politeness built in: robots.txt is respected, at most one request per host every 1.5 s,
an honest user agent with your contact address, and the page shows only title, location and
date with a link to apply on the company's own site.

## Outputs (`docs/data/`)

| File | What |
| --- | --- |
| `jobs.json` | `{updated, open_jobs, jobs:[{company, rank, title, location, posted, source, url, status, first_seen, last_seen, closed_on, id}]}` |
| `jobs.csv` | same as a spreadsheet |
| `companies.csv` | per company: careers URL, platform, open jobs, last result |

With GitHub Pages on, your portal can read
`https://<user>.github.io/<repo>/data/jobs.json`, and `https://<user>.github.io/<repo>/`
is a ready-made searchable jobs page.

## Setup

1. Public repository (unlimited free Actions minutes).
2. **Settings → Secrets and variables → Actions**: secret `SERPER_API_KEY`.
   Optional variables: `BOT_CONTACT` (contact shown to sites), `SHARDS` (e.g. `5` = each company
   every 5th day), `WORKERS` (default 8).
3. **Settings → Pages**: Deploy from a branch, `main`, folder `/docs`.
4. Runs daily at 05:47 IST, on any change to `scraper/`, `data/` or the workflow, and from
   **Actions → Daily jobs refresh → Run workflow**.

## Fixing a wrong careers page

Add a row to `data/careers_overrides.csv` (`rank,careers_url,note`). Overrides always win.
Pointing a company at its Workday/Greenhouse/Lever URL, when it has one, gives the most complete list.

## Settings (environment variables)

`PER_HOST_DELAY` (1.5), `MAX_JOBS_PER_COMPANY` (2000), `GENERIC_MAX_PAGES` (25),
`KEEP_CLOSED_DAYS` (30), `MAX_MINUTES` (300), `REDISCOVER_DAYS` (30), `MAX_SEARCHES_PER_RUN` (1000).

## Tests

`pip install -r requirements.txt && python -m pytest -q` (offline, uses sample responses).

## Note

Some companies' website terms restrict automated access; check before relying on a site
long-term, and honour any request to stop. This is not legal advice.
