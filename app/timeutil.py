"""Strict date/time parsing. "Now" always comes from meta.json, never the system clock."""

import re
from datetime import date, datetime

_ISO_DATETIME = re.compile(
    r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(:\d{2}(\.\d{1,6})?)?(?P<tz>Z|[+-]\d{2}:\d{2})?$"
)
_ISO_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
# The dataset's non-ISO dates are day-first (e.g. "17/12/2026"), the Indian convention.
_DAY_FIRST_DATE = re.compile(r"^(\d{2})/(\d{2})/(\d{4})$")


class DateFormatError(ValueError):
    """The text is not a valid date/datetime in the accepted format."""


class MissingTimezoneError(ValueError):
    """A datetime without a UTC offset: we refuse to guess the timezone."""


class MissingTimeError(ValueError):
    """A plain date was given where a date and time are needed."""


def parse_aware_datetime(text: str) -> datetime:
    """Parse an ISO 8601 datetime that carries an explicit offset (or Z)."""
    if not isinstance(text, str):
        raise DateFormatError("expected a string")
    text = text.strip()
    if _ISO_DATE.match(text):
        raise MissingTimeError(text)
    match = _ISO_DATETIME.match(text)
    if not match:
        raise DateFormatError(text)
    if match.group("tz") is None:
        raise MissingTimezoneError(text)
    try:
        return datetime.fromisoformat(text)
    except ValueError as exc:  # e.g. 2026-02-30T10:00:00+05:30
        raise DateFormatError(text) from exc


def parse_iso_date(text: str) -> date:
    """Parse a strict YYYY-MM-DD date (used for request arguments)."""
    if not isinstance(text, str) or not _ISO_DATE.match(text.strip()):
        raise DateFormatError(str(text))
    try:
        return date.fromisoformat(text.strip())
    except ValueError as exc:
        raise DateFormatError(text) from exc


def parse_record_date(text) -> date | None:
    """Parse a date stored in the dataset: YYYY-MM-DD or day-first DD/MM/YYYY. None if unusable."""
    if not isinstance(text, str):
        return None
    text = text.strip()
    try:
        if _ISO_DATE.match(text):
            return date.fromisoformat(text)
        match = _DAY_FIRST_DATE.match(text)
        if match:
            day, month, year = (int(g) for g in match.groups())
            return date(year, month, day)
    except ValueError:
        return None
    return None


def format_in_zone(moment: datetime, zone) -> str:
    """Render an aware datetime in the programme's timezone, e.g. 2026-12-21T11:30:00+05:30."""
    return moment.astimezone(zone).isoformat()
