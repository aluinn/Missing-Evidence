"""
Make ready-made results for the website, so popular conditions load instantly.

Usage:
    python build_site_data.py

For each condition in CONDITIONS, this checks up to 200 trials and saves
public/data/<condition>.json. It also writes public/data/index.json, the
list the page uses to know which conditions are ready-made.
"""

import json
import random
from datetime import date
from pathlib import Path

from dotenv import load_dotenv

import website
from check_trials import run_check

DATA_FOLDER = Path(__file__).parent / "public" / "data"

# Condition -> random seed. Asthma uses seed 7, the sample Claude checked
# (see README). None means "pick the seed from the condition's name".
CONDITIONS = {
    "asthma": 7,
}

MAX_TRIALS = 200


def main():
    load_dotenv()
    DATA_FOLDER.mkdir(parents=True, exist_ok=True)
    today = date.today()
    index = []
    for condition, seed in CONDITIONS.items():
        seed = seed if seed is not None else website.seed_for(condition)
        print(f"Checking '{condition}' (seed {seed}) ...")
        summary, checked, _ = run_check(condition, MAX_TRIALS, random.Random(seed), today)
        summary["random_seed"] = seed
        summary["live"] = False
        slug = website.slugify(condition)
        path = DATA_FOLDER / f"{slug}.json"
        path.write_text(json.dumps(website.for_website(summary, checked)))
        index.append({"condition": condition, "slug": slug, "run_date": summary["run_date"]})
        print(f"  saved {path}")
    (DATA_FOLDER / "index.json").write_text(json.dumps(index, indent=2))


if __name__ == "__main__":
    main()
