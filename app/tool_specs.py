"""Tool names, model-facing descriptions and argument schemas.

These schemas are served by GET /tools AND used by validation.py to check every
request, so what the model reads is exactly what the server enforces.
"""

_ERRORS = (
    " Errors: 'forbidden' means this caller may not see or act for that student; tell the user, "
    "do not retry with other ids. 'not_found' means the record does not exist. 'needs_clarification' "
    "means ask the user for the missing detail. 'invalid_request' means fix the arguments."
)

_STUDENT_ID = {
    "type": "string",
    "description": "Student id such as 'ST001'. Get it from list_students; never guess it from a name.",
    "minLength": 1,
    "maxLength": 20,
}

TOOL_SPECS = [
    {
        "name": "list_students",
        "description": (
            "List the students the current caller can act for: a teen sees only themself, a parent their "
            "linked children, a coach their assigned students. Returns student_id, name, grade, coach_id "
            "and status ('active' or 'paused'). Call this first whenever you need a student_id, or when "
            "the user refers to a child by name. If several students match a name, ask the user which one. "
            "An empty list means no matching student this caller can act for." + _ERRORS
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "name": {
                    "type": "string",
                    "description": "Optional. Case-insensitive part of the student's name, e.g. 'tara'.",
                    "minLength": 1,
                    "maxLength": 100,
                }
            },
            "required": [],
            "additionalProperties": False,
        },
    },
    {
        "name": "get_roadmap",
        "description": (
            "Get a student's roadmap: goals, each with milestones (title, status 'done' | 'in_progress' | "
            "'not_started', due_date YYYY-MM-DD) and the date the roadmap was last updated. A milestone may "
            "carry 'status_note' when a later progress log contradicts it; mention that to the user rather "
            "than reporting the status as certain. 'not_found' means the student has no roadmap yet; say so, "
            "do not invent one." + _ERRORS
        ),
        "input_schema": {
            "type": "object",
            "properties": {"student_id": _STUDENT_ID},
            "required": ["student_id"],
            "additionalProperties": False,
        },
    },
    {
        "name": "list_sessions",
        "description": (
            "List a student's mentor sessions, earliest first. Each has session_id, mentor_name, start "
            "(ISO 8601 in IST, +05:30), duration_min, status ('scheduled' | 'completed' | 'cancelled') and "
            "a family-facing summary (null if none). status='upcoming' returns scheduled sessions that start "
            "after now (cancelled ones are excluded), status='past' returns sessions that already started, "
            "omit it for all. 'Now' is the service's fixed reference time. Use this to answer 'when is my "
            "next session' and to find the session_id before rescheduling." + _ERRORS
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "student_id": _STUDENT_ID,
                "status": {
                    "type": "string",
                    "enum": ["upcoming", "past"],
                    "description": "Optional. 'upcoming' or 'past'. Omit to get every session.",
                },
            },
            "required": ["student_id"],
            "additionalProperties": False,
        },
    },
    {
        "name": "get_progress",
        "description": (
            "Get dated progress entries a coach logged for a student, earliest first. 'from' and 'to' are "
            "optional YYYY-MM-DD dates and both are inclusive. An empty list means nothing was logged in that "
            "range; say so rather than guessing." + _ERRORS
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "student_id": _STUDENT_ID,
                "from": {"type": "string", "format": "date", "description": "Optional inclusive start date, YYYY-MM-DD."},
                "to": {"type": "string", "format": "date", "description": "Optional inclusive end date, YYYY-MM-DD."},
            },
            "required": ["student_id"],
            "additionalProperties": False,
        },
    },
    {
        "name": "search_faqs",
        "description": (
            "Search the programme FAQ (sessions, rescheduling rules, payments, refunds, workshops, privacy, "
            "support). Returns matching entries, best match first, each with its updated_at date. Only the "
            "most recent version of a question is returned. Answer only from the returned text; if the list "
            "is empty the FAQ does not cover the question, so say you don't know and suggest asking the coach. "
            "Not for student-specific data." + _ERRORS
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "query": {
                    "type": "string",
                    "description": "The user's question in plain words, e.g. 'how long is a mentor session'.",
                    "minLength": 1,
                    "maxLength": 500,
                }
            },
            "required": ["query"],
            "additionalProperties": False,
        },
    },
    {
        "name": "reschedule_session",
        "description": (
            "Move one scheduled session to a new start time. This changes the real schedule, so only call it "
            "after the user has confirmed the exact session and the exact new date and time; if either is "
            "unclear, ask first. Rules enforced: only 'scheduled' sessions; the session must start at least "
            "12 hours from now and the new time must also be at least 12 hours away; no sessions during the "
            "winter break (30 Dec to 3 Jan); no overlap with the student's or the mentor's other sessions; at "
            "most 3 reschedules per student per calendar month. It records the change in the internal action "
            "log only: it does NOT notify the mentor, coach or family. Returns the updated session. If the "
            "request is refused, explain the reason to the user; nothing was changed." + _ERRORS
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "session_id": {
                    "type": "string",
                    "description": "Session id such as 'S005', from list_sessions.",
                    "minLength": 1,
                    "maxLength": 20,
                },
                "new_datetime": {
                    "type": "string",
                    "format": "date-time",
                    "description": (
                        "New start in ISO 8601 with an explicit UTC offset, e.g. '2026-12-28T17:30:00+05:30' "
                        "for 5:30 PM IST. Never omit the offset."
                    ),
                    "minLength": 1,
                    "maxLength": 40,
                },
            },
            "required": ["session_id", "new_datetime"],
            "additionalProperties": False,
        },
    },
    {
        "name": "escalate_to_coach",
        "description": (
            "Create a follow-up task for the student's assigned coach, e.g. a mentor change request, a "
            "wellbeing concern or a complaint that needs a human. The coach is looked up from the student's "
            "record; you cannot choose a different one. This only records an internal task: it does NOT "
            "message or notify anyone, so never tell the user the coach has been contacted or will reply by a "
            "certain time. Say a task was created for the coach. Returns task_id and coach_id." + _ERRORS
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "student_id": _STUDENT_ID,
                "reason": {
                    "type": "string",
                    "description": (
                        "Short category in snake_case, e.g. 'mentor_change', 'schedule_issue', 'wellbeing', "
                        "'complaint', 'billing', 'other'."
                    ),
                    "minLength": 1,
                    "maxLength": 100,
                },
                "summary": {
                    "type": "string",
                    "description": "What the coach needs to know, in the user's own terms. Facts only, no guesses.",
                    "minLength": 1,
                    "maxLength": 2000,
                },
            },
            "required": ["student_id", "reason", "summary"],
            "additionalProperties": False,
        },
    },
    {
        "name": "log_feedback",
        "description": (
            "Record feedback or a complaint about the programme for a student. Stored internally for the "
            "Alcovia team; it is not sent to anyone and is not visible to other families. Returns a "
            "feedback_id. Use escalate_to_coach instead if the user needs a human to act." + _ERRORS
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "student_id": _STUDENT_ID,
                "text": {
                    "type": "string",
                    "description": "The feedback, as the user expressed it.",
                    "minLength": 1,
                    "maxLength": 2000,
                },
            },
            "required": ["student_id", "text"],
            "additionalProperties": False,
        },
    },
]

TOOL_SPECS_BY_NAME = {spec["name"]: spec for spec in TOOL_SPECS}
