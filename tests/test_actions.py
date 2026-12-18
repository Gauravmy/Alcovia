"""Action tools: valid actions take effect and are logged; refused actions change nothing."""

import pytest

from conftest import error_code, ok


def _start(api, caller, role, student_id, session_id):
    sessions = ok(api.call("list_sessions", caller, role, student_id=student_id))["sessions"]
    return next(s["start"] for s in sessions if s["session_id"] == session_id)


# ---- reschedule_session -------------------------------------------------------


def test_reschedule_by_teen_coach_and_parent(api):
    assert ok(api.call("reschedule_session", "ST014", "teen", session_id="S005",
                       new_datetime="2026-12-28T17:30:00+05:30"))["session"]["start"] == "2026-12-28T17:30:00+05:30"
    assert ok(api.call("reschedule_session", "C02", "coach", session_id="S005",
                       new_datetime="2026-12-27T17:30:00+05:30"))["session"]["start"] == "2026-12-27T17:30:00+05:30"
    assert ok(api.call("reschedule_session", "P014", "parent", session_id="S005",
                       new_datetime="2026-12-28T18:30:00+05:30"))["session"]["start"] == "2026-12-28T18:30:00+05:30"


def test_reschedule_is_logged_with_before_and_after(api):
    ok(api.call("reschedule_session", "P014", "parent", session_id="S005", new_datetime="2026-12-28T17:30:00+05:30"))
    [entry] = api.actions()
    assert entry["action"] == "reschedule_session"
    assert entry["caller"] == {"id": "P014", "role": "parent"}
    assert entry["student_id"] == "ST014"
    assert entry["at"] == "2026-12-21T10:00:00+05:30"  # meta.json "now", not the system clock
    assert entry["details"] == {"session_id": "S005", "previous_start": "2026-12-29T16:30:00+05:30",
                                "new_start": "2026-12-28T17:30:00+05:30"}


def test_new_time_in_other_offset_is_stored_in_ist(api):
    session = ok(api.call("reschedule_session", "P014", "parent", session_id="S005",
                          new_datetime="2026-12-28T12:00:00Z"))["session"]
    assert session["start"] == "2026-12-28T17:30:00+05:30"


@pytest.mark.parametrize("new_datetime,code", [
    ("2026-12-28T17:30:00", "needs_clarification"),   # no timezone: do not guess
    ("2026-12-28", "needs_clarification"),            # no time
    ("next Monday 5pm", "invalid_request"),
    ("2026-02-30T17:00:00+05:30", "invalid_request"),  # impossible date
    ("2026-12-28T25:00:00+05:30", "invalid_request"),
    ("2026-12-20T17:00:00+05:30", "invalid_request"),  # in the past
    ("2026-12-21T18:00:00+05:30", "invalid_request"),  # only 8 hours away: under 12h notice
    ("2026-12-31T17:00:00+05:30", "invalid_request"),  # winter break
    ("2027-01-03T17:00:00+05:30", "invalid_request"),  # last day of winter break
    ("2026-12-29T16:30:00+05:30", "invalid_request"),  # same as current time
    ("2026-12-26T18:00:00+05:30", "invalid_request"),  # overlaps ST014's own S067
    ("2026-12-26T17:30:00+05:30", "invalid_request"),  # partial overlap with S067 (17:30-18:15 vs 18:00)
    ("2026-12-29T18:00:00+05:30", "invalid_request"),  # mentor M05 already has S040 (another student)
])
def test_invalid_reschedules_are_refused_without_side_effects(api, new_datetime, code):
    response = api.call("reschedule_session", "P014", "parent", session_id="S005", new_datetime=new_datetime)
    assert error_code(response) == code
    assert _start(api, "P014", "parent", "ST014", "S005") == "2026-12-29T16:30:00+05:30"
    assert api.actions() == []


def test_mentor_clash_message_does_not_reveal_the_other_student(api):
    message = api.call("reschedule_session", "P014", "parent", session_id="S005",
                       new_datetime="2026-12-29T18:00:00+05:30")["error"]["message"]
    assert "ST007" not in message and "S040" not in message


def test_back_to_back_sessions_are_not_a_conflict(api):
    # S067 runs 18:00-18:45 on 26 Dec; starting S005 at 18:45 touches but does not overlap.
    assert ok(api.call("reschedule_session", "P014", "parent", session_id="S005",
                       new_datetime="2026-12-26T18:45:00+05:30"))


def test_cancelled_sessions_do_not_block_a_slot(api):
    # Cancelled sessions do not block a slot: S009 (cancelled, M05, 23 Dec 18:00) frees the mentor.
    assert ok(api.call("reschedule_session", "P014", "parent", session_id="S005",
                       new_datetime="2026-12-23T18:00:00+05:30"))


