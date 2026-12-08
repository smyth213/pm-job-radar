"""Pulls PM jobs from public job-board APIs, scores them against your profile,
and writes docs/jobs.json for the dashboard."""
import datetime as dt, html, json, pathlib, re, requests, yaml

ROOT = pathlib.Path(__file__).parent
CFG = yaml.safe_load((ROOT / "config.yaml").read_text())
OUT = ROOT / "docs" / "jobs.json"
FAILED = []
UA = {"User-Agent": "Mozilla/5.0 (personal job radar)"}
TODAY = dt.date.today().isoformat()

def get(url):
    try:
        r = requests.get(url, headers=UA, timeout=25)
        r.raise_for_status()
        return r.json()
    except Exception as e:
        print("skip", url, "->", str(e)[:80])
        FAILED.append(url.split("//")[1].split("?")[0][:70])

def clean(t):
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html.unescape(t or ""))).strip()

def job(source, company, id_, title, loc, url, desc, posted=""):
    return dict(key=f"{source}:{company}:{id_}", source=source, company=company, title=title.strip(),
                location=(loc or "").strip(), url=url, description=clean(desc)[:6000], posted=posted)

def greenhouse(slug):
    d = get(f"https://boards-api.greenhouse.io/v1/boards/{slug}/jobs?content=true") or {}
    for j in d.get("jobs", []):
        yield job("greenhouse", slug, j["id"], j["title"], j.get("location", {}).get("name"),
                  j["absolute_url"], j.get("content"), (j.get("updated_at") or "")[:10])

def lever(slug):
    for j in get(f"https://api.lever.co/v0/postings/{slug}?mode=json") or []:
        loc = (j.get("categories") or {}).get("location", "")
        if j.get("workplaceType") == "remote": loc += " Remote"
        yield job("lever", slug, j["id"], j["text"], loc, j["hostedUrl"], j.get("descriptionPlain"))

def ashby(slug):
    d = get(f"https://api.ashbyhq.com/posting-api/job-board/{slug}") or {}
    for j in d.get("jobs", []):
        loc = (j.get("location") or "") + (" Remote" if j.get("isRemote") else "")
        yield job("ashby", slug, j["id"], j["title"], loc, j["jobUrl"],
                  j.get("descriptionPlain"), (j.get("publishedAt") or "")[:10])

def remotive():
    d = get("https://remotive.com/api/remote-jobs?category=product&limit=200") or {}
    for j in d.get("jobs", []):
        yield job("remotive", j["company_name"], j["id"], j["title"],
                  "Remote " + (j.get("candidate_required_location") or ""), j["url"],
                  j.get("description"), (j.get("publication_date") or "")[:10])

PM = re.compile(r"product (manager|owner|lead)|\bpm\b", re.I)
NOT_PM = re.compile(r"marketing|designer|engineer|analyst|data scientist|sales", re.I)
NON_US = re.compile(r"\b(emea|europe|uk|united kingdom|india|latam|apac|canada only|germany|france|brazil|australia)\b", re.I)

def location_fit(j):
    loc, low = j["location"].lower(), (j["location"] + " " + j["description"][:1500]).lower()
    local = any(re.search(rf"\b{re.escape(w)}\b", loc) for w in CFG["location"]["hybrid_ok"])
    remote = "remote" in low
    if local: return 15, "Local/hybrid (Philly area)"
    if remote and not NON_US.search(j["location"]): return 13, "Remote"
    return 0, None

def score(j):
    text = (j["title"] + " " + j["description"]).lower()
    title = j["title"].lower()
    why, flags = [], []
    # Title / level (25)
    pts = 15
    if any(s in title for s in CFG["seniority"]["too_senior"]):
        pts, _ = 3, flags.append("Senior-level title")
    elif any(t in title for t in CFG["seniority"]["target"]):
        pts = 25; why.append("Title matches your level")
    # Skills (35)
    sk = CFG["skills"]
    hit = {k: w for k, w in sk.items() if k in text}
    sk_pts = min(1, sum(hit.values()) / (0.35 * sum(sk.values()))) * 35
    if hit: why.append("Skills: " + ", ".join(sorted(hit, key=hit.get, reverse=True)[:5]))
    # Domain (25)
    best = []
    for name, d in CFG["domains"].items():
        n = sum(1 for w in d["words"] if w in text)
        if n: best.append((d["weight"], name))
    best.sort(reverse=True)
    dom = (best[0][0] + (3 if len(best) > 1 else 0)) if best else 0
    dom = min(dom, 25)
    if best: why.append("Domain: " + ", ".join(n for _, n in best[:3]))
    # Location (15)
    lp, lw = location_fit(j)
    if lw: why.append(lw)
    total = pts + sk_pts + dom + lp
    # Experience penalty
    yrs = [int(m) for m in re.findall(r"(\d{1,2})\+?\s*(?:years|yrs)", text)]
    if yrs and max(yrs) > CFG["seniority"]["max_years_ok"]:
        total -= 12 if max(yrs) < 8 else 25
        flags.append(f"Asks {max(yrs)}+ yrs")
    return max(0, min(99, round(total))), why, flags, lp > 0

def write_dashboard(payload):
    """Standalone dashboard.html with the data embedded, so it opens by double-click (no server needed)."""
    t = (ROOT / "docs" / "index.html").read_text()
    data = json.dumps(payload).replace("</", "<\\/")
    (ROOT / "dashboard.html").write_text(t.replace('fetch("jobs.json").then(r=>r.json())', "Promise.resolve(" + data + ")"))

def main():
    prev = {}
    if OUT.exists():
        prev = {j["key"]: j for j in json.loads(OUT.read_text()).get("jobs", [])}
    raw = []
    for slug in CFG["companies"]["greenhouse"]: raw += list(greenhouse(slug))
    for slug in CFG["companies"]["lever"]: raw += list(lever(slug))
    for slug in CFG["companies"]["ashby"]: raw += list(ashby(slug))
    raw += list(remotive())
    jobs, seen, full = [], set(), {}
    for j in raw:
        if j["key"] in seen or not PM.search(j["title"]) or NOT_PM.search(j["title"]): continue
        seen.add(j["key"])
        s, why, flags, ok = score(j)
        if not ok: continue
        j.update(score=s, why=why, flags=flags, first_seen=prev.get(j["key"], {}).get("first_seen", TODAY))
        full[j["key"]] = j["description"]
        j["description"] = j["description"][:400]  # keep file small
        jobs.append(j)
    jobs.sort(key=lambda x: -x["score"])
    (ROOT / "data").mkdir(exist_ok=True)
    (ROOT / "data" / "descriptions.json").write_text(json.dumps(full))
    payload = {"updated": TODAY, "count": len(jobs), "failed": FAILED, "jobs": jobs}
    OUT.write_text(json.dumps(payload, indent=1))
    write_dashboard(payload)
    print(f"{len(raw)} fetched, {len(jobs)} kept")

if __name__ == "__main__":
    main()
