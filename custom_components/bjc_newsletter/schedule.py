"""Dated BJC schedules. Source snapshots are independent, never merged across weeks."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
import hashlib
import json
import re
from urllib.parse import urlencode

from .const import BJC_SITE, GENERAL, MAX_AGE, MAX_EVENT_AGE, MINYANIM

Event = tuple[int, str]
Days = dict[str, list[Event]]
_MORNING = re.compile(r"\bshachar(?:is|it|ith)\b", re.I)
_EVENING = re.compile(r"\b(?:minch[ao]h?|ma['’]?ariv|maariv|havdalah?)\b", re.I)
# Never import a competing service time from the unfiltered General calendar.
_SERVICE = re.compile(
    r"\b(?:shachar\w*|minch\w*|ma['’]?ariv|maariv|candle\w*|havdal\w*|"
    r"minyan\w*|daven\w*|zman\w*|sunrise|sunset|neitz|shema|shkia\w*|"
    r"fast (?:begins|ends)|shabb(?:at|os) (?:begins|ends))\b", re.I
)


def sunday_for(day: date) -> date:
    return day - timedelta(days=(day.weekday() + 1) % 7)


def week_url(start: date, calendar: str) -> str:
    """Match ShulCloud's explicit-date weekly navigation, including the year."""
    if calendar not in (MINYANIM, GENERAL) or start.weekday() != 6:
        raise ValueError("Invalid BJC week or calendar")
    query = urlencode({
        "advanced": "Y", "calendar": calendar,
        "date_end": "none", "date_end_date": "", "date_end_x": "0",
        "date_start": "specific date", "date_start_date": start.isoformat(),
        "date_start_x": "0", "day_view_horizontal": "N",
        "status[0]": "confirmed", "view": "week",
    })
    return f"{BJC_SITE}/calendar?{query}"


def _digest(data: dict) -> str:
    encoded = json.dumps(data, sort_keys=True, separators=(",", ":")).encode()
    return hashlib.sha256(encoded).hexdigest()


def _time(value: str, now: datetime) -> datetime:
    stamp = datetime.fromisoformat(value)
    if stamp.tzinfo is None or stamp > now:
        raise ValueError("Invalid verification time")
    return stamp.astimezone(timezone.utc)


@dataclass(frozen=True)
class Snapshot:
    """One validated edition of one calendar week, in local service time."""

    start: date
    calendar: str
    days: Days
    checked: datetime
    changed: datetime

    @property
    def key(self) -> str:
        return f"{self.start.isoformat()}:{self.calendar}"

    def serialize(self) -> dict:
        body = {
            "start": self.start.isoformat(), "calendar": self.calendar,
            "checked": self.checked.isoformat(), "changed": self.changed.isoformat(),
            "days": self.days,
        }
        return {**body, "checksum": _digest(body)}

    @classmethod
    def restore(cls, raw: dict, now: datetime) -> Snapshot:
        """Reject partial, future, foreign or legacy weekly-seeded caches."""
        if not isinstance(raw, dict) or set(raw) != {
            "start", "calendar", "days", "checked", "changed", "checksum"
        }:
            raise ValueError("Unexpected cache layout")
        body = dict(raw)
        if body.pop("checksum") != _digest(body):
            raise ValueError("Broken snapshot checksum")
        start = date.fromisoformat(raw["start"])
        calendar = raw["calendar"]
        week_url(start, calendar)
        checked = _time(raw["checked"], now)
        changed = _time(raw["changed"], checked)
        days = raw["days"]
        if not isinstance(days, dict) or set(days) != {
            (start + timedelta(days=n)).isoformat() for n in range(7)
        }:
            raise ValueError("Incomplete cache")
        result: Days = {}
        for key, rows in days.items():
            if not isinstance(rows, list) or len(rows) > 160:
                raise ValueError("Invalid event list")
            clean = []
            for row in rows:
                if not isinstance(row, (list, tuple)) or len(row) != 2:
                    raise ValueError("Invalid cached event")
                minute, name = row
                if (type(minute) is not int or not 0 <= minute < 1440
                        or not isinstance(name, str) or not 0 < len(name) <= 300
                        or not name.strip() or any(ch in name for ch in "\r\n<>")):
                    raise ValueError("Invalid event data")
                clean.append((minute, name))
            result[key] = clean
        return cls(start, calendar, result, checked, changed)


def _complete(rows: list[Event]) -> bool:
    """Avoid treating an isolated morning or evening listing as a full day."""
    return any(t < 720 and _MORNING.search(n) for t, n in rows) and any(
        t >= 720 and _EVENING.search(n) for t, n in rows
    )


def _format(minute: int, name: str) -> str:
    hour, mm = divmod(minute, 60)
    label = f"{hour % 12 or 12}:{mm:02d} {'AM' if hour < 12 else 'PM'}"
    return f"- **{label}** {name}"


def daily(day: date, now: datetime, pages: dict[str, Snapshot],
          failures: set[str], include_events: bool) -> dict:
    """Render only the requested ISO date. Never substitute an adjacent day."""
    start = sunday_for(day)
    key = day.isoformat()
    primary = f"{start.isoformat()}:{MINYANIM}"
    extra = f"{start.isoformat()}:{GENERAL}"
    page = pages.get(primary)
    result = {
        "date": key, "has_dated_schedule": False, "freshness": "missing",
        "schedule": "No verified BJC schedule available for this date.",
        "source_url": week_url(start, MINYANIM),
        "last_verified": page.checked.isoformat() if page else None,
        "event_count": 0, "general_events": "disabled" if not include_events else "missing",
    }
    if page is None:
        return result
    if not timedelta(0) <= now - page.checked < MAX_AGE:
        result.update(freshness="expired", schedule="BJC schedule expired. Check the source.")
        return result
    rows = page.days.get(key, [])
    if not _complete(rows):
        result.update(freshness="incomplete", schedule="BJC has not listed a complete day.")
        return result
    if primary in failures:
        # No cached times in the main attribute, even for dashboards that ignore state.
        result.update(
            freshness="unconfirmed", schedule="BJC refresh failed. Times are unverified.",
            cached_schedule="\n".join(_format(t, name) for t, name in rows),
        )
        return result

    services = set(rows)
    if include_events:
        other = pages.get(extra)
        if (other is not None and extra not in failures
                and timedelta(0) <= now - other.checked < MAX_EVENT_AGE):
            services.update((t, name) for t, name in other.days.get(key, [])
                            if not _SERVICE.search(name))
            result["general_events"] = "verified"
    times = sorted(services, key=lambda item: (item[0], item[1].casefold()))
    result.update(
        freshness="verified", has_dated_schedule=True, event_count=len(times),
        schedule="\n".join(_format(t, name) for t, name in times),
    )
    return result
