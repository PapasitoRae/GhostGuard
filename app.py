# app.py  — lazy model load + proper CORS

from fastapi import FastAPI
from fastapi.responses import JSONResponse
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from typing import Optional, List
import datetime as dt
import joblib

from ghost_features import (
    fetch_html,
    extract_jobposting_ld,
    compute_signals,
    check_ats,
    find_match,
)

# ----------------------------
# FastAPI app + CORS
# ----------------------------
app = FastAPI()
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],          # dev-friendly; restrict in prod
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# ----------------------------
# Lazy model loader
# ----------------------------
_clf = None

def get_model():
    """Load the model on first use so the app can start even if the file is missing."""
    global _clf
    if _clf is None:
        _clf = joblib.load("scam_detector.joblib")
    return _clf


# ----------------------------
# Schemas
# ----------------------------
class ScorePayload(BaseModel):
    title: str = ""
    description: str = ""
    date_posted: Optional[str] = None
    ats_found: bool = False
    ats_open: bool = False
    red_flags: List[str] = []


class AnalyzeURLRequest(BaseModel):
    url: str


# ----------------------------
# Scoring helper
# ----------------------------
def score_payload(p: ScorePayload):
    clf = get_model()  # ensure model is present (lazy)
    text = f"{p.title}\n{p.description}".lower()
    scam_prob = float(clf.predict_proba([text])[0][1])

    ghost_score = 0
    if p.ats_found and p.ats_open:
        ghost_score += 3

    if p.date_posted:
        try:
            days = (dt.date.today() - dt.date.fromisoformat(p.date_posted[:10])).days
            if days > 90 and not p.ats_found:
                ghost_score -= 3
        except Exception:
            pass

    if p.red_flags:
        ghost_score -= 5

    label = "Uncertain"
    if scam_prob > 0.6 or ("asks_payment" in p.red_flags):
        label = "Likely scam"
    elif ghost_score >= 3 and scam_prob < 0.4:
        label = "Likely real"
    elif ghost_score <= -2 and scam_prob < 0.5:
        label = "Likely ghost"

    return {
        "label": label,
        "scam_prob": round(scam_prob, 3),
        "ghost_score": ghost_score,
        "explain": {
            "ats_found": p.ats_found,
            "ats_open": p.ats_open,
            "date_posted": p.date_posted,
            "red_flags": p.red_flags,
        },
    }


# ----------------------------
# Routes
# ----------------------------
@app.get("/health")
def health():
    # Report whether the model is available, but don't crash if it's not.
    try:
        joblib.load("scam_detector.joblib")
        model_loaded = True
    except Exception:
        model_loaded = False
    return {"ok": True, "model_loaded": model_loaded}


@app.post("/score")
def score(p: ScorePayload):
    try:
        return score_payload(p)
    except FileNotFoundError:
        return JSONResponse(
            status_code=500,
            content={"error": "model_missing: run 'python training_baseline.py' to create scam_detector.joblib"},
        )
    except Exception as e:
        return JSONResponse(status_code=500, content={"error": f"score_failed: {e}"})


@app.post("/analyze_url")
def analyze_url(req: AnalyzeURLRequest):
    # 1) Fetch page (fast fail)
    try:
        html = fetch_html(req.url, timeout=8.0)
    except Exception as e:
        return JSONResponse(status_code=502, content={"error": f"fetch_failed: {e}", "ats_provider": None})

    # 2) Extract signals + ATS hints
    try:
        jp = extract_jobposting_ld(html) or {}
        provider, jobs, open_hint, dp_hint = check_ats(req.url, html=html)

        sig = compute_signals(req.url, jp, date_fallback=dp_hint)
        title = sig["title"]
        desc = sig["description_plain"]
        date_posted = sig["date_posted"]
        red_flags = sig["red_flags"]
        loc_hint = sig["job_location_hint"]

        if provider in ("greenhouse", "lever"):
            found, open_ = find_match(jobs, title, loc_hint)
        elif provider == "icims":
            found, open_ = (True, bool(open_hint))  # use ATS page open hint
        else:
            found, open_ = (False, False)

        # stale listing heuristic
        if date_posted:
            try:
                days = (dt.date.today() - dt.date.fromisoformat(date_posted[:10])).days
                if days > 90 and not found and ("stale_not_on_ats" not in red_flags):
                    red_flags.append("stale_not_on_ats")
            except Exception:
                pass

        # 3) Score
        payload = ScorePayload(
            title=title or "",
            description=desc or "",
            date_posted=date_posted,
            ats_found=bool(found),
            ats_open=bool(open_),
            red_flags=red_flags,
        )

        try:
            result = score_payload(payload)
        except FileNotFoundError:
            return JSONResponse(
                status_code=500,
                content={"error": "model_missing: run 'python training_baseline.py' to create scam_detector.joblib"},
            )

        # 4) Evidence bullets
        bullets = []
        if found and open_:
            bullets.append("Found on ATS and appears open.")
        if found and not open_:
            bullets.append("Found on ATS but appears closed.")
        if not found:
            bullets.append("Not found on ATS feed.")
        if date_posted:
            bullets.append(f"datePosted: {date_posted}")
        if red_flags:
            bullets.append(f"Red flags: {', '.join(red_flags)}")

        result["evidence"] = bullets
        result["ats_provider"] = provider
        return result

    except Exception as e:
        return JSONResponse(status_code=500, content={"error": f"analyze_failed: {e}", "ats_provider": None})
