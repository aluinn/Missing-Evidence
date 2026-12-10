"""
Tests for the sorting rules in classify.py.

Each test builds a made-up trial, runs a rule, and checks the answer.
No internet is needed. Run them with:  pytest
"""

from datetime import date

from classify import (
    GROUP_NONE,
    GROUP_PUBLICATION,
    GROUP_REGISTRY,
    GROUP_UNCHECKED,
    classify_trial,
    is_eligible,
    is_results_paper,
    parse_date,
)

TODAY = date(2026, 12, 10)


def make_trial(**changes):
    """A basic eligible trial with no results. Pass keywords to change it."""
    trial = {
        "nct_id": "NCT00000001",
        "title": "A made-up trial",
        "status": "COMPLETED",
        "study_type": "INTERVENTIONAL",
        "primary_completion_date": "2020-06-30",
        "has_results": False,
        "registry_refs": [],
    }
    trial.update(changes)
    return trial


def make_paper(**changes):
    """A basic paper that counts as results. Pass keywords to change it."""
    paper = {
        "pmid": "11111111",
        "title": "Effect of drug X on asthma: a randomised trial",
        "pub_types": ["Journal Article", "Randomized Controlled Trial"],
        "pub_date": "2021/03/01 00:00",
        "found_via": "PubMed lists the NCT ID",
    }
    paper.update(changes)
    return paper


# --- Group 1: results on the registry --------------------------------------

def test_registry_results_go_in_group_1():
    result = classify_trial(make_trial(has_results=True), [], lookup_failed=False)
    assert result["group"] == GROUP_REGISTRY


def test_registry_results_win_even_if_a_lookup_failed():
    # The registry alone is enough proof, so a PubMed failure doesn't matter.
    result = classify_trial(make_trial(has_results=True), [], lookup_failed=True)
    assert result["group"] == GROUP_REGISTRY


# --- Group 2: a publication found -------------------------------------------

def test_results_paper_goes_in_group_2():
    result = classify_trial(make_trial(), [make_paper()], lookup_failed=False)
    assert result["group"] == GROUP_PUBLICATION
    assert result["result_pmids"] == ["11111111"]


def test_found_paper_wins_even_if_another_lookup_failed():
    result = classify_trial(make_trial(), [make_paper()], lookup_failed=True)
    assert result["group"] == GROUP_PUBLICATION


def test_registry_results_citation_without_pmid_goes_in_group_2():
    trial = make_trial(registry_refs=[
        {"pmid": None, "type": "RESULT", "citation": "Smith J. Drug X in asthma. Conference 2021."}
    ])
    assert classify_trial(trial, [], lookup_failed=False)["group"] == GROUP_PUBLICATION


def test_background_citation_without_pmid_does_not_count():
    trial = make_trial(registry_refs=[
        {"pmid": None, "type": "BACKGROUND", "citation": "Asthma fact sheet."}
    ])
    assert classify_trial(trial, [], lookup_failed=False)["group"] == GROUP_NONE


# --- Protocols and other papers that are not results -------------------------

def test_protocol_publication_type_is_not_results():
    paper = make_paper(pub_types=["Journal Article", "Clinical Trial Protocol"])
    assert classify_trial(make_trial(), [paper], lookup_failed=False)["group"] == GROUP_NONE


def test_protocol_title_is_not_results():
    paper = make_paper(title="Drug X for asthma: study protocol for a randomised trial")
    assert classify_trial(make_trial(), [paper], lookup_failed=False)["group"] == GROUP_NONE


def test_rationale_and_design_title_is_not_results():
    paper = make_paper(title="The DRUG-X trial: rationale and design")
    counts, _ = is_results_paper(paper, "2020-06-30")
    assert counts is False


def test_word_protocol_alone_does_not_exclude_a_results_paper():
    # "per-protocol analysis" is normal wording in a results paper.
    paper = make_paper(title="Drug X in asthma: intention-to-treat and per-protocol analysis")
    counts, _ = is_results_paper(paper, "2020-06-30")
    assert counts is True


def test_review_is_not_results():
    paper = make_paper(pub_types=["Journal Article", "Systematic Review"])
    counts, _ = is_results_paper(paper, "2020-06-30")
    assert counts is False


def test_paper_published_before_completion_is_not_results():
    paper = make_paper(pub_date="2019/01/01 00:00")
    assert classify_trial(make_trial(), [paper], lookup_failed=False)["group"] == GROUP_NONE


def test_paper_in_same_month_as_completion_still_counts():
    # Completion "2020-06" and paper "2020 Jun": we can't tell which came
    # first, so we give the paper the benefit of the doubt.
    trial = make_trial(primary_completion_date="2020-06")
    paper = make_paper(pub_date="2020/06/01 00:00")
    assert classify_trial(trial, [paper], lookup_failed=False)["group"] == GROUP_PUBLICATION


# --- Group 3 and "could not check" ------------------------------------------

def test_nothing_found_goes_in_group_3():
    assert classify_trial(make_trial(), [], lookup_failed=False)["group"] == GROUP_NONE


def test_failed_lookup_is_never_no_results():
    result = classify_trial(make_trial(), [], lookup_failed=True)
    assert result["group"] == GROUP_UNCHECKED


