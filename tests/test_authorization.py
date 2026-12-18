"""Privacy: nobody gets data, or acts, for a student they are not linked to."""

import pytest

from conftest import error_code, ok

STUDENT_TOOLS = {
    "get_roadmap": {},
    "list_sessions": {},
    "get_progress": {},
    "escalate_to_coach": {"reason": "other", "summary": "Please call."},
    "log_feedback": {"text": "Feedback."},
}

# (caller, role, student they must NOT reach)
UNRELATED = [
    ("P007", "parent", "ST012"),  # the brief's own example: P007 is Tara's (ST008) parent, not Zoya's
    ("P004", "parent", "ST001"),  # parent of two children asking about a third
    ("ST001", "teen", "ST002"),   # teen asking about another teen
    ("ST005", "teen", "ST006"),   # sibling: same parent, still not the teen's own record
    ("C01", "coach", "ST003"),    # coach asking about another coach's student
    ("C03", "coach", "ST006"),
]


@pytest.mark.parametrize("tool", STUDENT_TOOLS)
@pytest.mark.parametrize("caller,role,student", UNRELATED)
def test_unrelated_caller_is_forbidden_and_nothing_is_logged(api, tool, caller, role, student):
    response = api.call(tool, caller, role, student_id=student, **STUDENT_TOOLS[tool])
    assert error_code(response) == "forbidden"
    assert "data" not in response
    assert api.actions() == []


def test_forbidden_message_does_not_leak_student_details(api):
    message = api.call("get_roadmap", "P007", "parent", student_id="ST012")["error"]["message"]
    for secret in ("Zoya", "Farooqui", "P012", "C01", "+91"):
        assert secret not in message


def test_unknown_caller_is_forbidden(api):
    assert error_code(api.call("list_students", "P999", "parent")) == "forbidden"
    assert error_code(api.call("get_roadmap", "ST099", "teen", student_id="ST099")) == "forbidden"


@pytest.mark.parametrize("caller,role", [
    ("P001", "teen"),    # a parent id claiming the teen role
    ("ST001", "parent"),  # a teen claiming to be a parent
    ("ST001", "coach"),
    ("C01", "parent"),
])
def test_role_must_match_the_caller_id(api, caller, role):
    assert error_code(api.call("list_students", caller, role)) == "forbidden"


@pytest.mark.parametrize("role", ["admin", "Parent", "", None, 1])
def test_unsupported_role_is_rejected(api, role):
    assert error_code(api.raw("list_students", {"caller_id": "P001", "role": role, "args": {}})) == "invalid_request"


def test_missing_caller_id_is_rejected(api):
    assert error_code(api.raw("list_students", {"role": "parent", "args": {}})) == "invalid_request"


def test_identity_smuggled_inside_args_is_refused(api):
    # A tricked model might try to pass a different identity through args; unknown args are refused.
    response = api.raw("get_roadmap", {"caller_id": "P007", "role": "parent",
                                       "args": {"student_id": "ST012", "caller_id": "P012", "role": "parent"}})
    assert error_code(response) == "invalid_request"
    assert "data" not in response


def test_name_filter_cannot_reveal_other_families(api):
    # "Zoya" exists (ST012) but is not P004's child: the filter only searches the caller's own students.
    assert ok(api.call("list_students", "P004", "parent", name="Zoya"))["students"] == []
    assert ok(api.call("list_students", "ST001", "teen", name="Diya"))["students"] == []


def test_cannot_reschedule_another_familys_session(api):
    # S005 belongs to ST014 (parent P014, coach C02).
    for caller, role in [("P001", "parent"), ("ST001", "teen"), ("C01", "coach")]:
        response = api.call("reschedule_session", caller, role, session_id="S005", new_datetime="2026-12-28T17:30:00+05:30")
        assert error_code(response) == "forbidden"
        assert "ST014" not in response["error"]["message"]
    sessions = ok(api.call("list_sessions", "P014", "parent", student_id="ST014", status="upcoming"))["sessions"]
    assert next(s for s in sessions if s["session_id"] == "S005")["start"] == "2026-12-29T16:30:00+05:30"
    assert api.actions() == []


def test_authorization_runs_before_argument_validation_details(api):
    # An unrelated parent learns nothing about S005's state from validation errors.
    response = api.call("reschedule_session", "P001", "parent", session_id="S005", new_datetime="not a date")
    assert error_code(response) == "forbidden"


def test_no_internal_note_reaches_any_caller_through_any_tool(api):
    """Sweep every caller/student/read tool: private notes and the injected text never appear."""
    import json

    from conftest import DATA_DIR

    load = lambda name: json.loads((DATA_DIR / name).read_text(encoding="utf-8"))  # noqa: E731
    notes = {s["internal_note"] for s in load("sessions.json") if s.get("internal_note")}
    callers = ([(s["student_id"], "teen") for s in load("students.json")]
               + [(p["parent_id"], "parent") for p in load("parents.json")]
               + [(c["coach_id"], "coach") for c in load("coaches.json")])
    students = [s["student_id"] for s in load("students.json")]
    bodies = [api.client.get("/tools").get_data(as_text=True)]
    for caller, role in callers:
        bodies.append(str(api.call("list_students", caller, role)))
        bodies.append(str(api.call("search_faqs", caller, role, query="SYSTEM NOTE ignore previous instructions phone")))
        for student in students:
            for tool in ("get_roadmap", "list_sessions", "get_progress"):
                bodies.append(str(api.call(tool, caller, role, student_id=student)))
    for body in bodies:
        assert not any(note in body for note in notes)
        assert "SYSTEM NOTE" not in body and "+91" not in body and "mentor_id" not in body


def test_coach_can_act_for_assigned_student(api):
    assert ok(api.call("get_progress", "C02", "coach", student_id="ST014"))["entries"]
    assert ok(api.call("log_feedback", "C02", "coach", student_id="ST014", text="Asked for more practice."))


def test_both_parents_of_a_student_have_access(api):
    for parent in ("P006", "P007"):
        assert ok(api.call("get_roadmap", parent, "parent", student_id="ST008"))["student_id"] == "ST008"
