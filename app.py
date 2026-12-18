"""
NeuroRegen Tracker — Flask backend

Serves a live clinical-trial landscape dashboard for stem-cell / cell-based
neuroregeneration research, sourced from the ClinicalTrials.gov API v2.
"""
from __future__ import annotations

import threading
import time
from collections import OrderedDict
from datetime import datetime, timezone

import requests
from flask import Flask, jsonify, render_template, request

app = Flask(__name__)
app.config["SEND_FILE_MAX_AGE_DEFAULT"] = 604800

BASE_URL = "https://clinicaltrials.gov/api/v2/studies"

from flask_talisman import Talisman

csp = {
    'default-src': "'self'",
    'script-src': "'self'",
    'object-src': "'none'",
    'base-uri': "'self'",
    'frame-src': "'none'",
}

#Talisman(
#    app,
#    content_security_policy=csp,
#    force_https=True,          # sends Strict-Transport-Security
#    frame_options='DENY',      # X-Frame-Options
#    x_content_type_options=True,  # nosniff
#)


CONDITION_OPTIONS = [
    "Neurodegenerative Diseases", "Parkinson Disease", "Alzheimer Disease",
    "Amyotrophic Lateral Sclerosis", "Spinal Cord Injuries",
    "Traumatic Brain Injury", "Multiple Sclerosis", "Stroke",
]
STATUS_OPTIONS = [
    "RECRUITING", "ACTIVE_NOT_RECRUITING", "COMPLETED", "NOT_YET_RECRUITING",
    "SUSPENDED", "WITHDRAWN", "TERMINATED", "UNKNOWN",
    "ENROLLING_BY_INVITATION", "NO_LONGER_AVAILABLE",
]
PHASE_OPTIONS = [
    "EARLY_PHASE1", "PHASE1", "PHASE1|PHASE2", "PHASE2",
    "PHASE2|PHASE3", "PHASE3", "PHASE4", "NA",
]

# ---------------------------------------------------------------------------
# Caching: ClinicalTrials.gov is rate-limited and a live registry snapshot
# doesn't need to be re-fetched on every page view. Cache per (condition,
# keyword) query for CACHE_TTL_SECONDS.
# ---------------------------------------------------------------------------
CACHE_TTL_SECONDS = 6 * 60 * 60  # 6 hours
MAX_CACHE_ENTRIES = 64
MAX_PAGES = 2
FETCH_BUDGET_SECONDS = 45.0
_cache: OrderedDict[tuple[str, str], dict] = OrderedDict()
_cache_lock = threading.Lock()


def fetch_trials(
    condition: str,
    cell_type_keyword: str,
    page_size: int = 1000,
    max_pages: int = MAX_PAGES,
) -> tuple[list[dict], int | None, bool]:
    """Fetch raw study records from ClinicalTrials.gov API v2, following pagination."""
    params = {
        "pageSize": min(page_size, 1000),
        "countTotal": "true",
        "fields": (
            "NCTId,BriefTitle,OverallStatus,Phase,StudyType,StartDate,"
            "Organization,InterventionName,LocationCountry"
        ),
    }
    if condition:
        params["query.cond"] = condition
    if cell_type_keyword:
        params["query.term"] = cell_type_keyword

    studies: list[dict] = []
    next_token = None
    total_count: int | None = None
    deadline = time.monotonic() + FETCH_BUDGET_SECONDS

    with requests.Session() as session:
        session.headers.update({"Accept": "application/json"})
        for page in range(max_pages):
            if page > 0 and time.monotonic() >= deadline:
                break
            resp = session.get(BASE_URL, params=dict(params), timeout=(5, 15))
            resp.raise_for_status()
            payload = resp.json()
            if page == 0:
                total_count = payload.get("totalCount")
                params.pop("countTotal", None)
            studies.extend(payload.get("studies") or [])
            next_token = payload.get("nextPageToken")
            if not next_token:
                break
            params["pageToken"] = next_token

    return studies, total_count, bool(next_token)


