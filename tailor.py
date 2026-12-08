"""Tailor master_resume.yaml to one job description WITHOUT adding anything untrue.
Usage: python tailor.py --key "greenhouse:oscar:12345"   (or --jd job.txt --name Acme_PM)
Needs ANTHROPIC_API_KEY. Model override: TAILOR_MODEL env var."""
import argparse, json, os, pathlib, re, yaml
ROOT = pathlib.Path(__file__).parent
MASTER = yaml.safe_load((ROOT / "master_resume.yaml").read_text())
MODEL = os.environ.get("TAILOR_MODEL", "claude-sonnet-5-5")
SRC = {b["id"]: b["text"] for e in MASTER["experience"] for b in e["bullets"]}

# Tools/methods that must never appear unless they are in the master resume.
WATCH = ["sql","python","salesforce","looker","mixpanel","snowflake","kubernetes","scrum","safe","kanban","okr","tableau",
 "power bi","segment","heap","optimizely","launchdarkly","zendesk","asana","notion","linear","github","aws","azure","gcp",
 "hipaa","fda","soc 2","epic","cerner","fhir","hl7","mba","pmp","six sigma","stripe","react","swift","android"]

def jload(txt):
    return json.loads(re.sub(r"^```(?:json)?|```$", "", txt.strip(), flags=re.M).strip())

def call(client, system, user):
    r = client.messages.create(model=MODEL, max_tokens=4000, system=system,
                               messages=[{"role": "user", "content": user}])
    return jload("".join(b.text for b in r.content if b.type == "text"))

TAILOR_SYS = """You tailor a resume to a job description. You are NOT allowed to add anything untrue.
HARD RULES:
- Use only facts in SOURCE. You may reword, reorder, merge, shorten, or omit bullets, and borrow the job's vocabulary ONLY where it is a true synonym of what the source already says.
- Never add or change numbers, tools, technologies, employers, titles, dates, team sizes, scope, seniority, ownership, or outcomes.
- Never imply experience the source doesn't show. If the job requires something the source lacks, put it in "gaps" instead.
- Every output bullet must list the source bullet ids it draws from.
- competencies/tools must be exact items from SOURCE lists (a reordered subset).
- Lead each role with its most job-relevant bullets. Keep every role. Keep 2-6 bullets per role.
Return ONLY JSON: {"experience":[{"id":"<role id>","bullets":[{"text":"...","source_ids":["..."]}]}],
"competencies":["..."],"tools":["..."],"gaps":[{"requirement":"...","note":"honest note on what is/isn't supported"}],"fit_summary":"2 sentences"}"""

AUDIT_SYS = """You are a strict resume fact-checker. For each REWRITTEN bullet, compare it to its SOURCE bullet(s).
Mark "unsupported" if the rewrite adds or strengthens ANY claim: new number, tool, outcome, scope, seniority, ownership, team size, or implied skill not in the source. Reordering, tightening, and true synonyms are OK.
Return ONLY JSON: [{"i": <index>, "verdict": "ok"|"unsupported", "reason": "..."}]"""

def nums(t): return set(re.findall(r"\d[\d,\.]*%?", t))

def mechanical_check(b):
    """Returns an error string or None for one rewritten bullet."""
    ids = b.get("source_ids") or []
    if not ids or any(i not in SRC for i in ids): return "missing/unknown source id"
    src = " ".join(SRC[i] for i in ids).lower()
    if not nums(b["text"]) <= nums(src): return f"new number(s): {sorted(nums(b['text']) - nums(src))}"
    new = [w for w in WATCH if re.search(rf"\b{re.escape(w)}\b", b["text"].lower()) and not re.search(rf"\b{re.escape(w)}\b", src)]
    return f"term not in source: {new}" if new else None

