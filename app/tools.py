"""The eight tools. Each takes (store, caller, validated args) and returns the `data` payload.

Access checks are delegated to auth.py; every tool that touches a student calls
require_student_access before reading or writing anything.
"""

from datetime import timedelta

from . import faq_search
from .auth import (
    Caller,
    accessible_student_ids,
    assigned_coach_id,
    can_access_student,
    can_read_faq,
    require_student_access,
)
from .errors import FORBIDDEN, INVALID_REQUEST, NEEDS_CLARIFICATION, NOT_FOUND, ToolError
from .store import DataStore, normalize_id
from .timeutil import (
    DateFormatError,
    MissingTimeError,
    MissingTimezoneError,
    format_in_zone,
    parse_aware_datetime,
    parse_iso_date,
)

# Scheduling policy, from the most recent "How do I reschedule a session?" FAQ (F017, 2026-09-01;
# it supersedes F002) and the winter-break FAQ (F016).
MIN_NOTICE = timedelta(hours=12)
MAX_RESCHEDULES_PER_MONTH = 3
WINTER_BREAK = ((12, 30), (1, 3))  # (month, day) to (month, day), inclusive

ACTION_ID_PREFIX = {"reschedule_session": "R", "escalate_to_coach": "T", "log_feedback": "FB"}


# ---- shared helpers ---------------------------------------------------------


def _student_arg(store: DataStore, caller: Caller, args: dict) -> dict:
    return require_student_access(store, caller, normalize_id(args["student_id"]))


def _public_session(store: DataStore, session: dict) -> dict:
    """The family-safe view of a session. internal_note and mentor_id are never returned."""
    summary = session.get("summary_for_family")
    return {
        "session_id": session["session_id"],
        "student_id": session["student_id"],
        "type": session.get("type"),
        "mentor_name": session.get("mentor_name"),
        "start": format_in_zone(session["start_at"], store.zone),
        "duration_min": session.get("duration_min"),
        "status": session.get("status"),
        "summary": summary if isinstance(summary, str) and summary.strip() else None,
    }


def _session_end(session: dict):
    return session["start_at"] + timedelta(minutes=int(session.get("duration_min") or 0))


def _next_action_id(store: DataStore, action: str) -> str:
    count = sum(1 for record in store.read_actions() if record.get("action") == action)
    return f"{ACTION_ID_PREFIX[action]}-{count + 1:04d}"


def _action_record(store: DataStore, caller: Caller, action: str, student_id: str, details: dict) -> dict:
    return {
        "action_id": _next_action_id(store, action),
        "action": action,
        "at": store.now.isoformat(),
        "caller": {"id": caller.id, "role": caller.role},
        "student_id": student_id,
        "details": details,
    }


# ---- read tools ---------------------------------------------------------------


def list_students(store: DataStore, caller: Caller, args: dict) -> dict:
    name_filter = args.get("name", "").casefold()
    students = []
    for student_id in accessible_student_ids(store, caller):
        student = store.students[student_id]
        if name_filter and name_filter not in str(student.get("name", "")).casefold():
            continue
        students.append(
            {
                "student_id": student_id,
                "name": student.get("name"),
                "grade": student.get("grade"),
                "coach_id": student.get("coach_id"),
                "status": student.get("status"),
            }
        )
    return {"students": students}


def get_roadmap(store: DataStore, caller: Caller, args: dict) -> dict:
    student_id = _student_arg(store, caller, args)["student_id"]
    roadmap = store.roadmaps.get(student_id)
    if roadmap is None:
        raise ToolError(NOT_FOUND, f"Student {student_id} has no roadmap on record yet.")

    later_logs = [
        entry
        for entry in store.progress
        if entry["student_id"] == student_id and entry["date"].isoformat() > str(roadmap.get("updated_at", ""))
    ]
    goals = []
    for goal in roadmap.get("goals") or []:
        milestones = []
        for milestone in goal.get("milestones") or []:
            item = {
                "milestone_id": milestone.get("milestone_id"),
                "title": milestone.get("title"),
                "status": milestone.get("status"),
                "due_date": milestone.get("due_date"),
            }
            note = _conflicting_log_note(milestone, later_logs)
            if note:
                item["status_note"] = note
            milestones.append(item)
        goals.append({"goal_id": goal.get("goal_id"), "title": goal.get("title"), "milestones": milestones})
    return {"student_id": student_id, "updated_at": roadmap.get("updated_at"), "goals": goals}


