"""
Tailoring engine: takes your MASTER resume + a job description, asks the LLM to
re-prioritise and keyword-match ONLY the experience you already have (it must not
invent jobs, skills, or numbers), then renders a strictly ATS-parseable .docx.

ATS rules baked in (these are what parsers actually choke on):
  - single column, no tables / text boxes / columns for layout
  - no images, icons, or graphics
  - contact info in the body, NOT in the header/footer (parsers skip those)
  - standard section headings: Summary / Skills / Experience / Education
  - real bullet points (List Bullet style), standard font (Calibri/Arial)
  - .docx output (most ATS parse .docx more reliably than fancy PDFs)
"""
import json
import re

from docx import Document
from docx.shared import Pt, RGBColor
from docx.enum.text import WD_ALIGN_PARAGRAPH

SYSTEM = (
    "You are an expert resume editor. You tailor a candidate's EXISTING resume to a "
    "specific job. Hard rules: (1) NEVER invent employers, titles, dates, degrees, "
    "metrics, or skills the candidate does not have. (2) You may rephrase, reorder, "
    "and surface relevant existing content, and mirror the job's terminology where it "
    "genuinely matches the candidate. (3) Keep it truthful and ATS-keyword-aware. "
    "Return ONLY valid JSON, no markdown, no commentary."
)

PROMPT = """MASTER RESUME (JSON):
{master}

JOB DESCRIPTION:
{jd}

Produce tailored content as JSON with EXACTLY this shape:
{{
  "summary": "2-3 sentence professional summary tuned to this job, truthful to the master resume",
  "skills": ["ordered list, most job-relevant first, only skills present in the master resume"],
  "experience": [
    {{
      "company": "<copied verbatim from master>",
      "title": "<copied verbatim from master>",
      "dates": "<copied verbatim from master>",
      "bullets": ["rewritten achievement bullets emphasising what this job wants; do not fabricate"]
    }}
  ],
  "projects": [
    {{
      "name": "<copied verbatim from master>",
      "stack": "<copied verbatim from master>",
      "dates": "<copied verbatim from master>",
      "bullets": ["rewritten to emphasise relevance to this job; do not fabricate"]
    }}
  ],
  "matched_keywords": ["job keywords you were able to legitimately reflect"]
}}
Keep every employer/title/date from the master resume. For "projects", include ONLY the
most job-relevant projects from the master (up to 5), most relevant first; copy each
project's name/stack/dates verbatim and never invent a project. If the master has no
projects, return an empty list. Output JSON only."""


def _extract_json(text: str) -> dict:
    text = text.strip()
    text = re.sub(r"^```(?:json)?|```$", "", text, flags=re.MULTILINE).strip()
    start, end = text.find("{"), text.rfind("}")
    if start == -1 or end == -1:
        raise ValueError("LLM did not return JSON:\n" + text[:500])
    return json.loads(text[start:end + 1])


def tailor(master: dict, job_description: str, backend) -> dict:
    prompt = PROMPT.format(master=json.dumps(master, ensure_ascii=False),
                           jd=job_description.strip())
    raw = backend.complete(prompt, SYSTEM)
    return _extract_json(raw)


# ---------- ATS-friendly docx rendering ----------

def _heading(doc, text):
    p = doc.add_paragraph()
    run = p.add_run(text.upper())
    run.bold = True
    run.font.size = Pt(12)
    run.font.color.rgb = RGBColor(0x1a, 0x1a, 0x1a)
    p.space_before = Pt(10)
    p.space_after = Pt(2)
    # thin rule under the heading via bottom border (ATS-safe: it's a paragraph border)
    pPr = p._p.get_or_add_pPr()
    from docx.oxml.ns import qn
    from docx.oxml import OxmlElement
    pbdr = OxmlElement("w:pBdr")
    bottom = OxmlElement("w:bottom")
    bottom.set(qn("w:val"), "single")
    bottom.set(qn("w:sz"), "6")
    bottom.set(qn("w:space"), "1")
    bottom.set(qn("w:color"), "999999")
    pbdr.append(bottom)
    pPr.append(pbdr)
    return p


def build_docx(contact: dict, tailored: dict, education: list, out_path: str):
    doc = Document()

    # Base font (standard, ATS-safe)
    style = doc.styles["Normal"]
    style.font.name = "Calibri"
    style.font.size = Pt(10.5)

    for s in doc.sections:
        s.top_margin = s.bottom_margin = Pt(36)   # 0.5"
        s.left_margin = s.right_margin = Pt(54)   # 0.75"

    # --- Name + contact IN THE BODY (never in header/footer) ---
    name = doc.add_paragraph()
    name.alignment = WD_ALIGN_PARAGRAPH.CENTER
    r = name.add_run(contact.get("name", ""))
    r.bold = True
    r.font.size = Pt(18)

    line = " | ".join(filter(None, [
        contact.get("location"), contact.get("phone"),
        contact.get("email"), contact.get("linkedin"), contact.get("website"),
    ]))
    c = doc.add_paragraph()
    c.alignment = WD_ALIGN_PARAGRAPH.CENTER
    c.add_run(line).font.size = Pt(9.5)

    # --- Summary ---
    if tailored.get("summary"):
        _heading(doc, "Summary")
        doc.add_paragraph(tailored["summary"])

    # --- Skills (comma list parses cleanly in ATS) ---
    if tailored.get("skills"):
        _heading(doc, "Skills")
        doc.add_paragraph(", ".join(tailored["skills"]))

    # --- Experience ---
    if tailored.get("experience"):
        _heading(doc, "Experience")
        for job in tailored["experience"]:
            head = doc.add_paragraph()
            tr = head.add_run(f"{job.get('title','')}, {job.get('company','')}")
            tr.bold = True
            tr.font.size = Pt(10.5)
            if job.get("dates"):
                dr = head.add_run(f"   ({job['dates']})")
                dr.italic = True
                dr.font.size = Pt(9.5)
            for b in job.get("bullets", []):
                doc.add_paragraph(b, style="List Bullet")

    # --- Projects (most job-relevant first, selected by the tailoring step) ---
    if tailored.get("projects"):
        _heading(doc, "Projects")
        for proj in tailored["projects"]:
            head = doc.add_paragraph()
            nr = head.add_run(proj.get("name", ""))
            nr.bold = True
            nr.font.size = Pt(10.5)
            meta = "  |  ".join(filter(None, [proj.get("stack"), proj.get("dates")]))
            if meta:
                mr = head.add_run(f"   ({meta})")
                mr.italic = True
                mr.font.size = Pt(9.5)
            for b in proj.get("bullets", []):
                doc.add_paragraph(b, style="List Bullet")

    # --- Education ---
    if education:
        _heading(doc, "Education")
        for ed in education:
            p = doc.add_paragraph()
            er = p.add_run(ed.get("degree", ""))
            er.bold = True
            tail = " | ".join(filter(None, [ed.get("institution"), ed.get("year")]))
            if tail:
                p.add_run(f" — {tail}").font.size = Pt(10)

    doc.save(out_path)
    return out_path
