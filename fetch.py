"""
Everything that talks to the internet lives here.

- ClinicalTrials.gov API v2: finds trials and their details.
- PubMed E-utilities: finds papers that mention a trial's NCT ID.

Three safety features apply to every request:
1. Cache: each answer is saved in the cache/ folder for 7 days, so asking
   the same question again doesn't touch the internet.
2. Rate limit: we wait between requests so we stay under each service's limit.
3. Retries: if a request fails we try again (3 tries in all). If it still
   fails we raise LookupFailed, and the trial is marked "could not check".
"""

import hashlib
import json
import os
import time
from datetime import datetime, timedelta
from pathlib import Path

import requests

import classify

CTGOV_URL = "https://clinicaltrials.gov/api/v2"
PUBMED_URL = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils"

# On Vercel the only folder we're allowed to write to is /tmp. Elsewhere,
# the cache lives in a "cache" folder next to this file.
if os.environ.get("VERCEL"):
    CACHE_FOLDER = Path("/tmp/missing-evidence-cache")
else:
    CACHE_FOLDER = Path(__file__).parent / "cache"
CACHE_MAX_AGE = timedelta(days=7)

# Seconds to wait between requests to each website. ClinicalTrials.gov asks
# for about 50 requests a minute at most. PubMed allows 3 a second without
# an API key and 10 with one. We stay a little under each limit.
CTGOV_WAIT = 1.3
PUBMED_WAIT_NO_KEY = 0.4
PUBMED_WAIT_WITH_KEY = 0.12

# The trial details we ask ClinicalTrials.gov for.
CTGOV_FIELDS = ",".join([
    "NCTId", "BriefTitle", "OfficialTitle", "OverallStatus", "StudyType", "StartDate",
    "PrimaryCompletionDate", "EnrollmentInfo", "LeadSponsorName",
    "HasResults", "ReferencesModule",
])


class LookupFailed(Exception):
    """Raised when a website couldn't give us an answer after several tries."""


# When we last sent a request to each website, so we know how long to wait.
_last_request_time = {}


def _wait_turn(site, seconds):
    """Sleep if we contacted `site` less than `seconds` ago."""
    elapsed = time.time() - _last_request_time.get(site, 0)
    if elapsed < seconds:
        time.sleep(seconds - elapsed)
    _last_request_time[site] = time.time()


def _cache_path(url, params):
    """A file name made from the question, so the same question gets the same file."""
    # Leave the API key and email out, so the cache doesn't depend on them.
    safe_params = {k: v for k, v in params.items() if k not in ("api_key", "email", "tool")}
    question = url + json.dumps(safe_params, sort_keys=True)
    return CACHE_FOLDER / (hashlib.sha256(question.encode()).hexdigest() + ".json")


def get_json(url, params, site, wait_seconds):
    """
    Ask a website a question and return its answer as Python data.
    Uses the cache, waits its turn and retries, as described at the top.
    """
    path = _cache_path(url, params)
    if path.exists():
        saved = json.loads(path.read_text())
        if datetime.now() - datetime.fromisoformat(saved["saved_at"]) < CACHE_MAX_AGE:
            return saved["data"]

    last_problem = None
    for attempt in range(3):
        _wait_turn(site, wait_seconds)
        try:
            response = requests.get(url, params=params, timeout=30)
            if response.status_code == 429:
                # "Too many requests": back off for longer, then try again.
                last_problem = "rate limited (HTTP 429)"
                time.sleep(10 * (attempt + 1))
                continue
            response.raise_for_status()
            data = response.json()
            # PubMed sometimes answers "OK" but puts an error inside.
            if isinstance(data, dict) and ("error" in data or "ERROR" in data.get("esearchresult", {})):
                raise ValueError(data.get("error") or data["esearchresult"]["ERROR"])
        except (requests.RequestException, ValueError) as problem:
            last_problem = problem
            time.sleep(2 ** (attempt + 1))  # wait 2, then 4, then 8 seconds
            continue

        CACHE_FOLDER.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"saved_at": datetime.now().isoformat(), "data": data}))
        return data

    raise LookupFailed(f"{site}: {last_problem}")


