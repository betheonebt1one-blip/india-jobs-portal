"""Offline tests: sample responses in the shapes each platform returns. Run: python -m pytest -q"""
import datetime as dt

from scraper import ats, discover, generic, run


def test_detect():
    assert ats.detect("https://tcs.wd3.myworkdayjobs.com/en-US/Careers") == "workday"
    assert ats.detect("https://job-boards.greenhouse.io/acme") == "greenhouse"
    assert ats.detect("https://jobs.lever.co/acme") == "lever"
    assert ats.detect("https://careers.smartrecruiters.com/Acme1") == "smartrecruiters"
    assert ats.detect("https://jobs.ashbyhq.com/acme") == "ashby"
    assert ats.detect("https://career5.successfactors.eu/careers?company=x") == "successfactors"
    assert ats.detect("https://acme.darwinbox.in/ms/candidate/careers") == "darwinbox"
    assert ats.detect("https://www.acme.com/careers") == "custom"


def test_workday():
    host, tenant, site, api = ats.workday_endpoint("https://acme.wd3.myworkdayjobs.com/en-US/External_Careers")
    assert (tenant, site) == ("acme", "External_Careers")
    assert api == "https://acme.wd3.myworkdayjobs.com/wday/cxs/acme/External_Careers/jobs"
    data = {"total": 1, "jobPostings": [{"title": "Data Analyst", "externalPath": "/job/Mumbai/Data-Analyst_R123",
                                         "locationsText": "Mumbai", "postedOn": "Posted Today"}]}
    j = ats.parse_workday(data, host, site)[0]
    assert j["url"] == "https://acme.wd3.myworkdayjobs.com/External_Careers/job/Mumbai/Data-Analyst_R123"
    assert j["title"] == "Data Analyst" and j["location"] == "Mumbai"


def test_greenhouse_lever_sr_ashby():
    gh = ats.parse_greenhouse({"jobs": [{"id": 7, "title": "SDE", "absolute_url": "https://x/7",
                                         "location": {"name": "Bengaluru"}, "updated_at": "2026-12-01T10:00:00Z"}]})
    assert gh[0]["id"] == "greenhouse:7" and gh[0]["posted"] == "2026-12-01"
    assert ats.greenhouse_token("https://boards.greenhouse.io/embed/job_board?for=acme") == "acme"
    lv = ats.parse_lever([{"id": "a1", "text": "Intern", "hostedUrl": "https://jobs.lever.co/acme/a1",
                           "categories": {"location": "Pune"}, "createdAt": 1764547200000}])
    assert lv[0]["posted"] == "2025-12-01" and lv[0]["location"] == "Pune"
    sr = ats.parse_smartrecruiters({"content": [{"id": "99", "name": "Engineer", "releasedDate": "2026-11-30T00:00:00Z",
                                                 "location": {"city": "Delhi", "country": "in"}}]}, "Acme1")
    assert sr[0]["url"] == "https://jobs.smartrecruiters.com/Acme1/99" and sr[0]["location"] == "Delhi, IN"
    ab = ats.parse_ashby({"jobs": [{"id": "z", "title": "PM", "location": "Remote", "jobUrl": "https://jobs.ashbyhq.com/acme/z",
                                    "publishedAt": "2026-11-29T00:00:00Z"}]})
    assert ab[0]["posted"] == "2026-11-29"


PAGE = """<html><head><script type="application/ld+json">
{"@context":"https://schema.org","@graph":[{"@type":"Organization","name":"Acme"},
 {"@type":"JobPosting","title":"Graduate Engineer Trainee","datePosted":"2026-12-01","validThrough":"2027-01-31",
  "identifier":{"@type":"PropertyValue","value":"GET-01"},
  "jobLocation":{"@type":"Place","address":{"addressLocality":"Noida","addressRegion":"UP","addressCountry":"IN"}}},
 {"@type":"JobPosting","title":"Old role","validThrough":"2025-01-01"}]}
</script></head><body>
<a href="/careers/job/123-analyst">Analyst</a><a href="https://other.com/job/1">x</a><a href="/about">About</a>
</body></html>"""


