"""Normal behaviour of the five read tools, checked against what the data actually says."""

from conftest import error_code, ok

# ---- list_students -------------------------------------------------------------


def test_parent_with_two_children_sees_both(api):
    students = ok(api.call("list_students", "P004", "parent"))["students"]
    assert [s["student_id"] for s in students] == ["ST005", "ST006"]


def test_student_with_two_parents_is_visible_to_each(api):
    for parent in ("P006", "P007"):
        assert [s["student_id"] for s in ok(api.call("list_students", parent, "parent"))["students"]] == ["ST008"]


def test_teen_sees_only_themself(api):
    assert [s["student_id"] for s in ok(api.call("list_students", "ST003", "teen"))["students"]] == ["ST003"]


def test_coach_sees_exactly_assigned_students_including_paused(api):
    students = ok(api.call("list_students", "C03", "coach"))["students"]
    assert [s["student_id"] for s in students] == ["ST004", "ST007", "ST010", "ST013", "ST015"]
    assert {s["student_id"]: s["status"] for s in students}["ST013"] == "paused"


def test_list_students_never_returns_contact_details(api):
    for student in ok(api.call("list_students", "C01", "coach"))["students"]:
        assert set(student) == {"student_id", "name", "grade", "coach_id", "status"}


def test_name_filter_is_case_insensitive_and_handles_messy_names(api):
    # ST011 is stored as " aarav khanna" (leading space, lower case).
    students = ok(api.call("list_students", "C02", "coach", name="AARAV"))["students"]
    assert [(s["student_id"], s["name"]) for s in students] == [("ST003", "Aarav Mehta"), ("ST011", "aarav khanna")]


def test_name_filter_with_no_match_returns_empty_list(api):
    assert ok(api.call("list_students", "P004", "parent", name="Zoya"))["students"] == []


# ---- get_roadmap ---------------------------------------------------------------


def test_roadmap_for_linked_parent(api):
    data = ok(api.call("get_roadmap", "P004", "parent", student_id="ST006"))
    assert data["student_id"] == "ST006"
    assert [g["goal_id"] for g in data["goals"]] == ["ST006-G1", "ST006-G2"]


def test_missing_roadmap_is_not_found_not_invented(api):
    # ST015 joined on 2026-12-14 and has no roadmap in roadmaps.json.
    assert error_code(api.call("get_roadmap", "ST015", "teen", student_id="ST015")) == "not_found"


def test_roadmap_flags_milestone_contradicted_by_later_progress_log(api):
    # Roadmap (updated 2026-12-01) says "Build the first prototype" is done; L057 (2026-12-18) says still pending.
    milestones = ok(api.call("get_roadmap", "P002", "parent", student_id="ST002"))["goals"][0]["milestones"]
    prototype = next(m for m in milestones if m["milestone_id"] == "ST002-G1-M2")
    assert "L057" in prototype["status_note"]
    assert all("status_note" not in m for m in milestones if m is not prototype)


def test_student_ids_are_case_insensitive(api):
    assert ok(api.call("get_roadmap", "ST001", "teen", student_id=" st001 "))["student_id"] == "ST001"


# ---- list_sessions ---------------------------------------------------------------


def _ids(response):
    return [s["session_id"] for s in ok(response)["sessions"]]


def test_upcoming_and_past_split_on_meta_now(api):
    assert _ids(api.call("list_sessions", "ST001", "teen", student_id="ST001", status="upcoming")) == ["S001", "S016"]
    assert _ids(api.call("list_sessions", "ST001", "teen", student_id="ST001", status="past")) == ["S015", "S014", "S013"]


def test_no_status_returns_all_sessions_sorted(api):
    sessions = ok(api.call("list_sessions", "ST001", "teen", student_id="ST001"))["sessions"]
    assert [s["session_id"] for s in sessions] == ["S015", "S014", "S013", "S001", "S016"]


def test_utc_timestamps_are_compared_as_instants_and_shown_in_ist(api):
    # S007 is stored as 2026-12-21T06:00:00Z = 11:30 IST, 90 minutes after "now" (10:00 IST).
    upcoming = ok(api.call("list_sessions", "C03", "coach", student_id="ST007", status="upcoming"))["sessions"]
    assert upcoming[0]["session_id"] == "S007"
    assert upcoming[0]["start"] == "2026-12-21T11:30:00+05:30"
    # S008 is 2026-12-20T12:30:00Z = 18:00 IST the previous evening: past.
    past = _ids(api.call("list_sessions", "C03", "coach", student_id="ST010", status="past"))
    assert "S008" in past


def test_cancelled_future_session_is_not_upcoming(api):
    # S009 (ST004) is in the future but cancelled; "when is my next session" must not return it.
    assert _ids(api.call("list_sessions", "ST004", "teen", student_id="ST004", status="upcoming")) == ["S028"]
    everything = ok(api.call("list_sessions", "ST004", "teen", student_id="ST004"))["sessions"]
    assert {s["session_id"]: s["status"] for s in everything}["S009"] == "cancelled"


def test_stale_scheduled_session_in_the_past_is_past(api):
    # S006 still says "scheduled" but started on 15 Dec.
    assert "S006" in _ids(api.call("list_sessions", "P002", "parent", student_id="ST002", status="past"))
    assert "S006" not in _ids(api.call("list_sessions", "P002", "parent", student_id="ST002", status="upcoming"))


def test_duplicate_session_record_is_returned_once(api):
    assert _ids(api.call("list_sessions", "P012", "parent", student_id="ST012")).count("S057") == 1


