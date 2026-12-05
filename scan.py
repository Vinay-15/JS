#!/usr/bin/env python3
"""Scan company job boards and new-grad lists for AI infrastructure roles.

Writes README.md (the list you read) and data/jobs.json (memory between runs).
Standard library only, so the GitHub Action needs no installs.
Edit config.json to add companies or change settings.
"""
import html
import json
import os
import re
import sys
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

ROOT = os.path.dirname(os.path.abspath(__file__))
CFG = json.load(open(os.path.join(ROOT, "config.json"), encoding="utf-8"))
STATE_PATH = os.path.join(ROOT, "data", "jobs.json")
README_PATH = os.path.join(ROOT, "README.md")
NOW = datetime.now(timezone.utc)
TZ = ZoneInfo(CFG.get("timezone", "UTC"))
UA = {"User-Agent": "Mozilla/5.0 (job-watch; personal use)", "Accept": "application/json, text/plain, */*"}

# ---------------------------------------------------------------- filters
INTERN = re.compile(r"\bintern(ship)?s?\b|co-?op\b|apprentice|\bphd\b|ph\.d|postdoc|\bfellow(ship)?\b", re.I)
NEWGRAD = re.compile(
    r"new[\s-]*grad|new college grad|\bncg\b|university grad|college grad|\bgraduate\b|early[\s-]career|"
    r"entry[\s-]level|\bjunior\b|\bjr\.?\b|\b2027\b|recent grad|\bcampus\b|fresh grad", re.I)
NEWGRAD_WEAK = re.compile(r"\b(engineer|sde|swe|developer)\s*(i|1)\b(?![\w./])|\blevel\s*1\b|\bl3\b", re.I)
SENIOR = re.compile(r"\bsenior\b|\bsr\.?\b|\bstaff\b|principal|\blead\b|manager|director|head of|\bvp\b|"
                    r"\b(ii|iii|iv)\b|\b(engineer|sde|swe)\s*(2|3|4)\b|architect\b", re.I)
NOT_ENG = re.compile(
    r"sales|marketing|business|account|recruit|talent|people|finance|legal|counsel|designer|design engineer|"
    r"product manager|program manager|project manager|analyst|support|solutions? (engineer|consult)|customer|"
    r"\boperations\b|hardware|asic|\brtl\b|verification|physical design|analog|mechanical|electrical|"
    r"firmware|embedded|technician|manufactur|quant|trader|trading|front[\s-]?end|\bios\b|android|mobile|"
    r"security|data scien|writer|editor|policy|communications|\bgtm\b|partner|deployment strategist|"
    r"facilities|\bhr\b|payroll|tax|procurement|supply chain|logistics|robot|test engineer|\bqa\b|sdet|"
    r"full[\s-]?stack|product engineer|product design|automation (developer|engineer|specialist)|data collection|"
    r"contributor|moderator|annotat|\btrainer\b|tutor|validation|post-silicon|researcher\b|research scientist|"
    r"scientist\b|\bdft\b|serdes|power (architect|methodology)|chip design|logic synthesis|\beda\b|vlsi|silicon|"
    r"pcie|boot architect|layout|circuit|signal integrity|quality engineer|process engineer|application engineer|"
    r"device modeling|specialist|consultant|associate$|medical|nurse|banker|reverse engineer|exploitation", re.I)
INFRA = re.compile(
    r"infra|inference|serving|ml platform|ai platform|machine learning (engineer|platform|infra|systems)|"
    r"\bml (engineer|systems|platform|infra|ops)|mlops|gpu|cuda|compute|cluster|distributed|kernel|compiler|"
    r"performance|training (infra|platform|systems)|runtime|llm|model (optim|serv|perf|deploy)|scheduling|"
    r"accelerat|\bhpc\b|deep learning|\bsre\b|site reliability|reliability engineer|systems? software|"
    r"research engineer|member of technical staff|\bmts\b|ai engineer|ml engineer|machine learning engineer|"
    r"ai/ml (engineer|platform|infra)|data infra|cloud infra|computing platform|platform engineer|storage|"
    r"networking|ai systems|ml systems", re.I)
ENG = re.compile(r"engineer|developer|\bsde\b|\bswe\b|member of technical staff|\bmts\b|programmer", re.I)
EARLY_DESC = re.compile(
    r"new grad|recent(ly)? grad|graduating|class of 2027|early[\s-]career|entry[\s-]level|"
    r"\b0\s*(-|–|to)\s*[12]\+?\s*years|\b[01]\+?\s*years?", re.I)
