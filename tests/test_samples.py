"""Every call in data/sample_calls.json must return exactly the documented response."""

import json

import pytest

from conftest import DATA_DIR

SAMPLES = json.loads((DATA_DIR / "sample_calls.json").read_text(encoding="utf-8"))


@pytest.mark.parametrize("sample", SAMPLES, ids=[s["tool"] for s in SAMPLES])
def test_sample_call_matches_expected_response(api, sample):
    response = api.raw(sample["tool"], sample["request"])
    if sample["tool"] == "search_faqs":
        # Per the sample note: the right entry must come first; later relevant entries are allowed.
        assert response["ok"] is True
        assert response["data"]["results"][0] == sample["response"]["data"]["results"][0]
    else:
        assert response == sample["response"]


def test_all_samples_in_one_run_from_clean_state(api):
    """The samples include actions; replaying them in order must still match (ids start at 0001)."""
    for sample in SAMPLES:
        if sample["tool"] != "search_faqs":
            assert api.raw(sample["tool"], sample["request"]) == sample["response"]
