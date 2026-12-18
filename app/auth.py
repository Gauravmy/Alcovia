"""Every access decision lives here. Tools never check relationships themselves.

A relationship only counts when both sides of the dataset agree on it
(student.parent_ids <-> parent.student_ids, student.coach_id <-> coach.student_ids).
Anything the data does not clearly establish is denied.
"""

from dataclasses import dataclass

from .errors import FORBIDDEN, INVALID_REQUEST, NOT_FOUND, ToolError
from .store import DataStore, normalize_id

ROLES = ("teen", "parent", "coach")


@dataclass(frozen=True)
class Caller:
    id: str
    role: str


def authenticate(store: DataStore, caller_id, role) -> Caller:
    """Check that the identity in the request is a real person with that role."""
    if not isinstance(role, str) or role not in ROLES:
        raise ToolError(INVALID_REQUEST, f"'role' must be one of {', '.join(ROLES)}.")
    normalized = normalize_id(caller_id)
    if normalized is None:
        raise ToolError(INVALID_REQUEST, "'caller_id' must be a non-empty string.")
    directory = {"teen": store.students, "parent": store.parents, "coach": store.coaches}[role]
    if normalized not in directory:
        raise ToolError(FORBIDDEN, f"Caller '{normalized}' is not a known {role}. No data can be returned.")
    return Caller(id=normalized, role=role)


def _parent_linked(store: DataStore, parent_id: str, student_id: str) -> bool:
    student, parent = store.students.get(student_id), store.parents.get(parent_id)
    return bool(student and parent and parent_id in student["parent_ids"] and student_id in parent["student_ids"])


def _coach_assigned(store: DataStore, coach_id: str, student_id: str) -> bool:
    student, coach = store.students.get(student_id), store.coaches.get(coach_id)
    return bool(student and coach and student.get("coach_id") == coach_id and student_id in coach["student_ids"])


def can_access_student(store: DataStore, caller: Caller, student_id: str) -> bool:
    if student_id not in store.students:
        return False
    if caller.role == "teen":
        return caller.id == student_id
    if caller.role == "parent":
        return _parent_linked(store, caller.id, student_id)
    if caller.role == "coach":
        return _coach_assigned(store, caller.id, student_id)
    return False


def accessible_student_ids(store: DataStore, caller: Caller) -> list[str]:
    return sorted(sid for sid in store.students if can_access_student(store, caller, sid))


def require_student_access(store: DataStore, caller: Caller, student_id: str) -> dict:
    """Return the student record, or raise. Never reveals anything about the student."""
    if student_id not in store.students:
        raise ToolError(NOT_FOUND, f"No student with id '{student_id}' exists.")
    if not can_access_student(store, caller, student_id):
        raise ToolError(
            FORBIDDEN,
            f"This {caller.role} is not allowed to see or act for student '{student_id}'. "
            "Do not retry with other ids; call list_students to see who this caller can act for.",
        )
    return store.students[student_id]


def assigned_coach_id(store: DataStore, student_id: str) -> str | None:
    """The student's coach, only if both the student and coach records agree."""
    coach_id = store.students[student_id].get("coach_id")
    if coach_id and _coach_assigned(store, coach_id, student_id):
        return coach_id
    return None


def can_read_faq(caller: Caller, faq: dict) -> bool:
    """'all' FAQs are public; 'internal' ones are for coaches only. Unknown audiences are denied."""
    audience = faq.get("audience")
    if audience == "all":
        return True
    if audience == "internal":
        return caller.role == "coach"
    return False
