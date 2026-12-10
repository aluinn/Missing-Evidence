"""
Shared code for the website: shaping results for the page, and running a
live check with limits that keep it quick enough for a web request.

Both api/index.py (the live website) and build_site_data.py (ready-made
results) use this file, and they use run_check() from check_trials.py,
so the website follows exactly the same rules as the Stage 1 script.
"""

import random
import re
import zlib
from datetime import date

import classify
import fetch
from check_trials import GROUPS, run_check

# A live search checks at most this many trials (a random sample), so it
# finishes in about a minute.
LIVE_MAX_TRIALS = 100

# Above this many matching trials, just listing them takes too long for a
# web request, so we ask the visitor to search for something more specific.
LIVE_MAX_MATCHING = 10_000


class TooManyTrials(Exception):
    """The search matches too many trials to check live."""


def slugify(condition):
    """'Type 2 Diabetes' becomes 'type-2-diabetes' (safe for file names)."""
    return re.sub(r"[^a-z0-9]+", "-", condition.lower()).strip("-")


def seed_for(condition):
    """
    The same condition always gets the same random sample, so two people
    searching "asthma" see the same dots. zlib.crc32 turns text into a number.
    """
    return zlib.crc32(slugify(condition).encode())


def for_website(summary, checked):
    """
    The data the page needs, and nothing else: the summary, plus a short
    record for each trial (one dot each).
    """
    keep = ["nct_id", "title", "sponsor", "start_date", "primary_completion_date",
            "enrollment", "enrollment_type", "group", "reason",
            "registry_url", "result_links", "pubmed_search_url"]
    return {
        "summary": summary,
        "groups": GROUPS,
        "trials": [{key: t.get(key) for key in keep} for t in checked],
    }


def live_check(condition, today=None):
    """
    Check up to LIVE_MAX_TRIALS trials for a condition, for the website.
    Raises TooManyTrials if the search is too broad, and fetch.LookupFailed
    if ClinicalTrials.gov can't be reached.
    """
    today = today or date.today()
    cutoff = classify.one_year_before(today)
    matching = fetch.count_trials(condition, cutoff)
    if matching > LIVE_MAX_MATCHING:
        raise TooManyTrials(matching)

    seed = seed_for(condition)
    summary, checked, _ = run_check(condition, LIVE_MAX_TRIALS, random.Random(seed), today)
    summary["random_seed"] = seed
    summary["live"] = True
    return for_website(summary, checked)