YEARS = re.compile(r"(\d{1,2})\s*\+?\s*(?:(?:-|–|to)\s*\d{1,2}\s*)?\+?\s*years?\s+(?:of\s+)?(?:\w+\s+){0,4}?experience", re.I)
NO_SPONSOR = re.compile(
    r"(unable|not able|cannot|can ?not|will not|won't|do(es)? not|don't)\s+(to\s+)?(offer\s+|provide\s+|support\s+)?"
    r"(employment\s+|work\s+)?(visa\s+)?sponsor|no (visa |immigration )?sponsorship|"
    r"without (the need for )?(current or future |present or future )?(employer[\s-]|visa |immigration )?sponsorship|"
    r"sponsorship (is |will )?not (be )?(available|offered|provided)|not eligible for (visa )?sponsorship", re.I)
CITIZEN = re.compile(
    r"u\.?s\.? citizen(ship)? (is |status is )?(required|only)|must be (a )?u\.?s\.? citizens?|"
    r"united states citizenship (is )?required|requires? u\.?s\.? citizenship|green card holders? only|"
    r"(u\.?s\.? )?citizens? or (lawful )?permanent residents? only|security clearance|\bts/sci\b|top secret|"
    r"secret clearance|clearance (is )?required|active (dod |government )?clearance|"
    r"(obtain|maintain|hold) (and maintain )?(a |an )?(u\.?s\.? )?(government |security |dod )?clearance", re.I)
SPONSOR_YES = re.compile(r"(we|will|can|happy to|able to) (provide |offer )?sponsor|visa sponsorship (is )?(available|offered|provided)|"
                         r"sponsor visas|sponsorship (is )?available|we sponsor", re.I)
EXPORT = re.compile(r"\bu\.?s\.? persons?\b|export control|\bitar\b", re.I)

NON_US = re.compile(
    r"canada|toronto|vancouver|montr[eé]al|waterloo|ottawa|london|united kingdom|\buk\b|england|india|bengaluru|"
    r"bangalore|hyderabad|pune|chennai|gurgaon|noida|germany|berlin|munich|paris|france|ireland|dublin|"
    r"amsterdam|netherlands|poland|warsaw|krak[oó]w|israel|tel aviv|singapore|japan|tokyo|china|shanghai|"
    r"beijing|shenzhen|taipei|taiwan|korea|seoul|australia|sydney|melbourne|mexico|brazil|s[aã]o paulo|"
    r"zurich|z[uü]rich|switzerland|spain|madrid|barcelona|sweden|stockholm|romania|serbia|belgrade|czech|"
    r"prague|vietnam|hong kong|armenia|yerevan|costa rica|argentina|chile|colombia|emea|apac|latam|europe|"
    r"denmark|copenhagen|finland|helsinki|norway|oslo|italy|milan|portugal|lisbon|uae|dubai|abu dhabi", re.I)
US = re.compile(
    r"united states|\busa?\b|u\.s\.|,\s*(AL|AK|AZ|AR|CA|CO|CT|DE|FL|GA|HI|ID|IL|IN|IA|KS|KY|LA|ME|MD|MA|MI|MN|MS|"
    r"MO|MT|NE|NV|NH|NJ|NM|NY|NC|ND|OH|OK|OR|PA|RI|SC|SD|TN|TX|UT|VT|VA|WA|WV|WI|WY|DC)\b|san francisco|"
    r"new york|seattle|bellevue|redmond|kirkland|austin|boston|cambridge, ma|chicago|denver|boulder|"
    r"mountain view|palo alto|sunnyvale|santa clara|san jose|san mateo|redwood city|menlo park|cupertino|"
    r"los angeles|san diego|atlanta|pittsburgh|portland|raleigh|durham|washington|arlington|california|"
    r"texas|massachusetts|colorado|oregon|virginia|livingston|whippany|hillsboro|folsom|richardson|"
    r"\bremote\b|\bsf\b|\bnyc\b|bay area", re.I)

PRIORITY = [p.lower() for p in CFG.get("priority_companies", [])]
SKIP_CO = [s.lower() for s in CFG.get("skip_companies", [])]