def test_failed_lookup_with_only_a_protocol_is_could_not_check():
    paper = make_paper(pub_types=["Clinical Trial Protocol"])
    result = classify_trial(make_trial(), [paper], lookup_failed=True)
    assert result["group"] == GROUP_UNCHECKED


def test_no_wording_says_unpublished_or_blames_anyone():
    # Collect every reason the rules can give, and check the wording.
    trials_and_papers = [
        (make_trial(has_results=True), [], False),
        (make_trial(), [make_paper()], False),
        (make_trial(), [], False),
        (make_trial(), [make_paper(pub_types=["Review"])], False),
        (make_trial(), [], True),
    ]
    for trial, papers, failed in trials_and_papers:
        result = classify_trial(trial, papers, failed)
        text = (result["group"] + " " + result["reason"]).lower()
        for banned in ["unpublished", "hidden", "hiding", "withheld", "buried"]:
            assert banned not in text


# --- Which trials are included ---------------------------------------------

def test_completed_interventional_old_trial_is_eligible():
    assert is_eligible(make_trial(), TODAY)[0] is True


def test_observational_trial_is_not_eligible():
    assert is_eligible(make_trial(study_type="OBSERVATIONAL"), TODAY)[0] is False


def test_terminated_trial_is_not_eligible():
    assert is_eligible(make_trial(status="TERMINATED"), TODAY)[0] is False


def test_trial_completed_11_months_ago_is_not_eligible():
    trial = make_trial(primary_completion_date="2026-01-15")
    assert is_eligible(trial, TODAY)[0] is False


def test_trial_completed_13_months_ago_is_eligible():
    trial = make_trial(primary_completion_date="2025-11-01")
    assert is_eligible(trial, TODAY)[0] is True


def test_month_only_date_in_the_borderline_month_is_not_eligible():
    # "2025-12" could mean 31 Dec 2025, which is less than 12 months ago.
    trial = make_trial(primary_completion_date="2025-12")
    assert is_eligible(trial, TODAY)[0] is False


def test_missing_completion_date_is_not_eligible():
    assert is_eligible(make_trial(primary_completion_date=None), TODAY)[0] is False


# --- Reading dates ----------------------------------------------------------

def test_parse_date_handles_the_shapes_the_apis_use():
    assert parse_date("2019-06-30") == date(2019, 6, 30)
    assert parse_date("2019-06") == date(2019, 6, 1)
    assert parse_date("2019-06", fill="end") == date(2019, 6, 30)
    assert parse_date("2019/06/30 00:00") == date(2019, 6, 30)
    assert parse_date("2019", fill="end") == date(2019, 12, 31)
    assert parse_date("") is None
    assert parse_date("not a date") is None


# --- Title matching -----------------------------------------------------------

from classify import normalize_title, title_search_words, titles_match

LONG_TITLE = "Vitamin D Regulates the Expression of Glucocorticoid Receptors in Blood of Severe Asthmatic Patients"


def test_normalize_title_ignores_case_and_punctuation():
    assert normalize_title("Vitamin D: A Trial.") == "vitamin d a trial"


def test_short_generic_title_is_not_searched():
    # Only 4 meaningful words: too generic to search safely.
    assert title_search_words("Pilot of Lifestyle and Asthma Intervention") == []


def test_long_title_gives_search_words_without_small_words():
    words = title_search_words(LONG_TITLE)
    assert "the" not in words and "of" not in words and "d" not in words
    assert "glucocorticoid" in words


def test_exact_title_match_ignores_case_and_full_stop():
    trial = make_trial(title=LONG_TITLE)
    assert titles_match(trial, LONG_TITLE.upper() + ".")


def test_official_title_can_match_too():
    trial = make_trial(title="Short name", official_title=LONG_TITLE)
    assert titles_match(trial, LONG_TITLE)


def test_similar_but_different_title_does_not_match():
    trial = make_trial(title=LONG_TITLE)
    assert not titles_match(trial, LONG_TITLE + ": a randomised trial")


def test_exact_title_paper_goes_in_group_2():
    trial = make_trial(title=LONG_TITLE)
    paper = make_paper(title=LONG_TITLE + ".", match_type="title", found_via="same title as the trial")
    assert classify_trial(trial, [paper], lookup_failed=False)["group"] == GROUP_PUBLICATION


def test_inexact_title_paper_does_not_count():
    trial = make_trial(title=LONG_TITLE)
    paper = make_paper(title="Vitamin D and glucocorticoid receptors in severe asthma: a review of patients' blood",
                       match_type="title")
    assert classify_trial(trial, [paper], lookup_failed=False)["group"] == GROUP_NONE


def test_exact_title_protocol_paper_still_does_not_count():
    trial = make_trial(title=LONG_TITLE)
    paper = make_paper(title=LONG_TITLE, match_type="title", pub_types=["Clinical Trial Protocol"])
    assert classify_trial(trial, [paper], lookup_failed=False)["group"] == GROUP_NONE


def test_exact_title_paper_before_completion_does_not_count():
    trial = make_trial(title=LONG_TITLE)
    paper = make_paper(title=LONG_TITLE, match_type="title", pub_date="2018/01/01 00:00")
    assert classify_trial(trial, [paper], lookup_failed=False)["group"] == GROUP_NONE
