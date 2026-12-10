"""
The sorting rules for Missing Evidence.

This file never talks to the internet. It takes trial and paper information
that has already been downloaded, and decides which group each trial goes in.
Keeping the rules here, on their own, makes them easy to read and to test.

A trial is a plain dictionary, for example:
    {
        "nct_id": "NCT01234567",
        "title": "...",
        "status": "COMPLETED",
        "study_type": "INTERVENTIONAL",
        "primary_completion_date": "2019-06",   # sometimes "2019-06-30"
        "has_results": False,                    # results posted on the registry?
        "registry_refs": [                       # papers listed on the registry
            {"pmid": "12345678", "type": "RESULT", "citation": "..."},
        ],
    }

A paper is a plain dictionary, for example:
    {
        "pmid": "12345678",
        "title": "...",
        "pub_types": ["Journal Article", "Randomized Controlled Trial"],
        "pub_date": "2020/03/01 00:00",
        "found_via": "PubMed lists the NCT ID",
    }
"""

import calendar
import re
from datetime import date

# The four labels a trial can get. These exact words appear in the CSV.
GROUP_REGISTRY = "1. Results on registry"
GROUP_PUBLICATION = "2. Publication found"
GROUP_NONE = "3. No results found"
GROUP_UNCHECKED = "Could not check"

# PubMed publication types that are never a report of the trial's results.
NOT_RESULTS_TYPES = {
    "Clinical Trial Protocol",
    "Review",
    "Systematic Review",
    "Meta-Analysis",
    "Editorial",
    "Comment",
    "Published Erratum",
}

# Title wording that means "this paper describes the plan, not the results".
# Each line is a "regular expression": a small text pattern. \b means
# "word boundary", so \bprotocol for\b won't match inside a longer word.
PROTOCOL_TITLE_PATTERNS = [
    r"\bstudy protocol\b",
    r"\btrial protocol\b",
    r"\bprotocol for\b",
    r"\bprotocol of\b",
    r"\brationale and design\b",
    r"\bdesign and rationale\b",
    r"\brationale, design\b",
    r"\bstudy design\b",
    r"\bdesign of (a|an|the)\b",
    r"\bbaseline characteristics\b",
]


# ---------------------------------------------------------------------------
# Dates
# ---------------------------------------------------------------------------

def parse_date(text, fill="start"):
    """
    Turn a date written as text into a Python date.

    Dates arrive in several shapes: "2019-06-30", "2019-06", "2019",
    or "2019/06/30 00:00". When the day or month is missing, `fill`
    decides which end of the period to use:
        fill="start" -> earliest possible day (2019-06 becomes 1 June 2019)
        fill="end"   -> latest possible day   (2019-06 becomes 30 June 2019)

    Returns None if the text is empty or can't be read.
    """
    if not text:
        return None
    # Keep only the date part ("2019/06/30 00:00" -> "2019/06/30"),
    # then split on "-" or "/" into numbers.
    parts = re.split(r"[-/]", text.strip().split(" ")[0])
    try:
        numbers = [int(p) for p in parts]
    except ValueError:
        return None

    year = numbers[0]
    if len(numbers) >= 2:
        month = numbers[1]
    else:
        month = 1 if fill == "start" else 12
    if len(numbers) >= 3:
        day = numbers[2]
    else:
        day = 1 if fill == "start" else calendar.monthrange(year, month)[1]

    try:
        return date(year, month, day)
    except ValueError:
        return None


def one_year_before(today):
    """The same calendar day one year earlier (29 Feb becomes 28 Feb)."""
    try:
        return today.replace(year=today.year - 1)
    except ValueError:
        return today.replace(year=today.year - 1, day=28)


# ---------------------------------------------------------------------------
# Which trials are included at all
# ---------------------------------------------------------------------------

