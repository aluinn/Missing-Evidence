"""
Stage 1: check the trials for one health condition.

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
    cutoff = classify.one_year_before(today)

    print(f"Searching ClinicalTrials.gov for '{args.condition}' ...")
    version = fetch.get_ctgov_version()
    all_ids = sorted(fetch.find_trial_ids(args.condition, cutoff))
    print(f"  {len(all_ids)} completed interventional trials finished on or before {cutoff}")
    if not all_ids:
        print("Nothing to check.")
        return

    is_sample = len(all_ids) > args.max
    chosen_ids = sorted(chooser.sample(all_ids, args.max)) if is_sample else all_ids
    if is_sample:
        print(f"  Checking a random sample of {len(chosen_ids)} (seed {seed})")

    trials = fetch.get_trials(chosen_ids)
    checked = []
    skipped = []
    for number, trial in enumerate(trials, start=1):
        print(f"  [{number}/{len(trials)}] {trial['nct_id']}", end="")
        trial = check_one_trial(trial, today)
        if "skipped_because" in trial:
            print(f"  skipped: {trial['skipped_because']}")
            skipped.append(trial)
            continue
        print(f"  {trial['group']}")
        trial["registry_url"] = registry_link(trial["nct_id"])
        trial["result_links"] = " ".join(pubmed_link(p) for p in trial["result_pmids"])
        trial["pubmed_search_url"] = pubmed_search_link(trial["nct_id"])
        checked.append(trial)

    # --- Save the files ---
    OUTPUT_FOLDER.mkdir(exist_ok=True)
    slug = re.sub(r"[^a-z0-9]+", "-", args.condition.lower()).strip("-")
    stem = OUTPUT_FOLDER / f"{slug}_{today.isoformat()}_seed{seed}"

    columns = ["nct_id", "group", "reason", "title", "sponsor", "start_date",
               "primary_completion_date", "enrollment", "enrollment_type",
               "registry_url", "result_links", "pubmed_search_url"]
    write_csv(f"{stem}.csv", checked, columns)

    # Totals of trials and participants in each group.
    groups = [classify.GROUP_REGISTRY, classify.GROUP_PUBLICATION,
              classify.GROUP_NONE, classify.GROUP_UNCHECKED]
    totals = {}
    for group in groups:
        in_group = [t for t in checked if t["group"] == group]
        totals[group] = {
            "trials": len(in_group),
            "participants": sum(t["enrollment"] or 0 for t in in_group),
        }

    summary = {
        "condition": args.condition,
        "run_date": today.isoformat(),
        "completed_on_or_before": cutoff.isoformat(),
        "matching_trials": len(all_ids),
        "is_sample": is_sample,
        "trials_checked": len(checked),
        "trials_skipped": len(skipped),
        "random_seed": seed,
        "ctgov_api": version,
        "totals": totals,
    }
    Path(f"{stem}_summary.json").write_text(json.dumps(summary, indent=2))

    # The hand-check sheet: 20 random trials, with blank columns for you.
    hand_check = chooser.sample(checked, min(HAND_CHECK_SIZE, len(checked)))
    for trial in hand_check:
        trial["script_group"] = trial["group"]
        trial["your_group"] = ""
        trial["your_notes"] = ""
    write_csv(f"{stem}_handcheck.csv", hand_check,
              ["nct_id", "script_group", "your_group", "your_notes", "reason", "title",
               "primary_completion_date", "registry_url", "pubmed_search_url", "result_links"])

    # --- Print a short report ---
    print()
    print(f"Checked {len(checked)} trials" + (f" (random sample of {len(all_ids)})" if is_sample else ""))
    for group in groups:
        t = totals[group]
        print(f"  {group:<24} {t['trials']:>4} trials  {t['participants']:>8} participants")
    if skipped:
        print(f"  Skipped {len(skipped)} that failed the eligibility double-check")
    print(f"\nSaved {stem}.csv")
    print(f"Saved {stem}_summary.json")
    print(f"Saved {stem}_handcheck.csv  <- fill in 'your_group' for these")


if __name__ == "__main__":
    main()
