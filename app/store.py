"""Loading, cleaning and persisting the dataset.

- `data/` is the pristine original and is never written to.
- Mutable state (sessions + the action log) lives in `state/`, created from `data/`
  on first start and recreated from it by `reset()`.
"""

import json
import logging
import os
import shutil
import threading
from pathlib import Path

from .timeutil import DateFormatError, MissingTimezoneError, parse_aware_datetime, parse_record_date

log = logging.getLogger(__name__)

SESSIONS_FILE = "sessions.json"
ACTIONS_LOG_FILE = "actions_log.jsonl"


def normalize_id(value) -> str | None:
    """IDs are compared trimmed and upper-cased ("st003" in progress_logs is ST003)."""
    if not isinstance(value, str) or not value.strip():
        return None
    return value.strip().upper()


def _read_json(path: Path):
    with open(path, encoding="utf-8") as handle:
        return json.load(handle)


def _write_json_atomic(path: Path, payload) -> None:
    tmp = path.with_suffix(path.suffix + ".tmp")
    with open(tmp, "w", encoding="utf-8", newline="\n") as handle:
        json.dump(payload, handle, indent=2, ensure_ascii=False)
        handle.flush()
        os.fsync(handle.fileno())
    os.replace(tmp, path)


def index_unique(records: list, key: str, label: str) -> dict:
    """Index records by normalized id.

    Exact duplicates (S057 appears twice) collapse to one record. Duplicates that
    disagree are ambiguous, so the id is dropped entirely rather than guessing.
    """
    grouped: dict[str, list] = {}
    for record in records:
        record_id = normalize_id(record.get(key)) if isinstance(record, dict) else None
        if record_id is None:
            log.warning("%s record without a usable %s skipped", label, key)
            continue
        grouped.setdefault(record_id, []).append(record)
    index = {}
    for record_id, group in grouped.items():
        if all(r == group[0] for r in group):
            index[record_id] = group[0]
        else:
            log.warning("%s %s has conflicting duplicates; treated as unavailable", label, record_id)
    return index


class DataStore:
    def __init__(self, data_dir: Path, state_dir: Path):
        self.data_dir = Path(data_dir)
        self.state_dir = Path(state_dir)
        self.lock = threading.RLock()

        meta = _read_json(self.data_dir / "meta.json")
        try:
            self.now = parse_aware_datetime(meta["now"])
        except (KeyError, DateFormatError, MissingTimezoneError) as exc:
            raise RuntimeError("meta.json must contain 'now' with a UTC offset") from exc
        # Asia/Kolkata has no DST, so the offset of "now" is the programme timezone.
        self.zone = self.now.tzinfo

        self.students = self._load_people("students.json", "student_id", ["parent_ids"])
        self.parents = self._load_people("parents.json", "parent_id", ["student_ids"])
        self.coaches = self._load_people("coaches.json", "coach_id", ["student_ids"])
        self.roadmaps = index_unique(_read_json(self.data_dir / "roadmaps.json"), "student_id", "roadmap")
        self.faqs = list(index_unique(_read_json(self.data_dir / "faqs.json"), "faq_id", "faq").values())
        self.progress = self._load_progress()

        self.state_dir.mkdir(parents=True, exist_ok=True)
        if not (self.state_dir / SESSIONS_FILE).exists():
            self.reset()
        else:
            self._session_records = _read_json(self.state_dir / SESSIONS_FILE)
            (self.state_dir / ACTIONS_LOG_FILE).touch()

    # ---- static data -------------------------------------------------------

    def _load_people(self, filename: str, key: str, id_list_fields: list[str]) -> dict:
        index = index_unique(_read_json(self.data_dir / filename), key, filename)
        for record_id, record in index.items():
            cleaned = dict(record)
            cleaned[key] = record_id
            if isinstance(cleaned.get("name"), str):
                cleaned["name"] = cleaned["name"].strip()
            if "coach_id" in cleaned:
                cleaned["coach_id"] = normalize_id(cleaned.get("coach_id"))
            for field in id_list_fields:
                values = cleaned.get(field) if isinstance(cleaned.get(field), list) else []
                cleaned[field] = [v for v in (normalize_id(x) for x in values) if v]
            index[record_id] = cleaned
        return index

    def _load_progress(self) -> list:
        entries = []
        for log_id, record in index_unique(
            _read_json(self.data_dir / "progress_logs.json"), "log_id", "progress log"
        ).items():
            student_id = normalize_id(record.get("student_id"))
            entry_date = parse_record_date(record.get("date"))
            if student_id is None or entry_date is None or not isinstance(record.get("text"), str):
                log.warning("progress log %s is malformed and was skipped", log_id)
                continue
            entries.append({"log_id": log_id, "student_id": student_id, "date": entry_date, "text": record["text"]})
        return entries

    # ---- sessions (mutable) -----------------------------------------------

    def sessions(self) -> list[dict]:
        """De-duplicated sessions, each with a parsed, timezone-aware `start_at`."""
        result = []
        for session_id, record in index_unique(self._session_records, "session_id", "session").items():
            try:
                start_at = parse_aware_datetime(record.get("start"))
            except (DateFormatError, MissingTimezoneError, ValueError):
                log.warning("session %s has an unusable start time and was skipped", session_id)
                continue
            session = dict(record)
            session["session_id"] = session_id
            session["student_id"] = normalize_id(record.get("student_id"))
            session["start_at"] = start_at
            result.append(session)
        return result

    def find_session(self, session_id: str) -> dict | None:
        return next((s for s in self.sessions() if s["session_id"] == session_id), None)

    def update_session_start(self, session_id: str, new_start: str) -> None:
        updated = [
            {**r, "start": new_start} if normalize_id(r.get("session_id")) == session_id else r
            for r in self._session_records
        ]
        _write_json_atomic(self.state_dir / SESSIONS_FILE, updated)
        self._session_records = updated

    # ---- action log ---------------------------------------------------------

    def read_actions(self) -> list[dict]:
        path = self.state_dir / ACTIONS_LOG_FILE
        with open(path, encoding="utf-8") as handle:
            return [json.loads(line) for line in handle if line.strip()]

    def append_action(self, record: dict) -> None:
        with open(self.state_dir / ACTIONS_LOG_FILE, "a", encoding="utf-8", newline="\n") as handle:
            handle.write(json.dumps(record, ensure_ascii=False) + "\n")
            handle.flush()
            os.fsync(handle.fileno())

    def record_session_change(self, session_id: str, new_start: str, action: dict) -> None:
        """Persist a reschedule and its log entry together; undo the session write if logging fails."""
        path = self.state_dir / SESSIONS_FILE
        previous_bytes, previous_records = path.read_bytes(), self._session_records
        self.update_session_start(session_id, new_start)
        try:
            self.append_action(action)
        except OSError:
            tmp = path.with_suffix(path.suffix + ".tmp")
            tmp.write_bytes(previous_bytes)
            os.replace(tmp, path)
            self._session_records = previous_records
            raise

    # ---- reset --------------------------------------------------------------

    def reset(self) -> None:
        """Restore sessions from the untouched original and empty the action log."""
        with self.lock:
            tmp = self.state_dir / (SESSIONS_FILE + ".tmp")
            shutil.copyfile(self.data_dir / SESSIONS_FILE, tmp)
            os.replace(tmp, self.state_dir / SESSIONS_FILE)
            with open(self.state_dir / ACTIONS_LOG_FILE, "w", encoding="utf-8"):
                pass
            self._session_records = _read_json(self.state_dir / SESSIONS_FILE)
