"""
Work out how often the script was wrong, using your hand checks.

Usage:
    python score_checks.py output/asthma_2026-12-10_handcheck.csv

In the hand-check CSV, fill in the 'your_group' column with 1, 2 or 3:
    1 = results are posted on the registry
    2 = no registry results, but a paper reporting results exists
    3 = you could not find any results either
Leave it blank to skip a row.

It prints the error rate and saves it next to the CSV as ..._score.json,
which the website's "How this works" page will read in Stage 2.
"""

import csv
import json
import sys
from pathlib import Path

import classify

# Accept either the number or the full label in 'your_group'.
GROUP_BY_NUMBER = {
    "1": classify.GROUP_REGISTRY,
    "2": classify.GROUP_PUBLICATION,
    "3": classify.GROUP_NONE,
}


def read_your_group(text):
    """Turn what you typed ('2', ' 2 ', or the full label) into a group label."""
    text = (text or "").strip()
    if text in GROUP_BY_NUMBER:
        return GROUP_BY_NUMBER[text]
    if text in GROUP_BY_NUMBER.values():
        return text
    return None


def score(rows):
    """
    Compare the script's answer with yours for every filled-in row.
    Returns a dictionary of counts, the error rate, and the list of mistakes.
    """
    compared = 0
    mistakes = []
    could_not_check = 0
    blank = 0

    for row in rows:
        yours = read_your_group(row.get("your_group"))
        if yours is None:
            blank += 1
            continue
        if row["script_group"] == classify.GROUP_UNCHECKED:
            # The script didn't give an answer, so it can't be right or
            # wrong. We count these separately.
            could_not_check += 1
            continue
        compared += 1
        if row["script_group"] != yours:
            mistakes.append({
                "nct_id": row["nct_id"],
                "script_said": row["script_group"],
                "you_found": yours,
                "notes": row.get("your_notes", ""),
            })

    # The mistake that matters most: the script said "no results found"
    # but results do exist.
    missed = [m for m in mistakes if m["script_said"] == classify.GROUP_NONE]

    return {
        "rows_compared": compared,
        "mistakes": len(mistakes),
        "error_rate": round(len(mistakes) / compared, 3) if compared else None,
        "said_no_results_but_results_exist": len(missed),
        "script_could_not_check": could_not_check,
        "rows_left_blank": blank,
        "mistake_details": mistakes,
    }


def main():
    if len(sys.argv) != 2:
        print(__doc__)
        sys.exit(1)
    path = Path(sys.argv[1])
    with open(path, newline="", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))

    result = score(rows)
    result["hand_check_file"] = path.name

    print(f"Rows compared:   {result['rows_compared']}")
    print(f"Script wrong:    {result['mistakes']}")
    if result["error_rate"] is not None:
        print(f"Error rate:      {result['error_rate']:.1%}")
    print(f"Said 'no results' but results exist: {result['said_no_results_but_results_exist']}")
    if result["script_could_not_check"]:
        print(f"Script could not check: {result['script_could_not_check']} (not counted)")
    if result["rows_left_blank"]:
        print(f"Left blank:      {result['rows_left_blank']} (not counted)")
    for m in result["mistake_details"]:
        print(f"  {m['nct_id']}: script said '{m['script_said']}', you found '{m['you_found']}'  {m['notes']}")

    out = path.with_name(path.stem.replace("_handcheck", "") + "_score.json")
    out.write_text(json.dumps(result, indent=2))
    print(f"\nSaved {out}")


if __name__ == "__main__":
    main()
