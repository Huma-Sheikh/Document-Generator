"""
Job discovery + resume matching.

Pulls public job postings from free, ToS-friendly JSON APIs (no login, no scraping
of bot-protected sites), then scores each posting against YOUR master resume's skills
so the most relevant ones float to the top. Every job keeps its official posting URL —
you apply yourself; nothing here ever submits anything.

Sources (all free, public, no API key):
  - Remotive    https://remotive.com/api/remote-jobs   (remote tech/AI, well structured)
  - RemoteOK    https://remoteok.com/api                (remote tech, tag-based)
  - Arbeitnow   https://www.arbeitnow.com/api/job-board-api  (broader board; EU-heavy)
"""
import html
import json
import re
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field

_UA = "resume-engine/1.0"


@dataclass
class Job:
    title: str
    company: str
    location: str
    url: str                       # official posting link — you apply here
    description: str
    tags: list
    source: str
    score: int = 0
    matched_skills: list = field(default_factory=list)


def _get(url, timeout=60):
    req = urllib.request.Request(
        url, headers={"User-Agent": _UA, "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8", "replace"))


def _strip_html(s):
    s = re.sub(r"<[^>]+>", " ", s or "")
    return re.sub(r"\s+", " ", html.unescape(s)).strip()


# ---------- per-source fetchers (each returns list[Job]) ----------

def _from_remotive(query, limit):
    url = ("https://remotive.com/api/remote-jobs?search="
           f"{urllib.parse.quote(query)}&limit={limit}")
    data = _get(url)
    out = []
    for j in data.get("jobs", []):
        out.append(Job(
            title=j.get("title", ""),
            company=j.get("company_name", ""),
            location=j.get("candidate_required_location", "Remote"),
            url=j.get("url", ""),
            description=_strip_html(j.get("description", "")),
            tags=j.get("tags", []) or [],
            source="Remotive",
        ))
    return out


def _from_remoteok(query, limit):
    # RemoteOK's API is tag-based; the first element is a legal/meta notice.
    tag = urllib.parse.quote(query.split()[0].lower()) if query.strip() else ""
    url = f"https://remoteok.com/api?tags={tag}" if tag else "https://remoteok.com/api"
    data = _get(url)
    out = []
    for j in data:
        if not isinstance(j, dict) or not j.get("position"):
            continue
        out.append(Job(
            title=j.get("position", ""),
            company=j.get("company", ""),
            location=j.get("location") or "Remote",
            url=j.get("url", ""),
            description=_strip_html(j.get("description", "")),
            tags=j.get("tags", []) or [],
            source="RemoteOK",
        ))
        if len(out) >= limit:
            break
    return out


def _from_arbeitnow(query, limit):
    data = _get("https://www.arbeitnow.com/api/job-board-api")
    q = query.lower()
    out = []
    for j in data.get("data", []):
        hay = (j.get("title", "") + " " + j.get("description", "")
               + " " + " ".join(j.get("tags", []) or [])).lower()
        if q and q not in hay:          # client-side filter; this board has no search param
            continue
        out.append(Job(
            title=j.get("title", ""),
            company=j.get("company_name", ""),
            location=j.get("location", "") or ("Remote" if j.get("remote") else ""),
            url=j.get("url", ""),
            description=_strip_html(j.get("description", "")),
            tags=j.get("tags", []) or [],
            source="Arbeitnow",
        ))
        if len(out) >= limit:
            break
    return out


_SOURCES = {
    "remotive": _from_remotive,
    "remoteok": _from_remoteok,
    "arbeitnow": _from_arbeitnow,
}


def fetch_jobs(query, limit=25, sources=("remotive", "remoteok"), on_warn=None):
    """Fetch jobs from each source. A source that fails is skipped (not fatal),
    and `on_warn(msg)` is called so the caller can surface it."""
    jobs = []
    for name in sources:
        fn = _SOURCES.get(name)
        if not fn:
            continue
        try:
            jobs.extend(fn(query, limit))
        except (urllib.error.URLError, TimeoutError, ValueError, KeyError) as e:
            if on_warn:
                on_warn(f"source '{name}' skipped: {type(e).__name__}: {e}")
    return jobs


# ---------- matching ----------

def _skill_base(skill):
    """'RAG (Retrieval-Augmented Generation)' -> 'rag' for matching."""
    return skill.lower().split("(")[0].strip()


def score_job(job, skills):
    """Score a job by how many of YOUR skills it mentions, weighting title hits.
    Uses word-boundary matching so 'Git' doesn't match 'digital'."""
    text = (job.title + " " + job.description + " " + " ".join(job.tags)).lower()
    title = job.title.lower()
    matched, title_hits = [], 0
    for sk in skills:
        base = _skill_base(sk)
        if not base:
            continue
        if re.search(rf"\b{re.escape(base)}\b", text):
            matched.append(sk)
            if re.search(rf"\b{re.escape(base)}\b", title):
                title_hits += 1
    job.matched_skills = matched
    job.score = len(matched) + title_hits * 2     # title mentions count double
    return job.score


def rank_jobs(jobs, skills):
    """Score every job and return them sorted best-match first (ties: keep order)."""
    for j in jobs:
        score_job(j, skills)
    return sorted(jobs, key=lambda j: j.score, reverse=True)
