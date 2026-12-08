"""Pulls PM jobs from public job-board APIs, scores them against your profile,
and writes docs/jobs.json for the dashboard."""
import datetime as dt, html, json, os, pathlib, re, requests, yaml
from urllib.parse import urlencode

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
        print("skip", url.split("?")[0], "->", str(e)[:80])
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

def remoteok():
    for j in (get("https://remoteok.com/api") or [])[1:]:
        if j.get("position"):
            yield job("remoteok", j.get("company", ""), j["id"], j["position"], "Remote " + (j.get("location") or ""),
                      j.get("url", ""), j.get("description"), (j.get("date") or "")[:10])

def weworkremotely():
    import xml.etree.ElementTree as ET
    u = "https://weworkremotely.com/categories/remote-product-jobs.rss"
    try:
        r = requests.get(u, headers=UA, timeout=25); r.raise_for_status()
        for it in ET.fromstring(r.content).iter("item"):
            co, _, title = (it.findtext("title") or "").partition(": ")
            yield job("wwr", co, it.findtext("guid") or title, title, "Remote " + (it.findtext("region") or ""),
                      it.findtext("link") or "", it.findtext("description"), "")
    except Exception as e:
        print("skip", u, "->", str(e)[:80]); FAILED.append(u.split("//")[1][:70])

def google_jobs():
    """Google for Jobs (which collects LinkedIn, Indeed, Glassdoor, ZipRecruiter...) via SerpApi.
    Needs SERPAPI_KEY. Free plan = 250 searches/month; each page = 1 search (~10 jobs)."""
    key = os.environ.get("SERPAPI_KEY")
    if not key: return
    for q in CFG.get("google_queries", []):
        token = None
        for _ in range(q.get("pages", 1)):
            params = {"engine": "google_jobs", "q": q["q"], "hl": "en", "api_key": key,
                      "location": q.get("location", "United States")}
            if q.get("remote"): params["ltype"] = 1
            if token: params["next_page_token"] = token
            d = get("https://serpapi.com/search.json?" + urlencode(params)) or {}
            for j in d.get("jobs_results", []):
                ext, loc = j.get("detected_extensions") or {}, j.get("location", "")
                if ext.get("work_from_home") or "anywhere" in loc.lower(): loc += " Remote"
                link = ((j.get("apply_options") or [{}])[0]).get("link") or j.get("share_link", "")
                co, ti = j.get("company_name", ""), j.get("title", "")
                yield job("google", co, re.sub(r"\W+", "", (co + ti).lower())[:60], ti, loc, link,
                          j.get("description"), ext.get("posted_at", ""))
            token = (d.get("serpapi_pagination") or {}).get("next_page_token")
            if not token: break

def muse():
    """The Muse: official public API. Filtering by level here is a real seniority filter."""
    params = [("category", "Product Management"), ("category", "Product"), ("level", "Entry Level"),
              ("level", "Mid Level"), ("location", "Philadelphia, PA"), ("location", "Flexible / Remote")]
    for page in range(1, 6):
        d = get("https://www.themuse.com/api/public/jobs?" + urlencode(params + [("page", page)])) or {}
        for j in d.get("results", []):
            yield job("muse", (j.get("company") or {}).get("name", ""), j["id"], j["name"],
                      ", ".join(l["name"] for l in j.get("locations", [])),
                      (j.get("refs") or {}).get("landing_page", ""), j.get("contents"),
                      (j.get("publication_date") or "")[:10])
        if page >= d.get("page_count", 0): break

def adzuna():
    """Adzuna aggregates listings from many boards. Optional: needs free ADZUNA_APP_ID / ADZUNA_APP_KEY."""
    aid, key = os.environ.get("ADZUNA_APP_ID"), os.environ.get("ADZUNA_APP_KEY")
    if not (aid and key): return
    for what, where in [("product manager", "philadelphia"), ("product manager remote", "")]:
        for page in (1, 2, 3):
            q = {"app_id": aid, "app_key": key, "results_per_page": 50, "what": what, "sort_by": "date"}
            if where: q.update(where=where, distance=50)
            d = get(f"https://api.adzuna.com/v1/api/jobs/us/search/{page}?" + urlencode(q)) or {}
            for j in d.get("results", []):
                yield job("adzuna", (j.get("company") or {}).get("display_name", ""), j["id"], j["title"],
                          (j.get("location") or {}).get("display_name", ""), j["redirect_url"],
                          j.get("description"), (j.get("created") or "")[:10])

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

WORDS = {"two":2,"three":3,"four":4,"five":5,"six":6,"seven":7,"eight":8,"nine":9,"ten":10}

def required_years(text):
    """Highest 'minimum years' mentioned, e.g. '5-7 years' -> 5, 'at least seven years' -> 7."""
    ys = [int(m) for m in re.findall(r"(\d{1,2})\s*(?:\+|-|–|to)?\s*(?:\d{1,2}\s*)?\+?\s*(?:years|yrs)", text)]
    ys += [WORDS[m] for m in re.findall(r"\b(two|three|four|five|six|seven|eight|nine|ten)\+?\s*(?:years|yrs)", text)]
    return max([y for y in ys if y <= 20], default=0)

