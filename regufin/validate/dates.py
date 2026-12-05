"""Date parsing and the firm working-day calendar.

ISO-8601 `YYYY-MM-DD` only: a time component or a timezone suffix is invalid (INPUT_SCHEMA §1).
ISO weekday numbering is 1 = Monday ... 7 = Sunday.

Nothing here reads the clock.  The validator is deterministic in its input document alone.
"""

from __future__ import annotations

import datetime as _dt
from typing import Iterable, List, Optional, Sequence, Set

_ISO_LEN = 10


def parse_iso_date(value: object) -> Optional[_dt.date]:
    """Return a `date` for a strict `YYYY-MM-DD` string, else None."""
    if not isinstance(value, str) or len(value) != _ISO_LEN:
        return None
    if value[4] != "-" or value[7] != "-":
        return None
    if not (value[0:4].isdigit() and value[5:7].isdigit() and value[8:10].isdigit()):
        return None
    try:
        return _dt.date(int(value[0:4]), int(value[5:7]), int(value[8:10]))
    except ValueError:
        return None


def is_iso_date(value: object) -> bool:
    return parse_iso_date(value) is not None


def parse_timestamp(value: object) -> bool:
    """Loose ISO-8601 timestamp acceptance for `confirmed_at` (date or date-time)."""
    if not isinstance(value, str) or len(value) < _ISO_LEN:
        return False
    head = value[:10]
    if parse_iso_date(head) is None:
        return False
    if len(value) == _ISO_LEN:
        return True
    rest = value[10:]
    if rest[0] not in ("T", " "):
        return False
    # Date-time: require HH:MM and allow :SS and a Z/offset tail.  Precision beyond that
    # is not needed by any rule, so it is accepted rather than second-guessed.
    body = rest[1:]
    if len(body) < 5 or body[2] != ":":
        return False
    if not (body[0:2].isdigit() and body[3:5].isdigit()):
        return False
    return True


class FirmCalendar:
    """Working days of one firm over one planning window."""

    def __init__(
        self,
        working_weekdays: Iterable[int],
        non_working_dates: Iterable[_dt.date],
    ) -> None:
        self.working_weekdays: Set[int] = set(int(w) for w in working_weekdays)
        self.non_working_dates: Set[_dt.date] = set(non_working_dates)

    def is_working(self, day: _dt.date) -> bool:
        if day.isoweekday() not in self.working_weekdays:
            return False
        return day not in self.non_working_dates

    def working_days(self, start: _dt.date, end: _dt.date) -> List[_dt.date]:
        """Inclusive list of working days, ascending.  Empty when start > end."""
        out: List[_dt.date] = []
        if start > end:
            return out
        day = start
        step = _dt.timedelta(days=1)
        while day <= end:
            if self.is_working(day):
                out.append(day)
            day += step
        return out

    def previous_working_day(
        self, day: _dt.date, floor: Optional[_dt.date] = None
    ) -> Optional[_dt.date]:
        """Strictly earlier working day.  Stops at `floor` (inclusive) if given."""
        probe = day - _dt.timedelta(days=1)
        while True:
            if floor is not None and probe < floor:
                return None
            if self.is_working(probe):
                return probe
            probe -= _dt.timedelta(days=1)
            if floor is None and (day - probe).days > 400:
                return None


def days_between(earlier: _dt.date, later: _dt.date) -> int:
    return (later - earlier).days


def iso(days: Sequence[_dt.date]) -> List[str]:
    return [d.isoformat() for d in days]