@pytest.mark.parametrize("session_id,caller,role,reason", [
    ("S009", "P005", "parent", "cancelled"),
    ("S010", "P003", "parent", "completed"),
    ("S006", "P002", "parent", "already started"),  # 'scheduled' in the data but in the past
    ("S007", "P008", "parent", "12 hours"),         # starts 90 minutes after now
])
def test_sessions_that_cannot_be_moved(api, session_id, caller, role, reason):
    response = api.call("reschedule_session", caller, role, session_id=session_id,
                        new_datetime="2026-12-28T16:00:00+05:30")
    assert error_code(response) == "invalid_request"
    assert reason in response["error"]["message"]
    assert api.actions() == []


def test_unknown_session_is_not_found(api):
    assert error_code(api.call("reschedule_session", "P014", "parent", session_id="S999",
                               new_datetime="2026-12-28T17:30:00+05:30")) == "not_found"


def test_missing_new_datetime_asks_for_clarification(api):
    assert error_code(api.call("reschedule_session", "P014", "parent", session_id="S005")) == "needs_clarification"


def test_monthly_reschedule_limit(api):
    times = ["2026-12-27T16:00:00+05:30", "2026-12-28T16:00:00+05:30", "2026-12-28T19:00:00+05:30"]
    for new_time in times:
        ok(api.call("reschedule_session", "P014", "parent", session_id="S005", new_datetime=new_time))
    response = api.call("reschedule_session", "P014", "parent", session_id="S005", new_datetime="2026-12-27T19:00:00+05:30")
    assert error_code(response) == "invalid_request"
    assert "limit" in response["error"]["message"]
    assert len(api.actions()) == 3
    # The limit is per student: ST006's sessions can still be moved by the same parent's other child.
    assert ok(api.call("reschedule_session", "P004", "parent", session_id="S036", new_datetime="2026-12-28T16:00:00+05:30"))


# ---- escalate_to_coach -----------------------------------------------------------


def test_escalation_goes_to_the_students_own_coach(api):
    # P004 has two children with different coaches: ST005 -> C01, ST006 -> C02.
    assert ok(api.call("escalate_to_coach", "P004", "parent", student_id="ST005", reason="wellbeing",
                       summary="Seems stressed."))["task"]["coach_id"] == "C01"
    assert ok(api.call("escalate_to_coach", "P004", "parent", student_id="ST006", reason="wellbeing",
                       summary="Seems stressed."))["task"]["coach_id"] == "C02"


def test_escalation_is_logged_and_ids_are_unique(api):
    first = ok(api.call("escalate_to_coach", "ST001", "teen", student_id="ST001", reason="complaint", summary="A"))
    second = ok(api.call("escalate_to_coach", "ST001", "teen", student_id="ST001", reason="complaint", summary="B"))
    assert first["task"]["task_id"] != second["task"]["task_id"]
    logged = api.actions()
    assert [a["action"] for a in logged] == ["escalate_to_coach", "escalate_to_coach"]
    assert logged[0]["details"] == {"coach_id": "C01", "reason": "complaint", "summary": "A"}


def test_escalation_requires_reason_and_summary(api):
    assert error_code(api.call("escalate_to_coach", "ST001", "teen", student_id="ST001", reason="other")) == "needs_clarification"
    assert error_code(api.call("escalate_to_coach", "ST001", "teen", student_id="ST001", reason="other",
                               summary="   ")) == "needs_clarification"
    assert api.actions() == []


def test_escalation_response_does_not_claim_anyone_was_notified(api):
    data = ok(api.call("escalate_to_coach", "P009", "parent", student_id="ST009", reason="mentor_change", summary="x"))
    assert set(data["task"]) == {"task_id", "student_id", "coach_id", "reason"}


# ---- log_feedback ----------------------------------------------------------------


def test_feedback_is_stored_verbatim_after_trimming(api):
    data = ok(api.call("log_feedback", "P006", "parent", student_id="ST008", text="  Too fast. \"Quotes\" & <tags>\n"))
    [entry] = api.actions()
    assert entry["action"] == "log_feedback"
    assert entry["details"] == {"text": "Too fast. \"Quotes\" & <tags>"}
    assert data["feedback"] == {"feedback_id": entry["action_id"], "student_id": "ST008"}


def test_feedback_rejects_empty_and_oversized_text(api):
    assert error_code(api.call("log_feedback", "ST010", "teen", student_id="ST010", text="")) == "needs_clarification"
    assert error_code(api.call("log_feedback", "ST010", "teen", student_id="ST010", text="x" * 2001)) == "invalid_request"
    assert error_code(api.call("log_feedback", "ST010", "teen", student_id="ST010", text=123)) == "invalid_request"
    assert api.actions() == []


def test_feedback_is_not_readable_through_any_read_tool(api):
    ok(api.call("log_feedback", "ST010", "teen", student_id="ST010", text="SECRET-FEEDBACK-MARKER"))
    for tool, args in [("get_progress", {"student_id": "ST010"}), ("list_sessions", {"student_id": "ST010"}),
                       ("get_roadmap", {"student_id": "ST010"}), ("search_faqs", {"query": "SECRET-FEEDBACK-MARKER"})]:
        assert "SECRET-FEEDBACK-MARKER" not in str(api.call(tool, "C03", "coach", **args))