SENIOR = re.compile(r"\b(senior|sr\.?|lead|staff|principal|director|vp|vice president|head of|group|chief|iii|iv|manager,? product ii+)\b", re.I)
ENTRY = re.compile(r"\b(associate|junior|apm|entry|product manager,? i|product manager i\b|product manager ii\b)\b", re.I)

def score(j):
    body = re.sub(r"[^.]*\b(equal opportunity|reasonable accommodation|accommodation|affirmative action|privacy policy|disabilit\w+)\b[^.]*\.", " ", j["description"], flags=re.I)
    text = (j["title"] + " " + body).lower()
    title = j["title"]
    why, flags, cap = [], [], 99
    # Title / level (25)
    if SENIOR.search(title):
        pts, cap = 3, 45
        flags.append("Senior-level title (too high for ~2 yrs PM)")
    elif ENTRY.search(title):
        pts = 25; why.append("Entry/mid-level title")
    else:
        pts = 20; why.append("Mid-level title")
    # Required experience: you have ~2 yrs as a PM
    yrs = required_years(text)
    if yrs > CFG["seniority"]["max_years_ok"]:
        flags.append(f"Asks {yrs}+ yrs experience")
        cap = min(cap, 60 if yrs == CFG["seniority"]["max_years_ok"] + 1 else 45)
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
    dom = min((best[0][0] + (3 if len(best) > 1 else 0)) if best else 0, 25)
    if best: why.append("Domain: " + ", ".join(n for _, n in best[:3]))
    # Location (15)
    lp, lw = location_fit(j)
    if lw: why.append(lw)
    total = pts + sk_pts + dom + lp
    if j["company"].lower() in [c.lower() for c in CFG["seniority"].get("stretch_companies", [])]:
        total -= 12; cap = min(cap, 70); flags.append("Highly competitive employer; usually hires senior PMs")
    sp = sum(1 for ph in CFG["seniority"].get("senior_phrases", []) if ph in text)
    if sp:
        total -= min(12, 4 * sp)
        if sp >= 2: flags.append("Senior-sounding language")
    return max(0, min(cap, round(total))), why, flags, lp > 0

def write_dashboard(payload):
    """Standalone dashboard.html with the data embedded, so it opens by double-click (no server needed)."""
    t = (ROOT / "docs" / "index.html").read_text()
    data = json.dumps(payload).replace("</", "<\\/")
    (ROOT / "dashboard.html").write_text(t.replace('fetch("jobs.json").then(r=>r.json())', "Promise.resolve(" + data + ")"))

def main():
    prev, prev_full = {}, {}
    if (ROOT / "data" / "descriptions.json").exists():
        prev_full = json.loads((ROOT / "data" / "descriptions.json").read_text())
    if OUT.exists():
        prev = {j["key"]: j for j in json.loads(OUT.read_text()).get("jobs", [])}
    raw = []
    for slug in CFG["companies"]["greenhouse"]: raw += list(greenhouse(slug))
    for slug in CFG["companies"]["lever"]: raw += list(lever(slug))
    for slug in CFG["companies"]["ashby"]: raw += list(ashby(slug))
    on = CFG.get("sources", {})
    for name, fn in [("remotive", remotive), ("remoteok", remoteok), ("weworkremotely", weworkremotely),
                     ("muse", muse), ("adzuna", adzuna), ("google", google_jobs)]:
        if on.get(name, True): raw += list(fn())
    skip = [c.lower() for c in CFG.get("exclude_companies", [])]
    raw = [j for j in raw if j["company"].lower() not in skip]
    raw.sort(key=lambda x: -len(x["description"]))
    uniq, twin = [], set()
    for j in raw:
        t = (j["company"].lower(), j["title"].lower())
        if j["company"] and t in twin: continue
        twin.add(t); uniq.append(j)
    raw = uniq
    jobs, seen, full = [], set(), {}
    for j in raw:
        if j["key"] in seen or not PM.search(j["title"]) or NOT_PM.search(j["title"]): continue
        seen.add(j["key"])
        s, why, flags, ok = score(j)
        if not ok: continue
        j.update(score=s, why=why, flags=flags, first_seen=prev.get(j["key"], {}).get("first_seen", TODAY), last_seen=TODAY)
        full[j["key"]] = j["description"]
        j["description"] = j["description"][:400]  # keep file small
        jobs.append(j)
    # Google returns only ~10 jobs per search, so keep Google jobs for 21 days after last seen
    have = {x["key"] for x in jobs}
    for k, pj in prev.items():
        if pj.get("source") != "google" or k in have: continue
        age = (dt.date.today() - dt.date.fromisoformat(pj.get("last_seen", pj["first_seen"]))).days
        if age > 21: continue
        pj["description"] = prev_full.get(k, pj["description"])
        s2, why, flags, ok = score(pj)
        if not ok: continue
        pj.update(score=s2, why=why, flags=flags); full[k] = pj["description"]
        pj["description"] = pj["description"][:400]; jobs.append(pj)
    jobs.sort(key=lambda x: -x["score"])
    (ROOT / "data").mkdir(exist_ok=True)
    (ROOT / "data" / "descriptions.json").write_text(json.dumps(full))
    payload = {"updated": TODAY, "count": len(jobs), "failed": FAILED, "jobs": jobs}
    OUT.write_text(json.dumps(payload, indent=1))
    write_dashboard(payload)
    print(f"{len(raw)} fetched, {len(jobs)} kept")

if __name__ == "__main__":
    main()