def parse_trials(studies: list[dict]) -> list[dict]:
    """Parse raw API study records into a flat, chart/table-friendly shape.

    NOTE: ClinicalTrials.gov API v2 nests the start date under
    ``statusModule.startDateStruct.date`` — NOT ``statusModule.startDate``.
    The original notebook this app is based on read the wrong key, which
    silently zeroed out every "Start Year" value (verified against a live
    84-study pull: 0/84 populated before this fix, 82/84 after).
    """
    records = []
    for study in studies:
        ps = study.get("protocolSection") or {}
        ident = ps.get("identificationModule") or {}
        status_mod = ps.get("statusModule") or {}
        design = ps.get("designModule") or {}
        arms = ps.get("armsInterventionsModule") or {}
        contacts = ps.get("contactsLocationsModule") or {}
        org = ident.get("organization") or {}

        start_year = None
        start_struct = status_mod.get("startDateStruct") or {}
        raw_date = start_struct.get("date") if isinstance(start_struct, dict) else None
        if raw_date:
            try:
                start_year = int(str(raw_date)[:4])
            except ValueError:
                start_year = None

        phases = design.get("phases") or []
        locations = contacts.get("locations") or []
        countries = sorted({
            c.strip()
            for loc in locations
            if isinstance(loc, dict) and isinstance(loc.get("country"), str) and (c := loc["country"].strip())
        })
        interventions = arms.get("interventions") or []

        records.append({
            "nct_id": ident.get("nctId") or "N/A",
            "title": ident.get("briefTitle") or "Untitled",
            "status": status_mod.get("overallStatus") or "UNKNOWN",
            "phase": "|".join(phases) if phases else "NA",
            "study_type": design.get("studyType") or "N/A",
            "organization": org.get("fullName") or "N/A",
            "interventions": ", ".join(
                name for i in interventions
                if isinstance(i, dict) and (name := (i.get("name") or "").strip())
            ) or "N/A",
            "countries": countries,
            "country": ", ".join(countries) if countries else "Not Specified",
            "start_year": start_year,
        })
    return records


def get_trials(condition: str, keyword: str) -> dict:
    norm_kw = " ".join(keyword.lower().split())
    key = (condition, norm_kw)
    now = time.time()
    with _cache_lock:
        cached = _cache.get(key)
        if cached and (now - cached["fetched_at"]) < CACHE_TTL_SECONDS:
            _cache.move_to_end(key)
            return cached

    raw, total_count, truncated = fetch_trials(condition, norm_kw)
    parsed = parse_trials(raw)
    entry = {
        "records": parsed,
        "total_count": total_count,
        "truncated": truncated,
        "fetched_at": time.time(),
        "fetched_at_iso": datetime.now(timezone.utc).isoformat(),
    }
    with _cache_lock:
        _cache[key] = entry
        _cache.move_to_end(key)
        while len(_cache) > MAX_CACHE_ENTRIES:
            _cache.popitem(last=False)
    return entry


@app.after_request
def set_security_headers(response):
    response.headers.setdefault(
        "Strict-Transport-Security", "max-age=31536000; includeSubDomains"
    )
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    response.headers.setdefault(
        "Permissions-Policy", "camera=(), microphone=(), geolocation=()"
    )
    response.headers.setdefault("Cross-Origin-Opener-Policy", "same-origin")
    response.headers.setdefault("Cross-Origin-Embedder-Policy", "credentialless")
    response.headers.setdefault("Cross-Origin-Resource-Policy", "same-site")
    response.headers.setdefault(
        "Content-Security-Policy",
        "default-src 'self'; script-src 'self' https://cdn.jsdelivr.net; "
        "style-src 'self' 'unsafe-inline' https://cdn.jsdelivr.net; "
        "img-src 'self' data:; connect-src 'self'; frame-ancestors 'none'; "
        "base-uri 'self'; form-action 'self'; object-src 'none'",
    )
    return response


# The Tracker is now the root of this app.
@app.route("/")
def index():
    return render_template(
        "index.html",
        conditions=CONDITION_OPTIONS,
        statuses=STATUS_OPTIONS,
        phases=PHASE_OPTIONS,
    )


@app.route("/favicon.ico")
def favicon():
    return ("", 204)


@app.route("/api/trials")
def api_trials():
    condition = request.args.get("condition", "Spinal Cord Injuries").strip()
    if condition not in CONDITION_OPTIONS:
        return jsonify({"error": "Invalid condition filter."}), 400
    keyword = request.args.get("keyword", "stem cell").strip()[:80]

    try:
        entry = get_trials(condition, keyword)
    except (requests.RequestException, ValueError):
        app.logger.exception(
            "ClinicalTrials.gov request failed for condition=%r keyword=%r",
            condition,
            keyword,
        )
        return (
            jsonify(
                {
                    "error": (
                        "ClinicalTrials.gov is temporarily unavailable. "
                        "Please try again shortly."
                    )
                }
            ),
            502,
        )

    records = entry["records"]
    if "status" in request.args:
        statuses = {s for s in request.args.getlist("status") if s}
        records = [r for r in records if r["status"] in statuses]
    if "phase" in request.args:
        phases = {p for p in request.args.getlist("phase") if p}
        records = [r for r in records if r["phase"] in phases]

    return jsonify({
        "records": records,
        "count": len(records),
        "total_count": entry["total_count"],
        "truncated": entry["truncated"],
        "fetched_at": entry["fetched_at_iso"],
        "cache_ttl_seconds": CACHE_TTL_SECONDS,
    })

if __name__ == "__main__":
    # Bind loopback only: nginx reverse-proxies this on tracker.khosrofar.me.
    # debug=False keeps the Werkzeug debugger (an RCE surface) off a public port.
    app.run(host="127.0.0.1", port=8001, debug=False)
