"""Tests for the error-rate counting in score_checks.py."""

from classify import GROUP_NONE, GROUP_PUBLICATION, GROUP_REGISTRY, GROUP_UNCHECKED
from score_checks import score


def row(script_group, your_group):
    return {"nct_id": "NCT0", "script_group": script_group, "your_group": your_group}


def test_counts_mistakes_and_error_rate():
    result = score([
        row(GROUP_REGISTRY, "1"),       # right
        row(GROUP_NONE, "2"),           # wrong: missed a paper
        row(GROUP_PUBLICATION, "2"),    # right
        row(GROUP_PUBLICATION, "3"),    # wrong: counted a paper that isn't results
    ])
    assert result["rows_compared"] == 4
    assert result["mistakes"] == 2
    assert result["error_rate"] == 0.5
    assert result["said_no_results_but_results_exist"] == 1


def test_blank_and_could_not_check_rows_are_not_counted():
    result = score([row(GROUP_NONE, ""), row(GROUP_UNCHECKED, "2"), row(GROUP_NONE, "3")])
    assert result["rows_compared"] == 1
    assert result["mistakes"] == 0
    assert result["rows_left_blank"] == 1
    assert result["script_could_not_check"] == 1


def test_accepts_full_label_and_spaces():
    result = score([row(GROUP_NONE, f" {GROUP_NONE} "), row(GROUP_NONE, " 3 ")])
    assert result["mistakes"] == 0