# ---------------------------------------------------------------------------
# ClinicalTrials.gov
# ---------------------------------------------------------------------------

def get_ctgov_version():
    """Which API version and data date we used, for the record."""
    return get_json(f"{CTGOV_URL}/version", {}, "ctgov", CTGOV_WAIT)


def _search_params(condition, cutoff_date):
    """
    The registry search for: this condition, interventional, Completed,
    and finished on or before cutoff_date. The registry filters on all of
    these, so only matching trials come back.
    """
    return {
        "query.cond": condition,
        "filter.overallStatus": "COMPLETED",
        "filter.advanced": (
            "AREA[StudyType]INTERVENTIONAL AND "
            f"AREA[PrimaryCompletionDate]RANGE[MIN, {cutoff_date.isoformat()}]"
        ),
        "fields": "NCTId",
    }


def count_trials(condition, cutoff_date):
    """How many trials match, without downloading them. One quick request."""
    params = dict(_search_params(condition, cutoff_date), pageSize=1, countTotal="true")
    data = get_json(f"{CTGOV_URL}/studies", params, "ctgov", CTGOV_WAIT)
    return data.get("totalCount", 0)


def find_trial_ids(condition, cutoff_date):
    """
    Return the NCT IDs of every matching trial (see _search_params).
    We ask for IDs only here, because it's quick. Each page holds up to 1,000.
    """
    params = dict(_search_params(condition, cutoff_date), pageSize=1000)
    ids = []
    while True:
        data = get_json(f"{CTGOV_URL}/studies", params, "ctgov", CTGOV_WAIT)
        for study in data.get("studies", []):
            ids.append(study["protocolSection"]["identificationModule"]["nctId"])
        if "nextPageToken" not in data:
            return ids
        params = dict(params, pageToken=data["nextPageToken"])


def get_trials(nct_ids):
    """Fetch full details for a list of NCT IDs, 100 at a time."""
    trials = []
    for start in range(0, len(nct_ids), 100):
        chunk = nct_ids[start:start + 100]
        params = {"filter.ids": ",".join(chunk), "fields": CTGOV_FIELDS, "pageSize": 100}
        data = get_json(f"{CTGOV_URL}/studies", params, "ctgov", CTGOV_WAIT)
        trials.extend(simplify_study(study) for study in data.get("studies", []))
    return trials


def simplify_study(study):
    """Turn the registry's deeply nested answer into a flat, simple dictionary."""
    protocol = study.get("protocolSection", {})
    ident = protocol.get("identificationModule", {})
    status = protocol.get("statusModule", {})
    design = protocol.get("designModule", {})
    sponsor = protocol.get("sponsorCollaboratorsModule", {}).get("leadSponsor", {})
    enrollment = design.get("enrollmentInfo", {})
    refs = protocol.get("referencesModule", {}).get("references", [])
    return {
        "nct_id": ident.get("nctId"),
        "title": ident.get("briefTitle", ""),
        "official_title": ident.get("officialTitle", ""),
        "status": status.get("overallStatus"),
        "study_type": design.get("studyType"),
        "start_date": status.get("startDateStruct", {}).get("date", ""),
        "primary_completion_date": status.get("primaryCompletionDateStruct", {}).get("date", ""),
        "enrollment": enrollment.get("count"),
        "enrollment_type": enrollment.get("type", ""),
        "sponsor": sponsor.get("name", ""),
        # The registry leaves "hasResults" out when it is false.
        "has_results": bool(study.get("hasResults", False)),
        "registry_refs": [
            {"pmid": r.get("pmid"), "type": r.get("type"), "citation": r.get("citation", "")}
            for r in refs
        ],
    }


# ---------------------------------------------------------------------------
# PubMed
# ---------------------------------------------------------------------------

def _pubmed_settings():
    """The API key and email (if set in .env), and how long to wait between requests."""
    extra = {"tool": "missing-evidence"}
    key = os.environ.get("NCBI_API_KEY")
    email = os.environ.get("NCBI_EMAIL")
    if email:
        extra["email"] = email
    if key:
        extra["api_key"] = key
        return extra, PUBMED_WAIT_WITH_KEY
    return extra, PUBMED_WAIT_NO_KEY