def test_jsonld_and_links():
    jobs = generic.parse_jobpostings(PAGE, "https://www.acme.co.in/careers", today=dt.date(2026, 12, 6))
    assert len(jobs) == 1  # expired one dropped
    assert jobs[0]["title"] == "Graduate Engineer Trainee" and jobs[0]["location"] == "Noida, UP, IN"
    assert generic.job_links(PAGE, "https://www.acme.co.in/careers") == ["https://www.acme.co.in/careers/job/123-analyst"]
    html = '<a href="https://acme.wd1.myworkdayjobs.com/en-US/Acme">Open roles</a>'
    assert generic.find_platform_link(html, "https://acme.com/careers").startswith("https://acme.wd1")


def test_discovery_pick():
    results = [{"link": "https://in.linkedin.com/company/acme/jobs"},
               {"link": "https://www.naukri.com/acme-jobs"},
               {"link": "https://www.acmesteel.com/about"},
               {"link": "https://www.acmesteel.com/careers"}]
    assert discover.pick(results, "Acme Steel") == "https://www.acmesteel.com/careers"
    assert discover.pick([{"link": "https://www.glassdoor.co.in/acme"}], "Acme") == ""
    assert discover.pick([{"link": "https://acme.wd3.myworkdayjobs.com/Ext"}], "Zeta") != ""


def test_merge_open_closed():
    prev = [{"id": "a", "rank": "1", "title": "A", "status": "open", "first_seen": "2026-12-01"},
            {"id": "b", "rank": "1", "title": "B", "status": "open", "first_seen": "2026-12-01"},
            {"id": "c", "rank": "2", "title": "C", "status": "open", "first_seen": "2026-12-01"},
            {"id": "d", "rank": "3", "title": "D", "status": "closed", "closed_on": "2026-10-01"}]
    fresh = {"1": [{"id": "a", "rank": "1", "title": "A"}, {"id": "n", "rank": "1", "title": "N"}]}
    out = {j["id"]: j for j in run.merge(prev, fresh, {"1"}, "2026-12-06")}
    assert out["a"]["status"] == "open" and out["a"]["first_seen"] == "2026-12-01"
    assert out["n"]["first_seen"] == "2026-12-06"
    assert out["b"]["status"] == "closed" and out["b"]["closed_on"] == "2026-12-06"
    assert out["c"]["status"] == "open"   # company 2 not scraped today -> unchanged
    assert "d" not in out                 # closed > 30 days ago -> dropped


def test_tcs_parser():
    from scraper import browser_sites
    payload = {"content": [{"id": "436503J", "title": "Transformation Lead", "location": "Bengaluru",
                            "minimumExperienceInYears": 6, "maximumExperienceInYears": 12,
                            "applyBy": "2026-12-06T23:59:59+05:30", "walkIn": False}], "totalPages": 1}
    j = browser_sites.parse_tcs(payload)[0]
    assert j["id"] == "tcs:436503J" and j["experience"] == "6-12 yrs" and j["apply_by"] == "2026-12-06"
    assert j["url"] == "https://ibegin.tcsapps.com/candidate/next/en-IN/jobs/436503J"
    assert browser_sites.match("https://ibegin.tcsapps.com/candidate/next/en-IN/jobs/search")
    assert browser_sites.match("https://www.tcs.com/careers") is None


def test_param_parser():
    from scraper import browser_sites
    data = {"data": {"Production": {"jobs": [{"id": "62594453", "title": "Civil Engineer", "slug": "civil-engineer-959",
             "created_at": "2026-11-18T07:27:56Z", "locations": ["Mehsana", "Manesar"], "min_exp": 24, "max_exp": 72,
             "added_by_email": "someone@example.com", "is_remote": False,
             "apply_url": "https://maruti.app.param.ai/jobs/civil-engineer-959"}]}}}
    j = browser_sites.parse_param(data, "https://maruti.app.param.ai")[0]
    assert j["experience"] == "2-6 yrs" and j["posted"] == "2026-11-18" and j["location"] == "Mehsana, Manesar"
    assert j["url"].endswith("/jobs/civil-engineer-959") and "someone" not in str(j)
    assert browser_sites.match("https://maruti.app.param.ai/jobs/").__name__ == "fetch_param"
    assert browser_sites.match("https://evil-app.param.ai.example.com/") is None
