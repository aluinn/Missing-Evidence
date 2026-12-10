"""
Check the trials for one health condition.

Usage:
    python check_trials.py "asthma"
    python check_trials.py "asthma" --max 200 --seed 42

What it does:
1. Finds every completed, interventional trial for the condition whose
   primary completion date is more than 12 months ago.
2. If there are more than --max (default 200), picks that many at random.
3. Puts each trial in one group (see classify.py for the rules).
4. Saves three files in the output/ folder:
     <condition>_<date>_seed<N>.csv            one row per trial, with links
     <condition>_<date>_seed<N>_summary.json   totals, and whether it was a sample
     <condition>_<date>_seed<N>_handcheck.csv  20 random trials for checking by hand

The website uses run_check() from this file too, so the script and the
website always follow exactly the same rules.
"""

import argparse
import csv
import json
import random
import re
from datetime import date
from pathlib import Path

from dotenv import load_dotenv

import classify
import fetch

OUTPUT_FOLDER = Path(__file__).parent / "output"
HAND_CHECK_SIZE = 20

# The groups, in the order we show them.
GROUPS = [classify.GROUP_REGISTRY, classify.GROUP_PUBLICATION,
          classify.GROUP_NONE, classify.GROUP_UNCHECKED]


def registry_link(nct_id):
    return f"https://clinicaltrials.gov/study/{nct_id}"


def pubmed_link(pmid):
    return f"https://pubmed.ncbi.nlm.nih.gov/{pmid}/"


def pubmed_search_link(nct_id):
    return f"https://pubmed.ncbi.nlm.nih.gov/?term={nct_id}"


def check_one_trial(trial, today):
    """Sort one trial. Returns the trial dictionary with its result added."""
    eligible, why = classify.is_eligible(trial, today)
    if not eligible:
        # The registry search should only return eligible trials, but we
        # double-check. Skipped trials are counted, not hidden.
        trial["skipped_because"] = why
        return trial

    if trial["has_results"]:
        # Registry results are enough, so there's no need to ask PubMed.
        papers, failed = [], False
    else:
        papers, failed = fetch.find_candidate_papers(trial)

    trial.update(classify.classify_trial(trial, papers, failed))
    return trial


def run_check(condition, max_trials, chooser, today, show_progress=False):
    """
    Find, sample and sort the trials for one condition.

    chooser is a random.Random object; giving it the same seed gives the
    same sample. Returns (summary, checked_trials, skipped_trials).
    """
    cutoff = classify.one_year_before(today)
    version = fetch.get_ctgov_version()
    all_ids = sorted(fetch.find_trial_ids(condition, cutoff))

    is_sample = len(all_ids) > max_trials
    chosen_ids = sorted(chooser.sample(all_ids, max_trials)) if is_sample else all_ids

    trials = fetch.get_trials(chosen_ids)
    checked = []
    skipped = []
    for number, trial in enumerate(trials, start=1):
        trial = check_one_trial(trial, today)
        if "skipped_because" in trial:
            skipped.append(trial)
            if show_progress:
                print(f"  [{number}/{len(trials)}] {trial['nct_id']}  skipped: {trial['skipped_because']}")
            continue
        trial["registry_url"] = registry_link(trial["nct_id"])
        trial["result_links"] = [pubmed_link(p) for p in trial["result_pmids"]]
        trial["pubmed_search_url"] = pubmed_search_link(trial["nct_id"])
        checked.append(trial)
        if show_progress:
            print(f"  [{number}/{len(trials)}] {trial['nct_id']}  {trial['group']}")

    # Totals of trials and participants in each group.
    totals = {}
    for group in GROUPS:
        in_group = [t for t in checked if t["group"] == group]
        totals[group] = {
            "trials": len(in_group),
            "participants": sum(t["enrollment"] or 0 for t in in_group),
        }

    summary = {
        "condition": condition,
        "run_date": today.isoformat(),
        "completed_on_or_before": cutoff.isoformat(),
        "matching_trials": len(all_ids),
        "is_sample": is_sample,
        "trials_checked": len(checked),
        "trials_skipped": len(skipped),
        "ctgov_api": version,
        "totals": totals,
    }
    return summary, checked, skipped


def write_csv(path, rows, columns):
    with open(path, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=columns, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)


def main():
    parser = argparse.ArgumentParser(description="Check which completed trials have results we can find.")
    parser.add_argument("condition", help='a health condition, e.g. "asthma"')
    parser.add_argument("--max", type=int, default=200, help="most trials to check (default 200)")
    parser.add_argument("--seed", type=int, default=None,
                        help="number that fixes the random choice, so a run can be repeated")
    args = parser.parse_args()

    load_dotenv()  # reads NCBI_API_KEY and NCBI_EMAIL from .env, if it exists
    seed = args.seed if args.seed is not None else random.randint(1, 999_999)
    chooser = random.Random(seed)
    today = date.today()

    print(f"Searching ClinicalTrials.gov for '{args.condition}' (seed {seed}) ...")
    summary, checked, skipped = run_check(args.condition, args.max, chooser, today, show_progress=True)
    summary["random_seed"] = seed
    if not checked:
        print("Nothing to check.")
        return

    # --- Save the files ---
    OUTPUT_FOLDER.mkdir(exist_ok=True)
    slug = re.sub(r"[^a-z0-9]+", "-", args.condition.lower()).strip("-")
    stem = OUTPUT_FOLDER / f"{slug}_{today.isoformat()}_seed{seed}"

    # In the CSV, several links go in one cell, separated by spaces.
    rows = [dict(t, result_links=" ".join(t["result_links"])) for t in checked]
    columns = ["nct_id", "group", "reason", "title", "sponsor", "start_date",
               "primary_completion_date", "enrollment", "enrollment_type",
               "registry_url", "result_links", "pubmed_search_url"]
    write_csv(f"{stem}.csv", rows, columns)
    Path(f"{stem}_summary.json").write_text(json.dumps(summary, indent=2))

    # The hand-check sheet: 20 random trials, with blank columns for you.
    hand_check = chooser.sample(rows, min(HAND_CHECK_SIZE, len(rows)))
    for row in hand_check:
        row["script_group"] = row["group"]
        row["your_group"] = ""
        row["your_notes"] = ""
    write_csv(f"{stem}_handcheck.csv", hand_check,
              ["nct_id", "script_group", "your_group", "your_notes", "reason", "title",
               "primary_completion_date", "registry_url", "pubmed_search_url", "result_links"])

    # --- Print a short report ---
    print()
    sample_note = f" (random sample of {summary['matching_trials']})" if summary["is_sample"] else ""
    print(f"Checked {len(checked)} trials{sample_note}")
    for group in GROUPS:
        t = summary["totals"][group]
        print(f"  {group:<24} {t['trials']:>4} trials  {t['participants']:>8} participants")
    if skipped:
        print(f"  Skipped {len(skipped)} that failed the eligibility double-check")
    print(f"\nSaved {stem}.csv")
    print(f"Saved {stem}_summary.json")
    print(f"Saved {stem}_handcheck.csv  <- fill in 'your_group' for these")


if __name__ == "__main__":
    main()
