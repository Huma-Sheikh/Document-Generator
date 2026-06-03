#!/usr/bin/env python3
"""
Tailor your master resume to a job and output an ATS-friendly .docx.

Usage:
  python main.py --jd job.txt                       # JD from a file
  python main.py --jd "paste the whole job text"    # JD inline
  python main.py --jd job.txt --out applications/acme_backend.docx

Config lives in config.yaml (copy from config.example.yaml).
"""
import argparse
import os
import sys
import yaml

from backends import get_backend
from tailor import tailor, build_docx


def load_dotenv(path=".env"):
    """Minimal .env loader (no extra dependency): KEY=VALUE per line, '#' comments.
    Only sets vars that aren't already in the real environment, so a shell-exported
    value still wins."""
    if not os.path.exists(path):
        return
    with open(path, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, _, val = line.partition("=")
            key, val = key.strip(), val.strip().strip('"').strip("'")
            os.environ.setdefault(key, val)


def load_config(path="config.yaml"):
    if not os.path.exists(path):
        sys.exit(f"Missing {path}. Copy config.example.yaml -> config.yaml and fill it in.")
    with open(path, "r", encoding="utf-8") as f:
        return yaml.safe_load(f)


def read_jd(arg: str) -> str:
    if os.path.exists(arg):
        with open(arg, "r", encoding="utf-8") as f:
            return f.read()
    return arg  # treat as inline text


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--jd", required=True, help="job description file path OR inline text")
    ap.add_argument("--out", default=None, help="output .docx path")
    ap.add_argument("--config", default="config.yaml")
    args = ap.parse_args()

    load_dotenv()  # pick up keys from .env if present
    cfg = load_config(args.config)
    jd = read_jd(args.jd)

    backend = get_backend(cfg["llm"])
    master = cfg["master_resume"]

    print(f"[*] Tailoring with provider={cfg['llm'].get('provider')} ...")
    tailored = tailor(master, jd, backend)

    out = args.out or "tailored_resume.docx"
    os.makedirs(os.path.dirname(out) or ".", exist_ok=True)
    build_docx(master["contact"], tailored, master.get("education", []), out)

    print(f"[+] Wrote {out}")
    if tailored.get("matched_keywords"):
        print("[i] Keywords reflected:", ", ".join(tailored["matched_keywords"]))


if __name__ == "__main__":
    main()