def is_eligible(trial, today):
    """
    Should this trial be checked at all?

    Rules: interventional, status Completed, and a primary completion date
    more than 12 months before `today`. When the date has no day
    (e.g. "2025-12") we use the last day of that month, so a trial is only
    included when it is certainly more than 12 months past.

    Returns (True or False, a short reason).
    """
    if trial.get("study_type") != "INTERVENTIONAL":
        return False, "not an interventional trial"
    if trial.get("status") != "COMPLETED":
        return False, "status is not Completed"
    completed = parse_date(trial.get("primary_completion_date"), fill="end")
    if completed is None:
        return False, "no primary completion date"
    if completed >= one_year_before(today):
        return False, "primary completion less than 12 months ago"
    return True, "eligible"


# ---------------------------------------------------------------------------
# Does a paper count as results?
# ---------------------------------------------------------------------------

def looks_like_protocol(title):
    """True if the title reads like a protocol or design paper."""
    title = (title or "").lower()
    return any(re.search(pattern, title) for pattern in PROTOCOL_TITLE_PATTERNS)


def is_results_paper(paper, primary_completion_date):
    """
    Decide whether one paper counts as a report of the trial's results.

    Returns (True or False, a short reason).
    """
    bad_types = NOT_RESULTS_TYPES.intersection(paper.get("pub_types", []))
    if bad_types:
        return False, "publication type is " + ", ".join(sorted(bad_types))

    if looks_like_protocol(paper.get("title")):
        return False, "title looks like a protocol or design paper"

    # A paper that came out before the trial finished can't report its
    # final results. We are generous to the paper: we compare the paper's
    # LATEST possible date with the trial's EARLIEST possible date.
    paper_date = parse_date(paper.get("pub_date"), fill="end")
    completed = parse_date(primary_completion_date, fill="start")
    if paper_date and completed and paper_date < completed:
        return False, "published before the primary completion date"

    return True, "counts as results"


# ---------------------------------------------------------------------------
# Put a trial in one group
# ---------------------------------------------------------------------------

def classify_trial(trial, papers, lookup_failed):
    """
    Put one trial into exactly one group.

    trial         -- the trial dictionary (see the top of this file)
    papers        -- candidate papers: ones the registry links, plus ones
                     PubMed connects to the trial's NCT ID
    lookup_failed -- True if any lookup for this trial went wrong

    Returns a dictionary: {"group": ..., "reason": ..., "result_pmids": [...]}.

    The order matters:
      1. Results on the registry win straight away.
      2. Otherwise, any paper that counts as results puts it in group 2.
      3. Otherwise, if a lookup failed we can't say "no results":
         it is "could not check".
      4. Only then is it "no results found".
    """
    # Rule 1: results posted on the registry.
    if trial.get("has_results"):
        return {
            "group": GROUP_REGISTRY,
            "reason": "results are posted on ClinicalTrials.gov",
            "result_pmids": [],
        }

    # Rule 2a: papers we have details for.
    found = []        # descriptions of papers that count
    found_pmids = []
    rejected = []     # descriptions of papers that don't count, and why
    for paper in papers:
        counts, why = is_results_paper(paper, trial.get("primary_completion_date"))
        label = f"PMID {paper['pmid']} ({paper.get('found_via', 'found')})"
        if counts:
            found.append(label)
            found_pmids.append(paper["pmid"])
        else:
            rejected.append(f"{label}: {why}")

    # Rule 2b: the registry lists a results citation that has no PubMed ID,
    # so there's no PubMed record to check. We trust the label unless the
    # citation reads like a protocol.
    for ref in trial.get("registry_refs", []):
        if ref.get("type") == "RESULT" and not ref.get("pmid"):
            if not looks_like_protocol(ref.get("citation")):
                found.append("registry lists a results citation without a PubMed ID")

    if found:
        return {
            "group": GROUP_PUBLICATION,
            "reason": "; ".join(found),
            "result_pmids": found_pmids,
        }

    # Rule 3: something went wrong, so we can't say there are no results.
    if lookup_failed:
        return {
            "group": GROUP_UNCHECKED,
            "reason": "a lookup failed, so this trial could not be fully checked",
            "result_pmids": [],
        }

    # Rule 4: nothing found.
    if rejected:
        reason = "no results found; papers that did not count: " + "; ".join(rejected)
    else:
        reason = "no results found on the registry or in PubMed"
    return {"group": GROUP_NONE, "reason": reason, "result_pmids": []}