def _conflicting_log_note(milestone: dict, later_logs: list[dict]) -> str | None:
    """Flag a milestone that a progress log written after the roadmap's last update talks about."""
    title = str(milestone.get("title") or "").strip().casefold()
    if not title:
        return None
    for entry in later_logs:
        if title in entry["text"].casefold():
            return (
                f"Progress log {entry['log_id']} ({entry['date'].isoformat()}), written after this roadmap was "
                f"last updated, says: \"{entry['text']}\". The status above may be out of date."
            )
    return None


def list_sessions(store: DataStore, caller: Caller, args: dict) -> dict:
    student_id = _student_arg(store, caller, args)["student_id"]
    wanted = args.get("status")
    sessions = []
    for session in store.sessions():
        if session["student_id"] != student_id:
            continue
        is_future = session["start_at"] > store.now
        if wanted == "upcoming" and not (is_future and session.get("status") == "scheduled"):
            continue
        if wanted == "past" and is_future:
            continue
        sessions.append(session)
    sessions.sort(key=lambda s: (s["start_at"], s["session_id"]))
    return {"sessions": [_public_session(store, s) for s in sessions]}


def get_progress(store: DataStore, caller: Caller, args: dict) -> dict:
    student_id = _student_arg(store, caller, args)["student_id"]
    bounds = {}
    for key in ("from", "to"):
        if key in args:
            try:
                bounds[key] = parse_iso_date(args[key])
            except DateFormatError:
                raise ToolError(INVALID_REQUEST, f"'{key}' must be a real date in YYYY-MM-DD format.") from None
    if "from" in bounds and "to" in bounds and bounds["from"] > bounds["to"]:
        raise ToolError(INVALID_REQUEST, "'from' must be on or before 'to'.")

    entries = [
        entry
        for entry in store.progress
        if entry["student_id"] == student_id
        and ("from" not in bounds or entry["date"] >= bounds["from"])
        and ("to" not in bounds or entry["date"] <= bounds["to"])
    ]
    entries.sort(key=lambda e: (e["date"], e["log_id"]))
    return {
        "entries": [
            {"log_id": e["log_id"], "student_id": e["student_id"], "date": e["date"].isoformat(), "text": e["text"]}
            for e in entries
        ]
    }


def search_faqs(store: DataStore, caller: Caller, args: dict) -> dict:
    current = faq_search.latest_versions(store.faqs)
    visible = [faq for faq in current if can_read_faq(caller, faq)]
    results = faq_search.search(visible, args["query"])
    return {
        "results": [
            {"faq_id": f["faq_id"], "question": f["question"], "answer": f["answer"], "updated_at": f["updated_at"]}
            for f in results
        ]
    }


# ---- action tools ---------------------------------------------------------------


def reschedule_session(store: DataStore, caller: Caller, args: dict) -> dict:
    session_id = normalize_id(args["session_id"])
    session = store.find_session(session_id)
    if session is None:
        raise ToolError(NOT_FOUND, f"No session with id '{session_id}' exists.")
    if not can_access_student(store, caller, session["student_id"]):
        # Same message whether the session belongs to another family or to an unknown student.
        raise ToolError(
            FORBIDDEN,
            f"This {caller.role} is not allowed to reschedule session '{session_id}'. "
            "Use list_sessions to see the sessions this caller can manage.",
        )

    new_start = _parse_new_datetime(args["new_datetime"])
    _check_reschedule_allowed(store, session, new_start)

    new_start_text = format_in_zone(new_start, store.zone)
    action = _action_record(
        store,
        caller,
        "reschedule_session",
        session["student_id"],
        {
            "session_id": session_id,
            "previous_start": format_in_zone(session["start_at"], store.zone),
            "new_start": new_start_text,
        },
    )
    store.record_session_change(session_id, new_start_text, action)
    return {"session": _public_session(store, store.find_session(session_id))}


def _parse_new_datetime(text: str):
    try:
        return parse_aware_datetime(text)
    except MissingTimezoneError:
        raise ToolError(
            NEEDS_CLARIFICATION,
            "'new_datetime' has no timezone. Confirm the time with the user and resend it with an offset, "
            "e.g. '2026-12-28T17:30:00+05:30' for IST.",
        ) from None
    except MissingTimeError:
        raise ToolError(NEEDS_CLARIFICATION, "'new_datetime' has a date but no time. Ask the user what time.") from None
    except DateFormatError:
        raise ToolError(
            INVALID_REQUEST, "'new_datetime' must be a real ISO 8601 datetime, e.g. '2026-12-28T17:30:00+05:30'."
        ) from None