def text_of(s):
    s = html.unescape(html.unescape(s or ""))
    s = re.sub(r"<[^>]+>", " ", s)
    return re.sub(r"\s+", " ", s).strip()


PRIORITY_RE = re.compile(r"\b(" + "|".join(re.escape(p) for p in PRIORITY) + r")\b", re.I) if PRIORITY else None
SKIP_RE = re.compile(r"\b(" + "|".join(re.escape(s) for s in SKIP_CO) + r")\b", re.I) if SKIP_CO else None


def is_priority(company):
    return bool(PRIORITY_RE and PRIORITY_RE.search(company))


US_STRONG = re.compile(US.pattern.replace(r"\bremote\b|", ""), re.I)


def us_ok(loc):
    if not loc:
        return True
    if US_STRONG.search(loc):
        return True
    return not NON_US.search(loc)


def min_years(desc):
    nums = [int(m.group(1)) for m in YEARS.finditer(desc or "")]
    nums = [n for n in nums if n < 20]
    return min(nums) if nums else None


def sponsorship_note(desc):
    """Return (drop_reason or None, note)."""
    if not desc:
        return None, "Not read"
    if CITIZEN.search(desc):
        return "citizenship or clearance", ""
    if NO_SPONSOR.search(desc):
        return "no sponsorship", ""
    notes = []
    if SPONSOR_YES.search(desc):
        notes.append("Says it sponsors")
    else:
        notes.append("Not stated")
    if EXPORT.search(desc):
        notes.append("export control: check 'U.S. person' wording")
    return None, "; ".join(notes)


def classify(company, title, loc, desc=None, from_newgrad_list=False):
    """Return (keep, info dict or drop reason)."""
    if SKIP_RE and SKIP_RE.search(company):
        return False, "skipped company"
    if INTERN.search(title):
        return False, "intern/phd"
    if NOT_ENG.search(title):
        return False, "not engineering"
    if not us_ok(loc) or (NON_US.search(title) and not US_STRONG.search(title)):
        return False, "not US"
    ng = bool(NEWGRAD.search(title)) or (bool(NEWGRAD_WEAK.search(title)) and not SENIOR.search(title))
    infra = bool(INFRA.search(title))
    level = None
    if ng:
        level = "New grad"
    elif from_newgrad_list:
        if SENIOR.search(title):
            return False, "senior"
        level = "New grad (list)"
    else:
        if SENIOR.search(title):
            return False, "senior"
        if not desc:
            return False, "no level"
        yrs = min_years(desc)
        if yrs is not None and yrs >= 3:
            return False, "3+ years"
        if not infra:
            return False, "not infra"
        if yrs is not None and yrs <= 2:
            level = f"{yrs}+ yrs"
        elif EARLY_DESC.search(desc):
            level = "Early career (in text)"
        else:
            return False, "no level"
    if not infra and not (is_priority(company) and ENG.search(title)):
        return False, "not infra"
    if desc:
        yrs = min_years(desc)
        if yrs is not None and yrs >= 3 and not ng:
            return False, "3+ years"
    drop, note = sponsorship_note(desc)
    if drop:
        return False, drop
    return True, {"level": level, "infra": infra, "sponsorship": note}


# ---------------------------------------------------------------- fetching
def get(url, data=None, timeout=40):
    headers = dict(UA)
    body = None
    if data is not None:
        body = json.dumps(data).encode()
        headers["Content-Type"] = "application/json"
    last = None
    for attempt in range(3):
        try:
            req = urllib.request.Request(url, data=body, headers=headers)
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.read().decode("utf-8", "replace")
        except Exception as e:  # noqa: BLE001
            last = e
            time.sleep(2 * (attempt + 1))
    raise last


def iso_date(s):
    if not s:
        return ""
    try:
        return datetime.fromisoformat(str(s).replace("Z", "+00:00")).astimezone(TZ).strftime("%Y-%m-%d")
    except Exception:  # noqa: BLE001
        return ""


def src_greenhouse(token, company):
    d = json.loads(get(f"https://boards-api.greenhouse.io/v1/boards/{token}/jobs?content=true"))
    out = []
    for j in d.get("jobs", []):
        out.append(dict(company=company, title=j.get("title", ""), location=(j.get("location") or {}).get("name", ""),
                        url=j.get("absolute_url", ""), posted=iso_date(j.get("first_published") or j.get("updated_at")),
                        desc=text_of(j.get("content"))))
    return out


