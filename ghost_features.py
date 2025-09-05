import re, json, requests
from bs4 import BeautifulSoup
from urllib.parse import urlparse
from requests.adapters import HTTPAdapter, Retry

DEFAULT_HEADERS = {
    "User-Agent": ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                   "AppleWebKit/537.36 (KHTML, like Gecko) "
                   "Chrome/124.0 Safari/537.36")
}

# Make a single session with retries
_session = requests.Session()
_retry = Retry(
    total=2,                # at most 2 retries
    backoff_factor=0.3,     # small backoff
    status_forcelist=[429, 500, 502, 503, 504],
    allowed_methods=["GET"]
)
_adapter = HTTPAdapter(max_retries=_retry)
_session.mount("http://", _adapter)
_session.mount("https://", _adapter)

# ------------------
# Helpers
# ------------------

def fetch_html(url: str, timeout: float = 8.0) -> str:
    """Fetch HTML with UA, retries, and a short timeout; raise for HTTP errors."""
    resp = _session.get(url, headers=DEFAULT_HEADERS, timeout=timeout, allow_redirects=True)
    resp.raise_for_status()
    return resp.text

def extract_jobposting_ld(html: str) -> dict:
    soup = BeautifulSoup(html, "lxml")
    for tag in soup.find_all("script", attrs={"type":"application/ld+json"}):
        try:
            j = json.loads(tag.text.strip())
            arr = j if isinstance(j, list) else [j]
            for x in arr:
                if not isinstance(x, dict):
                    continue
                graph = x.get("@graph")
                candidates = graph if isinstance(graph, list) else [x]
                for y in candidates:
                    t = y.get("@type")
                    if t == "JobPosting" or (isinstance(t, list) and "JobPosting" in t):
                        return y
        except Exception:
            pass
    return {}

def domain(u: str) -> str:
    try:
        d = urlparse(u).hostname or ""
        return d[4:] if d.startswith("www.") else d
    except Exception:
        return ""

# ------------------
# iCIMS specific
# ------------------

def is_icims(url: str) -> bool:
    try:
        h = (urlparse(url).hostname or "").lower()
        return h.endswith(".icims.com")
    except Exception:
        return False

def icims_status_and_date(html: str):
    """Infer datePosted and closed status from an iCIMS job page."""
    soup = BeautifulSoup(html, "lxml")
    date_posted = None

    # 1) JSON-LD
    for tag in soup.find_all("script", attrs={"type": "application/ld+json"}):
        try:
            j = json.loads(tag.text.strip())
            arr = j if isinstance(j, list) else [j]
            for x in arr:
                if isinstance(x, dict):
                    graph = x.get("@graph")
                    nodes = graph if isinstance(graph, list) else [x]
                    for n in nodes:
                        t = n.get("@type")
                        if t == "JobPosting" or (isinstance(t, list) and "JobPosting" in t):
                            if n.get("datePosted"):
                                date_posted = n["datePosted"]
                                break
        except Exception:
            pass
        if date_posted:
            break

    # 2) Meta tags fallback
    if not date_posted:
        meta_dp = soup.find("meta", attrs={"itemprop": "datePosted"}) or \
                  soup.find("meta", attrs={"name": "datePosted"}) or \
                  soup.find("meta", attrs={"property": "article:published_time"})
        if meta_dp and meta_dp.get("content"):
            date_posted = meta_dp["content"]

    # 3) Closed banner
    html_text = soup.get_text(separator=" ").strip().lower()
    closed = any(phrase in html_text for phrase in [
        "this job is no longer available",
        "no longer accepting applications",
        "position has been filled",
        "this job posting is expired"
    ])

    return {"date_posted": date_posted, "closed": closed}

# ------------------
# ATS checks
# ------------------

def check_ats(url: str, html: str | None = None):
    """
    Return: (provider, jobs, open_hint, date_hint)
    """
    u = urlparse(url)
    host = (u.hostname or "").lower()

    # Greenhouse
    if host == "boards.greenhouse.io":
        try:
            token = u.path.split("/")[1]
            d = _session.get(
                f"https://boards-api.greenhouse.io/v1/boards/{token}/jobs",
                headers=DEFAULT_HEADERS, timeout=8
            ).json()
            return ("greenhouse", d.get("jobs", []), None, None)
        except Exception:
            return ("greenhouse", [], None, None)

    # Lever
    if host == "jobs.lever.co":
        try:
            account = u.path.split("/")[1]
            d = _session.get(
                f"https://api.lever.co/v0/postings/{account}",
                headers=DEFAULT_HEADERS, timeout=8
            ).json()
            return ("lever", d if isinstance(d, list) else [], None, None)
        except Exception:
            return ("lever", [], None, None)

    # iCIMS
    if is_icims(url):
        try:
            if html is None:
                html = fetch_html(url, timeout=8)
            info = icims_status_and_date(html)
            open_hint = not info.get("closed", False)
            return ("icims", [], open_hint, info.get("date_posted"))
        except Exception:
            return ("icims", [], None, None)

    return (None, [], None, None)

# ------------------
# Matching and signals
# ------------------

def _norm(s: str) -> str:
    return (s or "").lower().strip()

def find_match(jobs: list, title: str, location: str = ""):
    t = _norm(title)
    loc = _norm(location)
    for j in jobs:
        jt = _norm(j.get("title") or j.get("text") or "")
        jl = _norm(j.get("location",{}).get("name") or j.get("categories",{}).get("location") or "")
        open_ = (j.get("active") is not False)
        title_hit = (jt == t) or (t and t in jt) or (jt and jt in t)
        loc_hit = (not loc) or (loc in jl) or (jl in loc) or ("remote" in jl) or ("remote" in loc)
        if title_hit and loc_hit:
            return True, open_
    return (len(jobs) > 0, len(jobs) > 0)

def compute_signals(page_url: str, jp: dict, date_fallback: str | None = None):
    desc = (jp.get("description") or "")
    desc_plain = re.sub(r"<[^>]+>", " ", desc)
    red_flags = []

    if re.search(r"telegram|whatsapp|gift ?card|crypto|bitcoin|wire|cashier'?s? check|fee|equipment\s*purchase", desc_plain, re.I):
        red_flags.append("asks_payment")

    org_url = (jp.get("hiringOrganization") or {}).get("sameAs") or (jp.get("hiringOrganization") or {}).get("url") or ""
    if org_url:
        if domain(org_url) and domain(org_url) != domain(page_url):
            red_flags.append("domain_mismatch")

    date_posted = jp.get("datePosted") or date_fallback

    job_loc = ""
    jl = jp.get("jobLocation")
    if isinstance(jl, dict):
        a = jl.get("address") or {}
        job_loc = a.get("addressLocality") or a.get("addressRegion") or ""
    elif isinstance(jl, list) and jl:
        a = (jl[0].get("address") if isinstance(jl[0], dict) else {}) or {}
        job_loc = a.get("addressLocality") or a.get("addressRegion") or ""

    title = jp.get("title") or jp.get("name") or ""

    return {
        "title": title,
        "description_plain": desc_plain,
        "date_posted": date_posted,
        "job_location_hint": job_loc,
        "red_flags": red_flags
    }