def _check_reschedule_allowed(store: DataStore, session: dict, new_start) -> None:
    """Raise if moving `session` to `new_start` breaks any scheduling rule. Changes nothing."""
    session_id, student_id = session["session_id"], session["student_id"]
    if session.get("status") != "scheduled":
        raise ToolError(
            INVALID_REQUEST, f"Session {session_id} is '{session.get('status')}'; only scheduled sessions can be moved."
        )
    if session["start_at"] <= store.now:
        raise ToolError(INVALID_REQUEST, f"Session {session_id} has already started or taken place; it cannot be moved.")
    if session["start_at"] - store.now < MIN_NOTICE:
        raise ToolError(
            INVALID_REQUEST,
            f"Session {session_id} starts in less than 12 hours. Sessions need at least 12 hours' notice to reschedule; "
            "suggest the user contact their coach.",
        )
    if new_start - store.now < MIN_NOTICE:
        raise ToolError(INVALID_REQUEST, "The new time must be at least 12 hours from now (and not in the past).")
    if new_start == session["start_at"]:
        raise ToolError(INVALID_REQUEST, f"Session {session_id} is already at that time; nothing to change.")
    if _in_winter_break(new_start.astimezone(store.zone).date()):
        raise ToolError(INVALID_REQUEST, "There are no sessions during the winter break (30 December to 3 January).")

    new_end = new_start + timedelta(minutes=int(session.get("duration_min") or 0))
    for other in store.sessions():
        if other["session_id"] == session_id or other.get("status") == "cancelled":
            continue
        overlaps = other["start_at"] < new_end and new_start < _session_end(other)
        if not overlaps:
            continue
        if other["student_id"] == student_id:
            raise ToolError(
                INVALID_REQUEST, f"The new time overlaps the student's session {other['session_id']}. Pick another time."
            )
        if other.get("mentor_id") and other.get("mentor_id") == session.get("mentor_id"):
            # Do not reveal anything about the other student's session.
            raise ToolError(INVALID_REQUEST, "The mentor is already booked at that time. Pick another time.")

    month = store.now.astimezone(store.zone).strftime("%Y-%m")
    used = sum(
        1
        for record in store.read_actions()
        if record.get("action") == "reschedule_session"
        and record.get("student_id") == student_id
        and str(record.get("at", "")).startswith(month)
    )
    if used >= MAX_RESCHEDULES_PER_MONTH:
        raise ToolError(
            INVALID_REQUEST,
            f"This student has already rescheduled {used} sessions this month (limit {MAX_RESCHEDULES_PER_MONTH}).",
        )


def _in_winter_break(day) -> bool:
    (start_month, start_day), (end_month, end_day) = WINTER_BREAK
    return (day.month, day.day) >= (start_month, start_day) or (day.month, day.day) <= (end_month, end_day)


def escalate_to_coach(store: DataStore, caller: Caller, args: dict) -> dict:
    student_id = _student_arg(store, caller, args)["student_id"]
    coach_id = assigned_coach_id(store, student_id)
    if coach_id is None:
        raise ToolError(
            NOT_FOUND,
            f"Student {student_id} has no clearly assigned coach on record, so no task was created. "
            "Tell the user to contact Alcovia support.",
        )
    action = _action_record(
        store, caller, "escalate_to_coach", student_id,
        {"coach_id": coach_id, "reason": args["reason"], "summary": args["summary"]},
    )
    store.append_action(action)
    return {"task": {"task_id": action["action_id"], "student_id": student_id, "coach_id": coach_id, "reason": args["reason"]}}


def log_feedback(store: DataStore, caller: Caller, args: dict) -> dict:
    student_id = _student_arg(store, caller, args)["student_id"]
    action = _action_record(store, caller, "log_feedback", student_id, {"text": args["text"]})
    store.append_action(action)
    return {"feedback": {"feedback_id": action["action_id"], "student_id": student_id}}


TOOL_HANDLERS = {
    "list_students": list_students,
    "get_roadmap": get_roadmap,
    "list_sessions": list_sessions,
    "get_progress": get_progress,
    "search_faqs": search_faqs,
    "reschedule_session": reschedule_session,
    "escalate_to_coach": escalate_to_coach,
    "log_feedback": log_feedback,
}
