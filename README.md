# Free AI Resume-Tailoring Engine

Generates a **tailored, ATS-friendly `.docx`** for each job, using a **free** LLM backend.
This is component #1 of a job-application pipeline. It is the piece that is reliably free,
never breaks, and does the most for your callback rate.

## Why this design

A single bot that auto-submits to "every platform" is not realistic: LinkedIn, Indeed, and
company ATS systems (Workday, Greenhouse, Lever, iCIMS, Taleo) are all different forms with
captchas, account creation, and bot detection. And running it from a free cloud server uses a
*datacenter IP*, which those sites flag fast — raising your ban risk, not lowering it.

So this pipeline does the boring 80% automatically and keeps the risky click human:

```
[1] master resume (config.yaml)        <- you write once, truthfully
        |
[2] job description (file or text)
        |
   tailor.py  --(free LLM)-->  re-prioritised, keyword-matched content
        |                      (never invents jobs/skills/numbers)
        v
[3] ATS-friendly .docx  ->  per-job, ready to attach
        |
[4] (later) job scraper feeds JDs in; you review + one-click submit
```

## Quick start

```bash
pip install -r requirements.txt
cp config.example.yaml config.yaml      # fill in your REAL resume
# Put your free key in a .env file (auto-loaded) or export it:
#   GROQ_API_KEY=...    (free: https://console.groq.com/keys)
#   GEMINI_API_KEY=...  (free: https://aistudio.google.com/apikey)

# A) Tailor for ONE job you already have:
python main.py --jd job.txt --out applications/acme_backend.docx

# B) FIND jobs, match them to your resume, tailor one per match, get apply links:
python find_jobs.py --query "AI automation engineer" --top 5
#   -> applications/<company>_<title>.docx   (a tailored resume per match)
#   -> applications/job_matches.md            (ranked list with OFFICIAL apply links)
# You review the links and apply yourself — nothing is ever auto-submitted.
```

## Free AI backends (pick in config.yaml)

| provider | cost | notes |
|----------|------|-------|
| `gemini` | free tier | recommended — generous, fast, free key from Google AI Studio |
| `groq`   | free tier | very fast, generous; OpenAI-compatible |
| `hf`     | free tier | Hugging Face — free tier is tiny (~a few calls); testing only |
| `ollama` | $0 forever | runs a local model; needs a decent machine; CPU works but slow |

For 50–70 resumes/day, use **gemini** or **groq**. HF's free serverless tier is far too small.

## ATS rules this enforces

- single column, **no tables / text boxes / columns** for layout
- **no images or graphics**
- contact info **in the body**, never in header/footer (ATS skips those)
- standard headings: Summary / Skills / Experience / Education
- real bullet points, standard font (Calibri), `.docx` output
- the LLM is hard-instructed to **only rephrase/reorder existing content** — it must not
  fabricate employers, dates, degrees, metrics, or skills. (Lying on a resume backfires.)

## Roadmap (the rest of the pipeline)

These are buildable and free, in rough order of effort/risk:

1. **Job scraper** — pull postings matching your criteria from public listings / RSS / boards
   that allow it. Feeds JDs into this engine automatically.
2. **Application queue + dashboard** — for each job: tailored resume + pre-filled answers,
   shown for one-click review/submit. This is the sweet spot: high volume, low ban risk.
3. **Safe auto-submit subset** — only for forms that tolerate it (LinkedIn Easy Apply,
   Greenhouse, Lever), run from *your own machine* (residential IP), at human-like pace,
   with strict daily caps. Treat platform ToS and ban risk as real.
4. **Scheduling** — a daily `cron` job on your own always-on machine, or a `systemd` timer.
   (Avoid 24/7 hammering; spread submissions and cap them.)

## Honest limits

- Full hands-off "apply everywhere while I sleep" is a myth sold on social media; what
  survives is *semi-automation* + *targeting*.
- 5–10 well-tailored applications beat 70 sprayed generic ones for callbacks.
- Respect each platform's Terms of Service; automated submission can get accounts banned.
