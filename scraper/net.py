"""Polite HTTP: one shared session, robots.txt checks, per-host delay, retries."""
import os
import threading
import time
import urllib.robotparser
from urllib.parse import urlparse

import requests

CONTACT = os.environ.get("BOT_CONTACT", "jobs-portal-bot")
USER_AGENT = f"CareersAggregatorBot/1.0 (+{CONTACT})"
PER_HOST_DELAY = float(os.environ.get("PER_HOST_DELAY", "1.5"))  # seconds between hits to one host
TIMEOUT = 25

_session = requests.Session()
_session.headers.update({"User-Agent": USER_AGENT, "Accept-Language": "en-IN,en;q=0.8"})
_robots: dict = {}
_last_hit: dict = {}
_lock = threading.Lock()


def _host(url: str) -> str:
    return urlparse(url).netloc.lower()


def allowed(url: str) -> bool:
    """True unless the site's robots.txt disallows this URL for us."""
    p = urlparse(url)
    base = f"{p.scheme}://{p.netloc}"
    with _lock:
        rp = _robots.get(base)
    if rp is None:
        rp = urllib.robotparser.RobotFileParser()
        try:
            r = _session.get(base + "/robots.txt", timeout=10)
            if r.status_code >= 400:
                rp.parse([])  # no robots.txt -> everything allowed
            else:
                rp.parse(r.text.splitlines())
        except requests.RequestException:
            rp.parse([])
        with _lock:
            _robots[base] = rp
    return rp.can_fetch(USER_AGENT, url)


def _wait_turn(url: str) -> None:
    h = _host(url)
    while True:
        with _lock:
            now = time.monotonic()
            nxt = _last_hit.get(h, 0) + PER_HOST_DELAY
            if now >= nxt:
                _last_hit[h] = now
                return
        time.sleep(nxt - now)


def request(method: str, url: str, check_robots: bool = True, **kw) -> requests.Response:
    """GET/POST with robots check, per-host spacing and 2 retries on 429/5xx."""
    if check_robots and not allowed(url):
        raise PermissionError(f"robots.txt disallows {url}")
    kw.setdefault("timeout", TIMEOUT)
    last = None
    for attempt in range(3):
        _wait_turn(url)
        try:
            r = _session.request(method, url, **kw)
        except requests.RequestException as e:
            last = e
            time.sleep(3 * (attempt + 1))
            continue
        if r.status_code in (429, 500, 502, 503, 504):
            last = requests.HTTPError(f"{r.status_code} for {url}")
            time.sleep(int(r.headers.get("Retry-After", 5 * (attempt + 1))) if str(r.headers.get("Retry-After", "")).isdigit() else 5 * (attempt + 1))
            continue
        r.raise_for_status()
        return r
    raise last  # type: ignore[misc]


def get(url: str, **kw) -> requests.Response:
    return request("GET", url, **kw)


def post(url: str, **kw) -> requests.Response:
    return request("POST", url, **kw)
