"""Messier data than the sample: broken links, conflicting duplicates, bad dates, malformed requests.

These tests edit a private copy of data/ to prove the rules are generic, not tied to the sample ids.
"""

import pytest

from conftest import edit_json, error_code, make_api, ok


def _student(records, student_id):
    return next(r for r in records if r["student_id"] == student_id)


def test_one_sided_parent_link_is_not_trusted(messy_data, tmp_path):
    # students.json claims P001 is ST002's parent, but parents.json does not agree.
    edit_json(messy_data / "students.json", lambda rs: _student(rs, "ST002")["parent_ids"].append("P001"))
    api = make_api(messy_data, tmp_path / "state")
    assert error_code(api.call("get_roadmap", "P001", "parent", student_id="ST002")) == "forbidden"
    assert [s["student_id"] for s in ok(api.call("list_students", "P001", "parent"))["students"]] == ["ST001"]


def test_one_sided_coach_link_is_not_trusted(messy_data, tmp_path):
    edit_json(messy_data / "coaches.json", lambda rs: rs[0]["student_ids"].append("ST003"))  # C01 claims ST003
    api = make_api(messy_data, tmp_path / "state")
    assert error_code(api.call("list_sessions", "C01", "coach", student_id="ST003")) == "forbidden"


def test_escalation_refused_when_coach_link_is_missing(messy_data, tmp_path):
    edit_json(messy_data / "students.json", lambda rs: _student(rs, "ST009").update(coach_id=None))
    api = make_api(messy_data, tmp_path / "state")
    response = api.call("escalate_to_coach", "P009", "parent", student_id="ST009", reason="other", summary="x")
    assert error_code(response) == "not_found"
    assert api.actions() == []


def test_escalation_refused_when_coach_link_is_contradictory(messy_data, tmp_path):
    # Student says C02, but C02's list no longer includes ST009: ambiguous, so no task.
    def drop(rs):
        next(c for c in rs if c["coach_id"] == "C02")["student_ids"].remove("ST009")
    edit_json(messy_data / "coaches.json", drop)
    api = make_api(messy_data, tmp_path / "state")
    assert error_code(api.call("escalate_to_coach", "P009", "parent", student_id="ST009",
                               reason="other", summary="x")) == "not_found"
    assert api.actions() == []


def test_conflicting_duplicate_session_is_treated_as_unavailable(messy_data, tmp_path):
    def duplicate(rs):
        clash = dict(next(r for r in rs if r["session_id"] == "S005"))
        clash["start"] = "2026-12-30T10:00:00+05:30"
        rs.append(clash)
    edit_json(messy_data / "sessions.json", duplicate)
    api = make_api(messy_data, tmp_path / "state")
    sessions = ok(api.call("list_sessions", "P014", "parent", student_id="ST014"))["sessions"]
    assert "S005" not in [s["session_id"] for s in sessions]
    assert error_code(api.call("reschedule_session", "P014", "parent", session_id="S005",
                               new_datetime="2026-12-28T17:30:00+05:30")) == "not_found"


def test_conflicting_duplicate_student_is_inaccessible(messy_data, tmp_path):
    def duplicate(rs):
        twin = dict(_student(rs, "ST001"))
        twin["parent_ids"] = ["P002"]
        rs.append(twin)
    edit_json(messy_data / "students.json", duplicate)
    api = make_api(messy_data, tmp_path / "state")
    for caller, role in [("P001", "parent"), ("P002", "parent"), ("C01", "coach")]:
        assert error_code(api.call("get_roadmap", caller, role, student_id="ST001")) == "not_found"


def test_session_with_malformed_or_naive_start_is_skipped(messy_data, tmp_path):
    def corrupt(rs):
        next(r for r in rs if r["session_id"] == "S001")["start"] = "22/12/2026 6pm"
        next(r for r in rs if r["session_id"] == "S016")["start"] = "2027-01-05T17:30:00"  # no offset
    edit_json(messy_data / "sessions.json", corrupt)
    api = make_api(messy_data, tmp_path / "state")
    assert ok(api.call("list_sessions", "ST001", "teen", student_id="ST001", status="upcoming"))["sessions"] == []