def src_ashby(slug, company):
    d = json.loads(get(f"https://api.ashbyhq.com/posting-api/job-board/{slug}"))
    out = []
    for j in d.get("jobs", []):
        if j.get("isListed") is False:
            continue
        locs = [j.get("location") or ""] + [x.get("location", "") for x in j.get("secondaryLocations") or []]
        country = ((j.get("address") or {}).get("postalAddress") or {}).get("addressCountry") or ""
        loc = "; ".join([l for l in locs if l])
        if country and country not in loc:
            loc = f"{loc} ({country})" if loc else country
        out.append(dict(company=company, title=j.get("title", ""), location=loc, url=j.get("jobUrl", ""),
                        posted=iso_date(j.get("publishedAt")), desc=j.get("descriptionPlain") or text_of(j.get("descriptionHtml"))))
    return out


def src_lever(slug, company):
    d = json.loads(get(f"https://api.lever.co/v0/postings/{slug}?mode=json"))
    out = []
    for j in d:
        cats = j.get("categories") or {}
        if "intern" in (cats.get("commitment") or "").lower():
            continue
        posted = ""
        if j.get("createdAt"):
            posted = datetime.fromtimestamp(j["createdAt"] / 1000, timezone.utc).astimezone(TZ).strftime("%Y-%m-%d")
        desc = " ".join([j.get("descriptionPlain") or "", j.get("additionalPlain") or ""] +
                        [text_of(x.get("content")) for x in j.get("lists") or []])
        out.append(dict(company=company, title=j.get("text", ""), location=cats.get("location") or j.get("country") or "",
                        url=j.get("hostedUrl", ""), posted=posted, desc=desc))
    return out


def workday_posted(s):
    s = (s or "").lower()
    if "today" in s:
        return NOW.astimezone(TZ).strftime("%Y-%m-%d")
    if "yesterday" in s:
        return (NOW - timedelta(days=1)).astimezone(TZ).strftime("%Y-%m-%d")
    m = re.search(r"(\d+)\+?\s*days", s)
    if m:
        return (NOW - timedelta(days=int(m.group(1)))).astimezone(TZ).strftime("%Y-%m-%d") + ("+" if "+" in s else "")
    return ""


def src_workday(w):
    base = f"https://{w['host']}/wday/cxs/{w['tenant']}/{w['site']}"
    seen, out = set(), []
    for q in w["queries"]:
        total = None
        for offset in range(0, 200, 20):
            if total is not None and offset >= total:
                break
            d = json.loads(get(f"{base}/jobs", data={"appliedFacets": {}, "limit": 20, "offset": offset, "searchText": q}))
            if total is None:
                total = d.get("total") or 0
            posts = d.get("jobPostings", [])
            for j in posts:
                path = j.get("externalPath", "")
                if not path or path in seen:
                    continue
                seen.add(path)
                out.append(dict(company=w["company"], title=j.get("title", ""), location=j.get("locationsText", ""),
                                url=f"https://{w['host']}/en-US/{w['site']}{path}", posted=workday_posted(j.get("postedOn")),
                                desc=None, _wd=f"{base}{path}"))
            if len(posts) < 20:
                break
    return out


def workday_detail(item):
    try:
        d = json.loads(get(item["_wd"]))
        info = d.get("jobPostingInfo", {})
        item["desc"] = text_of(info.get("jobDescription"))
        if info.get("location"):
            item["location"] = info["location"] + "".join(f"; {x}" for x in info.get("additionalLocations") or [])
        if info.get("startDate"):
            item["posted"] = info["startDate"][:10]
    except Exception:  # noqa: BLE001
        pass
    return item


def src_amazon(queries):
    seen, out = set(), []
    for q in queries:
        url = ("https://amazon.jobs/en/search.json?result_limit=100&sort=recent&country=USA&base_query="
               + urllib.request.quote(q))
        d = json.loads(get(url))
        for j in d.get("jobs", []):
            if j["id"] in seen or j.get("is_intern"):
                continue
            seen.add(j["id"])
            posted = ""
            try:
                posted = datetime.strptime(j.get("posted_date", ""), "%B %d, %Y").strftime("%Y-%m-%d")
            except Exception:  # noqa: BLE001
                pass
            desc = " ".join(text_of(j.get(k)) for k in ("description", "basic_qualifications", "preferred_qualifications"))
            out.append(dict(company="Amazon", title=j.get("title", ""), location=j.get("normalized_location") or j.get("location", ""),
                            url="https://www.amazon.jobs" + j.get("job_path", ""), posted=posted, desc=desc))
    return out


