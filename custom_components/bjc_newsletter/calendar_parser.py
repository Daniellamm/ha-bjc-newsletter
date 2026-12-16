"""Read a single dated week from Boca Jewish Center's ShulCloud calendar."""

from datetime import date, timedelta
from html.parser import HTMLParser
import re
from xml.etree.ElementTree import Element, TreeBuilder

_DAYS = "Sunday Monday Tuesday Wednesday Thursday Friday Saturday".split()
_MONTHS = (
    "January February March April May June July August September October November December"
).split()
_VOID = set("area base br col embed hr img input link meta param source track wbr".split())
_TIME = re.compile(r"(0?[1-9]|1[0-2]):([0-5][0-9]) ?(am|pm)", re.I | re.ASCII)


class _WeekParser(HTMLParser):
    """Build trees for day sections only. ShulCloud also uses week tables for navigation."""

    def __init__(self) -> None:
        super().__init__()
        self.calendars: list[str] = []
        self.days: list[Element] = []
        self.stack: list[str] = []
        self.tree = TreeBuilder()

    def handle_starttag(self, tag, attrs):
        fields = dict(attrs)
        if tag == "input" and fields.get("name") == "calendar":
            if fields.get("type") != "hidden" or len(fields) != len(attrs):
                raise ValueError("Invalid calendar selector")
            self.calendars.append(fields.get("value") or "")
        if "calendar_day_view" in (fields.get("class") or "").split():
            if tag != "div" or self.stack or fields.get("id") != f"day{len(self.days)}":
                raise ValueError("Unexpected calendar day section")
            self.tree = TreeBuilder()
        elif not self.stack:
            return
        if len(fields) != len(attrs) or len(self.stack) > 40:
            raise ValueError("Ambiguous calendar markup")
        if tag in _VOID:
            self.tree.data(" ")
            return
        self.stack.append(tag)
        self.tree.start(tag, fields)

    def handle_data(self, data):
        if self.stack:
            self.tree.data(data)

    def handle_endtag(self, tag):
        if not self.stack or tag in _VOID:
            return
        if self.stack.pop() != tag:
            raise ValueError("Unbalanced calendar markup")
        self.tree.end(tag)
        if not self.stack:
            self.days.append(self.tree.close())


def _text(node: Element) -> str:
    return " ".join("".join(node.itertext()).split())


def _children(node: Element, *tags: str) -> None:
    """Reject missing, duplicated or misplaced fields, including bare text."""
    if (node.text or "").strip() or any((child.tail or "").strip() for child in node):
        raise ValueError("Unexpected calendar text")
    if tuple(child.tag for child in node) != tags:
        raise ValueError("Unexpected calendar structure")


def _classes(node: Element) -> list[str]:
    return (node.get("class") or "").split()


def _minutes(text: str) -> int:
    match = _TIME.fullmatch(text)
    if not match:
        raise ValueError("Invalid calendar time")
    hour, minute, period = match.groups()
    return (int(hour) % 12 + (12 if period.lower() == "pm" else 0)) * 60 + int(minute)


def _row(row: Element) -> tuple[int, str] | None:
    _children(row, *("td",) * len(row))
    cells = [_classes(cell) for cell in row]
    if cells == [["ce_time_start"], ["ce_desc"]]:
        _children(row[0])
        _children(row[1], "div")
        label = row[1][0]
        if _classes(label) not in (["ce_holiday"], ["ce_sedra"]) or len(label) or not _text(label):
            raise ValueError("Unknown untimed calendar row")
        return None

    if cells != [["ce_time_start"], ["ce_time_end"], ["ce_type"], ["ce_desc"]]:
        raise ValueError("Invalid event columns")
    start, end, _, desc = row
    _children(desc, "div", "div", "div")
    fields = [_classes(field) for field in desc]
    if fields != [["ce_event_name"], ["ce_event_location"], ["ce_event_desc"]]:
        raise ValueError("Invalid event fields")
    name = _text(desc[0])
    if not name:
        raise ValueError("Missing calendar event name")
    if not len(start) and not len(end) and (_text(start), _text(end)) == ("All", "Day"):
        return None

    _children(start, "span")
    if _classes(start[0]) != ["ce_time"] or len(start[0]):
        raise ValueError("Ambiguous event start")
    if len(end):
        _children(end, "span")
        if _classes(end[0]) != ["ce_time"] or len(end[0]) or not _text(end):
            raise ValueError("Ambiguous event end")
    if _text(end):
        _minutes(_text(end))
    # Retain label text only. Never forward links, markup or free-form descriptions.
    inline = {"a", "span", "b", "strong", "i", "em"}
    if any(part.tag not in inline for child in desc[0] for part in child.iter()):
        raise ValueError("Unexpected event name markup")
    if (
        len(name) > 180
        or not any(c.isalnum() for c in name)
        or any(not c.isalnum() and c not in " .,'’():/–—-+&״׳" for c in name)
        or "://" in name
        or "www." in name.lower()
    ):
        raise ValueError("Unsafe calendar event name")
    return _minutes(_text(start)), name


def parse_week(
    html: str, sunday: date, calendar: str = "23225"
) -> dict[str, list[tuple[int, str]]]:
    """Return seven local dates with sorted, distinct (minutes, name) events."""
    if sunday.weekday() != 6 or calendar not in {"23225", "0"}:
        raise ValueError("Expected a Sunday and a supported BJC calendar")
    parser = _WeekParser()
    parser.feed(html)
    parser.close()
    if parser.calendars != [calendar] or parser.stack or len(parser.days) != 7:
        raise ValueError("Wrong calendar or incomplete week")

    week = {}
    for i, day in enumerate(parser.days):
        expected = sunday + timedelta(days=i)
        _children(day, "h2", "table")
        heading, table = day
        civil = _text(heading).split(" • ", 1)[0].replace("Shabbos,", "Saturday,", 1)
        if civil != f"{_DAYS[i]}, {_MONTHS[expected.month - 1]} {expected.day}, {expected.year}":
            raise ValueError("Calendar heading does not match requested date")
        if not {"ce_table", "ce_view_week"}.issubset(_classes(table)):
            raise ValueError("Missing week table")
        _children(table, "tbody")
        body = table[0]
        _children(body, *("tr",) * len(body))
        events = {_row(row) for row in body}
        if len(events) > 160:
            raise ValueError("Unexpected calendar size")
        week[expected.isoformat()] = sorted(event for event in events if event is not None)
    return week