def search_pubmed_for_nct(nct_id):
    """
    PubMed IDs of papers tied to this NCT ID: either PubMed has recorded
    the ID against the paper ([si], "secondary source ID") or the ID
    appears in the title or abstract ([tiab]).
    """
    extra, wait = _pubmed_settings()
    params = {"db": "pubmed", "term": f"{nct_id}[si] OR {nct_id}[tiab]",
              "retmode": "json", "retmax": 200, **extra}
    data = get_json(f"{PUBMED_URL}/esearch.fcgi", params, "pubmed", wait)
    return data["esearchresult"]["idlist"]


def search_pubmed_by_title(title):
    """
    PubMed IDs of papers whose titles contain every meaningful word of
    `title`. This is a wide net: classify.py then keeps only papers whose
    title is exactly the same. Returns [] for titles too short to search.
    """
    words = classify.title_search_words(title)
    if not words:
        return []
    extra, wait = _pubmed_settings()
    params = {"db": "pubmed", "term": " AND ".join(f"{w}[ti]" for w in words),
              "retmode": "json", "retmax": 20, **extra}
    data = get_json(f"{PUBMED_URL}/esearch.fcgi", params, "pubmed", wait)
    return data["esearchresult"]["idlist"]


def get_paper_details(pmids):
    """Title, publication types and date for each PubMed ID, 200 at a time."""
    extra, wait = _pubmed_settings()
    papers = {}
    for start in range(0, len(pmids), 200):
        chunk = pmids[start:start + 200]
        params = {"db": "pubmed", "id": ",".join(chunk), "retmode": "json", **extra}
        data = get_json(f"{PUBMED_URL}/esummary.fcgi", params, "pubmed", wait)
        result = data.get("result", {})
        for pmid in chunk:
            record = result.get(pmid)
            if record is None or "error" in record:
                raise LookupFailed(f"pubmed: no details for PMID {pmid}")
            papers[pmid] = {
                "pmid": pmid,
                "title": record.get("title", ""),
                "pub_types": record.get("pubtype", []),
                "pub_date": record.get("sortpubdate", ""),
            }
    return papers


def find_candidate_papers(trial):
    """
    Collect every paper that might report this trial's results:
    - papers the registry links as RESULT, or as DERIVED (added automatically
      by the registry because PubMed tied them to this NCT ID);
    - papers PubMed ties to the NCT ID;
    - papers whose title matches the trial's title (checked in classify.py).
    Papers the registry lists as BACKGROUND are about other work, so we skip them.

    Returns (list of papers, lookup_failed). lookup_failed is True if
    anything went wrong. Papers found before the problem are still returned.
    """
    # PubMed ID -> (how we found it, "nct_id" or "title")
    where_found = {}
    for ref in trial["registry_refs"]:
        if ref["pmid"] and ref["type"] in ("RESULT", "DERIVED"):
            where_found[ref["pmid"]] = (f"registry link, type {ref['type']}", "nct_id")

    lookup_failed = False
    try:
        for pmid in search_pubmed_for_nct(trial["nct_id"]):
            where_found.setdefault(pmid, ("PubMed lists the NCT ID", "nct_id"))
    except LookupFailed:
        lookup_failed = True

    # Search by the short title and the official title (if different).
    titles = {trial["title"], trial.get("official_title") or trial["title"]}
    for title in titles:
        try:
            for pmid in search_pubmed_by_title(title):
                where_found.setdefault(pmid, ("same title as the trial", "title"))
        except LookupFailed:
            lookup_failed = True

    if not where_found:
        return [], lookup_failed

    try:
        details = get_paper_details(sorted(where_found))
    except LookupFailed:
        return [], True

    papers = []
    for pmid, (how, match_type) in where_found.items():
        paper = details[pmid]
        paper["found_via"] = how
        paper["match_type"] = match_type
        papers.append(paper)
    return papers, lookup_failed