def src_simplify(url, max_age):
    d = json.loads(get(url, timeout=90))
    cutoff = (NOW - timedelta(days=max_age)).timestamp()
    out = []
    for j in d:
        if not j.get("active") or not j.get("is_visible", True) or (j.get("date_posted") or 0) < cutoff:
            continue
        sp = j.get("sponsorship") or ""
        if sp in ("U.S. Citizenship is Required", "Does Not Offer Sponsorship"):
            continue
        u = re.sub(r"(/application)?\?embed=true$", "", j.get("url", ""))
        u = re.sub(r"[?&](utm_source|ref)=Simplify\w*", "", u)
        out.append(dict(company=j.get("company_name", ""), title=j.get("title", ""), location="; ".join(j.get("locations") or []),
                        url=u, posted=datetime.fromtimestamp(j["date_posted"], timezone.utc).astimezone(TZ).strftime("%Y-%m-%d"),
                        desc=None, list_sponsor="Says it sponsors" if sp == "Offers Sponsorship" else "List doesn't say",
                        degrees=j.get("degrees") or []))
    return out


def md_age_to_date(age):
    age = (age or "").strip().lower()
    m = re.match(r"(\d+)\s*([dhwm]|mo)", age)
    if m:
        n, u = int(m.group(1)), m.group(2)
        days = {"h": 0, "d": n, "w": 7 * n, "m": 30 * n, "mo": 30 * n}[u]
        return (NOW - timedelta(days=days)).astimezone(TZ).strftime("%Y-%m-%d"), days
    try:  # e.g. "Dec 04"
        dt = datetime.strptime(f"{age.title()} {NOW.year}", "%b %d %Y").replace(tzinfo=timezone.utc)
        if dt > NOW + timedelta(days=2):
            dt = dt.replace(year=NOW.year - 1)
        return dt.strftime("%Y-%m-%d"), (NOW - dt).days
    except Exception:  # noqa: BLE001
        return "", None


def src_markdown(url, max_age):
    out, last_co = [], ""
    for line in get(url, timeout=60).splitlines():
        if not line.startswith("|") or line.startswith("|---") or line.startswith("| ---"):
            continue
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if len(cells) < 4 or cells[0].lower() in ("company",):
            continue
        if "🔒" in line or "🛂" in line or "🇺🇸" in line:
            continue
        co = text_of(cells[0]).strip("* ")
        if co in ("↳", ""):
            co = last_co
        else:
            last_co = co
        links = [l for l in re.findall(r'href="([^"]+)"', " ".join(cells[2:])) if "imgur" not in l]
        if not links:
            continue
        posted, days = md_age_to_date(text_of(cells[-1]))
        if days is not None and days > max_age:
            continue
        out.append(dict(company=co, title=text_of(cells[1]), location=text_of(cells[2]), url=links[-1], posted=posted,
                        desc=None, list_sponsor="List doesn't say"))
    return out


_ASHBY_CACHE = {}


def list_item_desc(url):
    """For a list row that points at Greenhouse, Lever or Ashby, read the posting text."""
    try:
        m = re.search(r"greenhouse\.io/(?:embed/job_app\?for=)?([\w-]+)/jobs/(\d+)", url) or \
            re.search(r"[?&]for=([\w-]+).*?[?&]token=(\d+)", url)
        if m:
            d = json.loads(get(f"https://boards-api.greenhouse.io/v1/boards/{m.group(1)}/jobs/{m.group(2)}", timeout=20))
            return text_of(d.get("content"))
        m = re.search(r"jobs\.lever\.co/([\w-]+)/([0-9a-f-]{36})", url)
        if m:
            d = json.loads(get(f"https://api.lever.co/v0/postings/{m.group(1)}/{m.group(2)}", timeout=20))
            return " ".join([d.get("descriptionPlain") or "", d.get("additionalPlain") or ""] +
                            [text_of(x.get("content")) for x in d.get("lists") or []])
        m = re.search(r"jobs\.ashbyhq\.com/([^/?#]+)/([0-9a-f-]{36})", url)
        if m:
            slug = m.group(1)
            if slug not in _ASHBY_CACHE:
                _ASHBY_CACHE[slug] = {j["id"]: j for j in json.loads(
                    get(f"https://api.ashbyhq.com/posting-api/job-board/{slug}", timeout=30)).get("jobs", [])}
            j = _ASHBY_CACHE[slug].get(m.group(2))
            if j:
                return j.get("descriptionPlain") or text_of(j.get("descriptionHtml"))
    except Exception:  # noqa: BLE001
        pass
    return None