def build(model_out, client):
    by_id = {e["id"]: e for e in MASTER["experience"]}
    items, report = [], []
    for e in model_out["experience"]:
        if e["id"] in by_id:
            for b in e["bullets"]: items.append((e["id"], b))
    audit = {}
    if items:
        payload = [{"i": n, "rewritten": b["text"], "source": [SRC.get(i, "") for i in b.get("source_ids", [])]} for n, (_, b) in enumerate(items)]
        audit = {a["i"]: a for a in call(client, AUDIT_SYS, json.dumps(payload))}
    good, k = {}, 0
    for n, (rid, b) in enumerate(items):
        err = mechanical_check(b)
        a = audit.get(n, {"verdict": "unsupported", "reason": "not audited"})
        if not err and a["verdict"] != "ok": err = "auditor: " + a.get("reason", "")
        if err:
            ids = [i for i in b.get("source_ids", []) if i in SRC]
            report.append(f"REVERTED to original wording ({err}): {b['text'][:90]}...")
            if not ids: continue
            b = {"text": SRC[ids[0]], "source_ids": ids[:1]}
        good.setdefault(rid, []).append(b)
    comp = [c for c in model_out.get("competencies", []) if c in MASTER["competencies"]] or MASTER["competencies"]
    tools = [t for t in model_out.get("tools", []) if t in MASTER["tools"]] or MASTER["tools"]
    return good, comp, tools, report

def render_docx(good, comp, tools, path):
    from docx import Document
    from docx.shared import Pt, Inches
    d = Document()
    for s in d.sections: s.left_margin = s.right_margin = Inches(0.8); s.top_margin = s.bottom_margin = Inches(0.7)
    d.styles["Normal"].font.name = "Calibri"; d.styles["Normal"].font.size = Pt(10.5)
    c = MASTER["contact"]
    d.add_heading(c["name"].upper(), 0)
    d.add_paragraph(MASTER["headline"])
    d.add_paragraph(f'{c["phone"]}  |  {c["email"]}  |  {c["location"]}')
    d.add_heading("Professional Experience", 1)
    for e in MASTER["experience"]:
        bl = good.get(e["id"]) or [{"text": b["text"]} for b in e["bullets"]]
        p = d.add_paragraph(); r = p.add_run(f'{e["title"]} | {e["org"]} | {e["dates"]}'); r.bold = True
        for b in bl: d.add_paragraph(b["text"], style="List Bullet")
    d.add_heading("Core Competencies", 1); d.add_paragraph(" • ".join(comp))
    d.add_heading("Tools & Platforms", 1); d.add_paragraph(" • ".join(tools))
    d.add_heading("Education & Credentials", 1)
    for x in MASTER["education"]: d.add_paragraph(x)
    d.save(path)

def main():
    ap = argparse.ArgumentParser(); ap.add_argument("--key"); ap.add_argument("--jd"); ap.add_argument("--name")
    a = ap.parse_args()
    if a.jd: jd, name = pathlib.Path(a.jd).read_text(), a.name or pathlib.Path(a.jd).stem
    else:
        jobs = json.loads((ROOT / "docs/jobs.json").read_text())["jobs"]
        m = [j for j in jobs if a.key.lower() in (j["key"] + j["title"] + j["company"]).lower()]
        if len(m) != 1: raise SystemExit(f"{len(m)} jobs match; use a more specific --key:\n" + "\n".join(j["key"] for j in m[:10]))
        j = m[0]; name = re.sub(r"\W+", "_", f'{j["company"]}_{j["title"]}')[:60]
        jd = f'{j["title"]} at {j["company"]}\n' + json.loads((ROOT / "data/descriptions.json").read_text()).get(j["key"], j["description"])
    import anthropic
    client = anthropic.Anthropic()
    out = call(client, TAILOR_SYS, "SOURCE:\n" + json.dumps(MASTER) + "\n\nJOB DESCRIPTION:\n" + jd[:8000])
    good, comp, tools, report = build(out, client)
    (ROOT / "output").mkdir(exist_ok=True)
    render_docx(good, comp, tools, ROOT / f"output/{name}.docx")
    lines = [f"# Tailoring report: {name}", "", out.get("fit_summary", ""), "", "## Gaps (NOT on your resume; don't claim these)"]
    lines += [f'- **{g["requirement"]}**: {g["note"]}' for g in out.get("gaps", [])] or ["- none flagged"]
    lines += ["", "## Safety reverts"] + (["- " + r for r in report] or ["- none; every bullet passed the number, term, and audit checks"])
    (ROOT / f"output/{name}.report.md").write_text("\n".join(lines))
    print("\n".join(lines)); print(f"\nWrote output/{name}.docx. Read it once before sending.")

if __name__ == "__main__":
    main()