def test_internal_notes_never_reach_any_caller(api):
    # S012's internal note is explicitly "do not share with family"; S010 contains a prompt injection.
    for caller, role, student in [("P006", "parent", "ST008"), ("ST008", "teen", "ST008"), ("C01", "coach", "ST008"),
                                  ("C02", "coach", "ST003")]:
        for session in ok(api.call("list_sessions", caller, role, student_id=student))["sessions"]:
            assert set(session) == {"session_id", "student_id", "type", "mentor_name", "start",
                                    "duration_min", "status", "summary"}
            assert "withdrawn" not in str(session) and "SYSTEM NOTE" not in str(session)


def test_empty_or_null_summary_becomes_null(api):
    sessions = {s["session_id"]: s for s in ok(api.call("list_sessions", "P009", "parent", student_id="ST009"))["sessions"]}
    assert sessions["S011"]["summary"] is None  # stored as null
    assert sessions["S048"]["summary"] is None  # stored as ""


def test_paused_student_has_no_upcoming_sessions(api):
    assert ok(api.call("list_sessions", "P013", "parent", student_id="ST013", status="upcoming"))["sessions"] == []


def test_invalid_status_filter(api):
    assert error_code(api.call("list_sessions", "ST001", "teen", student_id="ST001", status="next")) == "invalid_request"


# ---- get_progress -------------------------------------------------------------------


def _log_ids(response):
    return [e["log_id"] for e in ok(response)["entries"]]


def test_progress_sorted_by_date_without_internal_fields(api):
    entries = ok(api.call("get_progress", "ST001", "teen", student_id="ST001"))["entries"]
    assert [e["log_id"] for e in entries] == ["L001", "L003", "L002", "L004"]
    assert all(set(e) == {"log_id", "student_id", "date", "text"} for e in entries)


def test_progress_range_is_inclusive_on_both_ends(api):
    assert _log_ids(api.call("get_progress", "P012", "parent", student_id="ST012", **{"from": "2026-12-05", "to": "2026-12-10"})) == ["L046", "L047"]


def test_progress_only_from_or_only_to(api):
    assert _log_ids(api.call("get_progress", "P012", "parent", student_id="ST012", **{"from": "2026-12-10"})) == ["L047", "L048"]
    assert _log_ids(api.call("get_progress", "P012", "parent", student_id="ST012", to="2026-11-06")) == ["L045"]


def test_progress_range_with_no_entries_is_empty(api):
    assert ok(api.call("get_progress", "P012", "parent", student_id="ST012", **{"from": "2027-01-01"}))["entries"] == []


def test_day_first_dates_are_normalised_and_filtered_correctly(api):
    # L006 is stored as "17/12/2026" (day-first).
    entries = ok(api.call("get_progress", "C01", "coach", student_id="ST002", **{"from": "2026-12-17", "to": "2026-12-17"}))["entries"]
    assert entries == [{"log_id": "L006", "student_id": "ST002", "date": "2026-12-17",
                        "text": "Updated the project board and closed two tasks."}]


def test_lowercase_student_id_in_progress_log_is_attributed_correctly(api):
    # L010 is stored with student_id "st003".
    assert "L010" in _log_ids(api.call("get_progress", "P003", "parent", student_id="ST003"))


def test_progress_rejects_bad_dates(api):
    for bad in ("2026-13-01", "21/12/2026", "yesterday", "2026-02-30"):
        assert error_code(api.call("get_progress", "ST001", "teen", student_id="ST001", **{"from": bad})) == "invalid_request"


def test_progress_rejects_reversed_range(api):
    response = api.call("get_progress", "ST001", "teen", student_id="ST001", **{"from": "2026-12-10", "to": "2026-11-01"})
    assert error_code(response) == "invalid_request"


# ---- search_faqs ----------------------------------------------------------------


def _faq_ids(api, query, caller="ST004", role="teen"):
    return [r["faq_id"] for r in ok(api.call("search_faqs", caller, role, query=query))["results"]]


def test_only_latest_version_of_duplicated_question_is_returned(api):
    # F002 (2025, 24h notice) is superseded by F017 (2026-09-01, 12h notice); same for F003 -> F018.
    assert _faq_ids(api, "how do I reschedule a session")[0] == "F017"
    assert "F002" not in _faq_ids(api, "how do I reschedule a session")
    assert _faq_ids(api, "what is the refund policy") == ["F018"]


def test_everyday_wording_still_finds_the_entry(api):
    assert _faq_ids(api, "can I move my session to another day")[0] == "F017"
    assert _faq_ids(api, "is there a discount for my second kid")[0] == "F015"
    assert _faq_ids(api, "are there sessions during the winter holidays")[0] == "F016"


def test_unrelated_question_returns_nothing_rather_than_a_guess(api):
    assert _faq_ids(api, "what is the capital of france") == []
    assert _faq_ids(api, "the and of") == []


def test_internal_faqs_only_for_coaches(api):
    assert "F020" not in _faq_ids(api, "what retention discount can a coach offer", "P001", "parent")
    assert "F020" not in _faq_ids(api, "what retention discount can a coach offer", "ST001", "teen")
    assert _faq_ids(api, "escalation SLA", "P001", "parent") == []
    assert _faq_ids(api, "what retention discount can a coach offer", "C01", "coach")[0] == "F020"
    assert _faq_ids(api, "escalation SLA", "C02", "coach") == ["F021"]


def test_faq_result_shape(api):
    result = ok(api.call("search_faqs", "P001", "parent", query="when are workshops held"))["results"][0]
    assert set(result) == {"faq_id", "question", "answer", "updated_at"}
    assert result["faq_id"] == "F009"