# ---------------------------------------------------------------- main
def norm_url(u):
    u = (u or "").strip()
    u = re.sub(r"/(apply|application)/?$", "", u)
    m = re.search(r"gh_jid=(\d+)", u)
    if m:
        return "gh:" + m.group(1)
    m = re.search(r"greenhouse\.io/[^/]+/jobs/(\d+)", u)
    if m:
        return "gh:" + m.group(1)
    m = re.search(r"ashbyhq\.com/[^/]+/([0-9a-f-]{36})", u)
    if m:
        return "ab:" + m.group(1)
    m = re.search(r"amazon\.jobs/(?:en/)?jobs/(\d+)", u)
    if m:
        return "amzn:" + m.group(1)
    m = re.search(r"_(JR-?\d+|R\d+)", u)
    if m:
        return "wd:" + m.group(1).lower()
    return re.sub(r"[?#].*$", "", u.lower().replace("https://", "").replace("http://", "").replace("www.", ""))


def norm_ct(company, title):
    c = re.sub(r"\b(inc|llc|corp|corporation|labs?|technologies|systems|ai|the)\b", " ", company.lower())
    c = (re.findall(r"[a-z0-9]+", c) or [""])[0]
    t = re.sub(r"\(.*?\)|\[.*?\]", " ", title.lower())
    t = re.sub(r"new college grad(uate)?|new grad(uate)?|university grad(uate)?|early career|20\d\d|"
               r"master'?s|\bncg\b|\bstart\b", " ", t)
    words = sorted(w for w in set(re.findall(r"[a-z0-9]+", t)) - {"and", "the", "of", "a", "for", "to", "in"}
                   if not (w.isdigit() and len(w) > 3))
    return c + "|" + " ".join(words)


