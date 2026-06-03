#!/usr/bin/env python3
"""
Find jobs, match them to your resume, tailor a resume per match, and hand you the
OFFICIAL apply link for each. It never logs in or submits — you apply yourself.

Usage:
  python find_jobs.py --query "AI engineer"
  python find_jobs.py --query "python automation" --limit 40 --top 8
  python find_jobs.py --query "LangGraph RAG" --sources remotive,remoteok,arbeitnow
  python find_jobs.py --query "AI engineer" --no-tailor      # just list matches, no LLM calls

Output:
  - applications/<company>_<title>.docx   (a tailored resume per top match)
  - applications/job_matches.md            (ranked report with official apply links)
"""
import argparse
import os
import re
import sys

from backends import get_backend
from jobs import fetch_jobs, rank_jobs
from main import load_config, load_dotenv
from tailor import build_docx, tailor


def _slug(s, n=40):
    s = re.sub(r"[^a-zA-Z0-9]+", "_", s).strip("_").lower()
    return (s[:n] or "job").rstrip("_")


def main():
    ap = argparse.ArgumentParser(description="Find + match + tailor jobs (you apply).")
    ap.add_argument("--query", required=True, help="search terms, e.g. 'AI engineer'")
    ap.add_argument("--limit", type=int, default=25, help="max jobs to pull per source")
    ap.add_argument("--top", type=int, default=5, help="how many top matches to tailor")
    ap.add_argument("--sources", default="remotive,remoteok",
                    help="comma list: remotive,remoteok,arbeitnow")
    ap.add_argument("--out", default="applications", help="output folder")
    ap.add_argument("--config", default="config.yaml")
    ap.add_argument("--no-tailor", action="store_true",
                    help="only list matches; skip resume generation (no LLM calls)")
    args = ap.parse_args()

    load_dotenv()
    cfg = load_config(args.config)
    master = cfg["master_resume"]
    skills = master.get("skills", [])

    print(f"[*] Searching {args.sources} for: {args.query!r} ...")
    jobs = fetch_jobs(args.query, args.limit,
                      sources=tuple(s.strip() for s in args.sources.split(",") if s.strip()),
                      on_warn=lambda m: print(f"    ! {m}"))
    if not jobs:
        sys.exit("[!] No jobs returned. Try a broader --query or add --sources arbeitnow.")

    # Dedupe by official URL, then rank by how well each matches your skills.
    seen, unique = set(), []
    for j in jobs:
        if j.url and j.url not in seen:
            seen.add(j.url)
            unique.append(j)
    ranked = rank_jobs(unique, skills)
    print(f"[+] {len(ranked)} unique jobs found. Top matches:\n")

    os.makedirs(args.out, exist_ok=True)
    backend = None if args.no_tailor else get_backend(cfg["llm"])

    report = ["# Job matches for your resume\n",
              f"_Query: `{args.query}` — {len(ranked)} jobs, showing top {args.top}._\n",
              "> You apply via the official links below. Nothing was submitted automatically.\n"]

    top = ranked[: args.top]
    for i, j in enumerate(top, 1):
        pct = f"{j.score}" if j.score else "0"
        matched = ", ".join(j.matched_skills[:12]) or "(no direct skill overlap)"
        print(f"  {i}. [{j.source}] {j.title} @ {j.company or 'N/A'}")
        print(f"     location : {j.location or 'N/A'}")
        print(f"     match    : score {pct} - {matched}")
        print(f"     APPLY    : {j.url}")

        resume_path = ""
        if backend is not None:
            try:
                tailored = tailor(master, f"{j.title}\n{j.company}\n\n{j.description}", backend)
                fname = f"{_slug(j.company)}_{_slug(j.title)}.docx"
                resume_path = os.path.join(args.out, fname)
                build_docx(master["contact"], tailored, master.get("education", []), resume_path)
                print(f"     resume   : {resume_path}")
            except Exception as e:                       # one bad job shouldn't kill the run
                print(f"     resume   : (tailoring failed: {type(e).__name__}: {e})")
        print()

        report.append(f"\n## {i}. {j.title}")
        report.append(f"- **Company:** {j.company or 'N/A'}")
        report.append(f"- **Location:** {j.location or 'N/A'}  ·  **Source:** {j.source}")
        report.append(f"- **Match score:** {pct}  ·  **Matched skills:** {matched}")
        report.append(f"- **Apply (official link):** {j.url}")
        if resume_path:
            report.append(f"- **Tailored resume:** `{resume_path}`")

    report_path = os.path.join(args.out, "job_matches.md")
    with open(report_path, "w", encoding="utf-8") as f:
        f.write("\n".join(report) + "\n")

    # Loud, unmistakable summary so it's obvious what was produced and where.
    print("\n" + "=" * 60)
    print(f"DONE. {len(top)} job(s) matched. Open these:")
    print("=" * 60)
    print(f"  Report (all apply links): {os.path.abspath(report_path)}")
    for i, j in enumerate(top, 1):
        print(f"  {i}. APPLY: {j.url}")
    if backend is None:
        print("\n[i] Ran with --no-tailor (no resumes generated). Drop it to tailor per job.")
    else:
        print("\n  Tailored resumes are in:", os.path.abspath(args.out))


if __name__ == "__main__":
    main()
