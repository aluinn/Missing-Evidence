# Missing Evidence

Search a health condition and see which completed clinical trials have **no results we can find**.

> **Status:** Stage 1 (accuracy check) is done; the error rate was measured by Claude, not by hand (see *Accuracy so far*). Stage 2 (the website) is built and runs locally; it has not been deployed yet.

## What it checks

It includes only trials that are:

- **interventional** (testing a treatment, not just observing),
- marked **Completed** on ClinicalTrials.gov, and
- past their **primary completion date by more than 12 months**.

Each trial goes into exactly one group:

| Group | Meaning |
|---|---|
| 1. Results on registry | Results are posted on ClinicalTrials.gov. |
| 2. Publication found | No registry results, but a paper reporting results is tied to the trial's NCT ID. |
| 3. No results found | We found neither. This does **not** mean results don't exist, only that this method didn't find them. |
| Could not check | A lookup failed, so we make no claim either way. |

### What counts as a "publication found"

A paper counts if it is tied to the trial in one of these ways:

- the registry links it as a RESULT, or as DERIVED (the registry added it automatically), or
- PubMed records the NCT ID against it, or the NCT ID appears in its title or abstract, or
- its title is **exactly** the same as the trial's short or official title, ignoring capitals and punctuation. To avoid false matches, the title search only runs for titles with at least 5 meaningful words.

A paper does **not** count if:

- PubMed tags it as a *Clinical Trial Protocol*, *Review*, *Systematic Review*, *Meta-Analysis*, *Editorial*, *Comment* or *Erratum*, or
- its title reads like a protocol or design paper ("study protocol", "rationale and design", "baseline characteristics" and so on), or
- it was published before the trial's primary completion date.

All these rules live in [`classify.py`](classify.py), and [`tests/`](tests/) checks them.

### Known weaknesses

- **Papers that never mention the NCT ID and have a different title from the trial are missed.** This is the main reason a trial ends up wrongly in group 3. (The title search only catches papers whose title is identical to the trial's.)
- Only PubMed is searched. Results in conference abstracts, preprints, theses or other databases are not found.
- The protocol check reads titles, so an unusually worded protocol title can slip through.

## Setup (once)

You need Python 3.10 or newer.

```bash
git clone https://github.com/aluinn/Missing-Evidence.git
cd Missing-Evidence
python3 -m venv .venv            # make a private box for this project's libraries
source .venv/bin/activate        # step into it (do this in every new terminal)
pip install -r requirements.txt  # install the libraries
cp .env.example .env             # then add your NCBI API key to .env (optional)
```

Get a free NCBI API key from your NCBI account settings (API Key Management). Without a key the script still works, just about 3 times slower on PubMed. **Never commit `.env`.** It's already listed in `.gitignore`.

## Stage 1: run a check

```bash
python check_trials.py "asthma"
```

This writes three files to `output/`:

- `asthma_<date>_seed<N>.csv`: every checked trial, with its group, the reason, sponsor, dates, participant numbers and links.
- `asthma_<date>_seed<N>_summary.json`: totals of trials and participants per group, and whether a random sample was used.
- `asthma_<date>_seed<N>_handcheck.csv`: 20 random trials for you to check by hand.

If more than 200 trials match, a random 200 are checked. To repeat exactly the same sample, use the seed the script prints: `--seed 2026`. API answers are cached in `cache/` for 7 days.

## Checking by hand

For each row in the hand-check CSV:

1. Open the `registry_url`. Does the page have a **Results** tab with posted results? If yes, the answer is **1**.
2. If not, search for a paper reporting the trial's results. Look further than the script does:
   - open the `pubmed_search_url` (PubMed searched for the NCT ID),
   - search PubMed **and** Google Scholar for the trial's title, drug name and sponsor.

   If you find a results paper (not a protocol or design paper), the answer is **2**.
3. If you find nothing, the answer is **3**.

Type 1, 2 or 3 in the `your_group` column, and add anything useful to `your_notes`. Then run:

```bash
python score_checks.py output/asthma_<date>_seed<N>_handcheck.csv
```

This prints how often the script was wrong. It shows separately how often it said "no results found" when results exist. The result is saved as `..._score.json`.

## Accuracy so far

All checks so far were done by Claude at the user's request, not by hand. Claude searched PubMed by author and topic, and searched the web. Claude uses similar sources to the script, so the true error rate may be higher.

**Current error rate: 2 of 20 trials wrong (10%)**, from a fresh random sample of asthma trials (seed 7, 10 December 2026), run with the title search:

- Results on registry: 8 of 8 correct.
- Publication found: 4 of 4 correct.
- No results found: 6 of 8 correct. In the other 2, a results paper exists. It doesn't mention the NCT ID, and its title differs from the trial's.
- See `output/asthma_2026-12-10_seed7_claudecheck.csv`.

**What this means:** "no results found" here means "we could not find results", not "there are none". In these checks, about 1 in 4 trials in that group turned out to have a results paper.

**Earlier check (seed 2026, before the title search):** also 2 of 20 wrong. The title search fixed 1 of those 2, and moved 4 trials into group 2, all correctly. See `output/asthma_2026-12-10_seed2026_claudecheck.csv`.

## Stage 2: the website

The website has two parts:

- `public/`: the pages (`index.html`, `how.html`), the look (`style.css`) and the behaviour (`app.js`).
- `api/index.py`: a small Flask app with one address, `/api/check?condition=...`, which checks a condition live.

When someone searches, the page first looks for **ready-made results** in `public/data/`. Those load instantly and cover up to 200 trials. If there are none, it asks the backend to **check live**: a random sample of up to 100 trials, which takes a minute or two. Searches matching more than 10,000 trials, such as "cancer", are too broad to check live, and the page asks for something more specific. The page always says when it shows a sample.

### Run it on your computer

```bash
source .venv/bin/activate
flask --app api/index run
```

Then open http://127.0.0.1:5000 in your browser. Press Ctrl+C in the terminal to stop it.

### Update the ready-made results

Edit the `CONDITIONS` list in `build_site_data.py`, then run:

```bash
python build_site_data.py
```

This rewrites the files in `public/data/`. Commit them so the website uses them.

### Deploy to Vercel

1. Sign in at vercel.com with GitHub and choose **Add New → Project**, then import `aluinn/Missing-Evidence`.
2. Under **Environment Variables**, add `NCBI_API_KEY` (and optionally `NCBI_EMAIL`). With a key, live checks run about 3 times faster.
3. Click **Deploy**.

`vercel.json` lets a live check run for up to 300 seconds. If your Vercel plan allows less, lower `maxDuration` there and `LIVE_MAX_TRIALS` in `website.py`.

### Files at a glance

| File | What it does |
|---|---|
| `classify.py` | The sorting rules (no internet). |
| `fetch.py` | Talks to ClinicalTrials.gov and PubMed, with caching, rate limits and retries. |
| `check_trials.py` | The Stage 1 script, and `run_check()`, which the website uses too. |
| `score_checks.py` | Works out the error rate from a filled-in check sheet. |
| `website.py` | Website limits and the data shape for the page. |
| `build_site_data.py` | Makes the ready-made results. |
| `api/index.py` | The website's backend. |
| `public/` | The website's pages. |

## Tests

```bash
pytest
```

## Data sources

- [ClinicalTrials.gov API v2](https://clinicaltrials.gov/data-api/api)
- [NCBI E-utilities (PubMed)](https://www.ncbi.nlm.nih.gov/books/NBK25501/)