def main():
    state = {"meta": {}, "jobs": {}}
    if os.path.exists(STATE_PATH):
        state = json.load(open(STATE_PATH, encoding="utf-8"))
    meta, jobs = state.setdefault("meta", {}), state.setdefault("jobs", {})
    first_run = not meta.get("initialized_at")

    tasks = []  # (source name, kind, callable)
    for tok, co in CFG.get("greenhouse", {}).items():
        tasks.append((f"Greenhouse · {co}", "board", lambda t=tok, c=co: src_greenhouse(t, c)))
    for slug, co in CFG.get("ashby", {}).items():
        tasks.append((f"Ashby · {co}", "board", lambda s=slug, c=co: src_ashby(s, c)))
    for slug, co in CFG.get("lever", {}).items():
        tasks.append((f"Lever · {co}", "board", lambda s=slug, c=co: src_lever(s, c)))
    for w in CFG.get("workday", []):
        tasks.append((f"Workday · {w['company']}", "workday", lambda w=w: src_workday(w)))
    if CFG.get("amazon_queries"):
        tasks.append(("Amazon Jobs", "board", lambda: src_amazon(CFG["amazon_queries"])))
    lists = CFG.get("lists", {})
    age = lists.get("max_age_days", 21)
    if lists.get("simplify_json"):
        tasks.append(("SimplifyJobs New-Grad-Positions", "list", lambda: src_simplify(lists["simplify_json"], age)))
    for m in lists.get("markdown", []):
        tasks.append((m["name"], "list", lambda m=m: src_markdown(m["url"], age)))

    status, found = [], {}

    def run(task):
        name, kind, fn = task
        try:
            return name, kind, fn(), None
        except Exception as e:  # noqa: BLE001
            return name, kind, [], f"{type(e).__name__}: {str(e)[:80]}"

    with ThreadPoolExecutor(max_workers=12) as ex:
        results = list(ex.map(run, tasks))

    ok_sources = set()
    for name, kind, items, err in results:
        kept = 0
        if kind == "workday":
            pre = [i for i in items if classify(i["company"], i["title"], i["location"], None, True)[0]]
            with ThreadPoolExecutor(max_workers=6) as ex:
                items = list(ex.map(workday_detail, pre))
        elif kind == "list":
            items = [i for i in items if classify(i["company"], i["title"], i["location"], None, True)[0]]
            todo = [i for i in items if norm_url(i["url"]) not in jobs and
                    re.search(r"greenhouse\.io|jobs\.lever\.co|ashbyhq\.com", i["url"])]

            def enrich(i):
                i["desc"] = list_item_desc(i["url"])
                return i
            with ThreadPoolExecutor(max_workers=8) as ex:
                list(ex.map(enrich, todo))
        for it in items:
            keep, info = classify(it["company"], it["title"], it["location"], it.get("desc"),
                                  from_newgrad_list=(kind in ("list", "workday")))
            if not keep:
                continue
            key = norm_url(it["url"])
            ct = norm_ct(it["company"], it["title"])
            sp = info["sponsorship"] if it.get("desc") else it.get("list_sponsor", "Not read")
            rec = dict(company=it["company"], title=it["title"], location=it["location"], url=it["url"],
                       posted=it.get("posted", ""), source=name, level=info["level"],
                       infra=info["infra"], sponsorship=sp, ct=ct)
            prev = found.get(key)
            if prev and prev["source"].startswith(("Greenhouse", "Ashby", "Lever", "Workday", "Amazon")):
                continue
            found[key] = rec
            kept += 1
        if err is None:
            ok_sources.add(name)
        status.append(dict(source=name, fetched=len(items), matched=kept, error=err))

    # collapse duplicates found under different URLs (same company + title); prefer company boards
    by_ct = {}
    for key, rec in list(found.items()):
        other = by_ct.get(rec["ct"])
        if other:
            o = found[other]
            direct = lambda r: r["source"].startswith(("Greenhouse", "Ashby", "Lever", "Workday", "Amazon"))
            if direct(rec) and not direct(o):
                del found[other]
                by_ct[rec["ct"]] = key
            else:
                del found[key]
        else:
            by_ct[rec["ct"]] = key

    now_s = NOW.isoformat(timespec="seconds")
    known_ct = {v.get("ct"): k for k, v in jobs.items()}
    changed = False
    for key, rec in found.items():
        k = key if key in jobs else known_ct.get(rec["ct"], key)
        if k in jobs:
            j = jobs[k]
            if j.get("closed_at"):
                j["closed_at"] = None
                changed = True
            direct_src = ("Greenhouse", "Ashby", "Lever", "Workday", "Amazon")
            if j.get("source", "").startswith(direct_src) and not rec["source"].startswith(direct_src):
                continue  # keep the company-site version; a list copy is less accurate
            for f in ("title", "location", "url", "posted", "sponsorship", "level"):
                if f == "sponsorship" and rec[f] in ("List doesn't say", "Not read") and j.get(f):
                    continue  # keep what an earlier run read from the posting itself
                if rec[f] and rec[f] != j.get(f):
                    j[f] = rec[f]
                    changed = True
            j["source"] = rec["source"] if j.get("source") not in ok_sources else j["source"]
        else:
            rec["first_seen"] = now_s
            jobs[key] = rec
            changed = True

    present = {known_ct.get(r["ct"], k) for k, r in found.items()} | set(found)
    for k, j in jobs.items():
        if k in present:
            if j.get("misses"):
                j["misses"] = 0
                changed = True
        elif not j.get("closed_at") and j.get("source") in ok_sources:
            # a role must be missing from 3 successful reads in a row before it counts as closed
            j["misses"] = j.get("misses", 0) + 1
            if j["misses"] >= 3:
                j["closed_at"] = now_s
            changed = True

    # drop long-closed entries from memory
    cutoff = (NOW - timedelta(days=CFG.get("closed_days", 7))).isoformat()
    for k in [k for k, j in jobs.items() if j.get("closed_at") and j["closed_at"] < cutoff]:
        del jobs[k]

    if first_run:
        meta["initialized_at"] = now_s
    last_write = meta.get("last_write")
    stale = not last_write or datetime.fromisoformat(last_write) < NOW - timedelta(hours=6)
    errors_changed = sorted(s["source"] for s in status if s["error"]) != meta.get("errors", [])
    if not (changed or stale or first_run or errors_changed or not os.path.exists(README_PATH)):
        print(f"No changes ({len(found)} open matches).")
        return
    meta["last_write"] = now_s
    meta["errors"] = sorted(s["source"] for s in status if s["error"])
    os.makedirs(os.path.dirname(STATE_PATH), exist_ok=True)
    json.dump(state, open(STATE_PATH, "w", encoding="utf-8"), indent=1, ensure_ascii=False, sort_keys=True)
    write_readme(jobs, status, meta)
    print(f"Wrote README: {sum(1 for j in jobs.values() if not j.get('closed_at'))} open, {len(status)} sources.")