def test_progress_entry_with_unparseable_date_is_dropped(messy_data, tmp_path):
    edit_json(messy_data / "progress_logs.json", lambda rs: rs[0].update(date="sometime in Nov"))
    api = make_api(messy_data, tmp_path / "state")
    assert "L001" not in [e["log_id"] for e in ok(api.call("get_progress", "ST001", "teen", student_id="ST001"))["entries"]]


def test_student_with_no_sessions_or_progress_gets_empty_lists(messy_data, tmp_path):
    edit_json(messy_data / "sessions.json", lambda rs: [r for r in rs if r["student_id"] != "ST015"])
    api = make_api(messy_data, tmp_path / "state")
    assert ok(api.call("list_sessions", "P015", "parent", student_id="ST015"))["sessions"] == []
    assert ok(api.call("get_progress", "P015", "parent", student_id="ST015"))["entries"] == []


def test_internal_faq_with_unknown_audience_is_hidden_from_everyone(messy_data, tmp_path):
    edit_json(messy_data / "faqs.json", lambda rs: rs[0].update(audience="board_only"))
    api = make_api(messy_data, tmp_path / "state")
    for caller, role in [("P001", "parent"), ("C01", "coach")]:
        results = ok(api.call("search_faqs", caller, role, query="what is the alcovia programme"))["results"]
        assert "F001" not in [r["faq_id"] for r in results]


# ---- malformed requests against the real data ---------------------------------


def test_unknown_student_is_not_found(api):
    assert error_code(api.call("get_roadmap", "C01", "coach", student_id="ST999")) == "not_found"


@pytest.mark.parametrize("tool", ["get_roadmap", "list_sessions", "get_progress", "log_feedback"])
def test_missing_student_id_asks_for_clarification(api, tool):
    # Even a parent of two children must say which one; we never pick for them.
    assert error_code(api.call(tool, "P004", "parent")) == "needs_clarification"


@pytest.mark.parametrize("args", [["ST001"], "ST001", 5])
def test_args_must_be_an_object(api, args):
    assert error_code(api.raw("get_roadmap", {"caller_id": "ST001", "role": "teen", "args": args})) == "invalid_request"


def test_wrong_argument_types(api):
    assert error_code(api.call("get_roadmap", "ST001", "teen", student_id=1)) == "invalid_request"
    assert error_code(api.call("list_sessions", "ST001", "teen", student_id="ST001", status=["upcoming"])) == "invalid_request"


def test_unknown_argument_is_rejected(api):
    assert error_code(api.call("list_sessions", "ST001", "teen", student_id="ST001", limit="5")) == "invalid_request"


def test_null_optional_argument_is_treated_as_absent(api):
    data = ok(api.call("list_sessions", "ST001", "teen", student_id="ST001", status=None))
    assert len(data["sessions"]) == 5


def test_non_json_body(api):
    response = api.client.post("/tools/list_students", data="not json", content_type="application/json")
    assert response.status_code == 200
    assert error_code(response.get_json()) == "invalid_request"


def test_json_body_without_content_type_header_is_accepted(api):
    body = '{"caller_id": "P001", "role": "parent", "args": {}}'
    response = api.client.post("/tools/list_students", data=body)
    assert [s["student_id"] for s in ok(response.get_json())["students"]] == ["ST001"]


def test_missing_args_key_means_no_args(api):
    assert ok(api.raw("list_students", {"caller_id": "P004", "role": "parent"}))["students"]


def test_unknown_tool_and_route(api):
    assert error_code(api.call("delete_student", "C01", "coach")) == "not_found"
    assert error_code(api.client.get("/nope").get_json()) == "not_found"
    assert error_code(api.client.get("/tools/list_students").get_json()) == "invalid_request"


def test_empty_search_query_asks_for_clarification(api):
    assert error_code(api.call("search_faqs", "ST001", "teen", query="  ")) == "needs_clarification"