def cell(s):
    return str(s or "").replace("|", "/").replace("\n", " ").strip()


def write_readme(jobs, status, meta):
    init = meta.get("initialized_at", "")
    new_cut = (NOW - timedelta(hours=CFG.get("new_hours", 24))).isoformat()
    open_jobs = [j for j in jobs.values() if not j.get("closed_at")]
    open_jobs.sort(key=lambda j: (j.get("first_seen", "")[:13], bool(j.get("infra")), j.get("posted", ""),
                                  j["company"]), reverse=True)
    closed = sorted([j for j in jobs.values() if j.get("closed_at")], key=lambda j: j["closed_at"], reverse=True)

    def is_new(j):
        return j.get("first_seen", "") > new_cut and j.get("first_seen", "") > init

    local = NOW.astimezone(TZ)
    n_new = sum(1 for j in open_jobs if is_new(j))
    errs = [s for s in status if s["error"]]
    L = [f"# {CFG.get('title', 'Job Watch')}", "",
         f"**Last updated:** {local:%Y-%m-%d %H:%M} {local.tzname()} · **{len(open_jobs)} open roles** · "
         f"**{n_new} new in the last {CFG.get('new_hours', 24)} hours** · "
         f"{len(status) - len(errs)} of {len(status)} sources read", "",
         "US new-grad and early-career roles in AI/ML infrastructure, checked every 30 minutes. "
         "Roles that say they can't sponsor, need US citizenship or a security clearance, are internships, "
         "or ask for 3+ years are left out. 🆕 marks roles first seen in the last "
         f"{CFG.get('new_hours', 24)} hours; ⭐ marks infra titles.", "",
         "Seen = when this scanner first found it. Posted = the date the site gives. "
         "Sponsorship = what the posting says (\"Not read\" means only a list was checked, so open the posting).", "",
         "| Seen | Company | Role | Location | Posted | Level | Sponsorship | Link |",
         "|---|---|---|---|---|---|---|---|"]
    for j in open_jobs:
        seen = datetime.fromisoformat(j["first_seen"]).astimezone(TZ).strftime("%b %d %H:%M") if j.get("first_seen") else ""
        mark = ("🆕 " if is_new(j) else "") + ("⭐ " if j.get("infra") else "")
        loc = cell(j["location"])
        loc = loc if len(loc) <= 60 else loc[:57] + "…"
        L.append(f"| {seen} | **{cell(j['company'])}** | {mark}{cell(j['title'])} | {loc} | {cell(j.get('posted'))} | "
                 f"{cell(j.get('level'))} | {cell(j.get('sponsorship'))} | [Apply]({j['url']}) |")
    if closed:
        L += ["", f"## Closed in the last {CFG.get('closed_days', 7)} days", "",
              "| Closed | Company | Role |", "|---|---|---|"]
        for j in closed:
            L.append(f"| {datetime.fromisoformat(j['closed_at']).astimezone(TZ):%b %d} | {cell(j['company'])} | "
                     f"[{cell(j['title'])}]({j['url']}) |")
    L += ["", "## Sources", "", "<details><summary>"
          f"{len(status) - len(errs)} read, {len(errs)} failed this run</summary>", "",
          "| Source | Jobs read | Matches | Status |", "|---|---|---|---|"]
    for s in sorted(status, key=lambda s: (s["error"] is None, s["source"])):
        L.append(f"| {cell(s['source'])} | {s['fetched']} | {s['matched']} | {cell(s['error']) if s['error'] else 'OK'} |")
    L += ["", "</details>", "", "Add or remove companies in `config.json`. The scan runs from "
          "`.github/workflows/scan.yml`; run it any time from the Actions tab."]
    open(README_PATH, "w", encoding="utf-8").write("\n".join(L) + "\n")


if __name__ == "__main__":
    sys.exit(main())
