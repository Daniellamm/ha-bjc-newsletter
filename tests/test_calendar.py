"""Offline parser and persistence tests for BJC 1.4."""

from datetime import date, timedelta
import json
import unittest
from urllib.parse import parse_qs, urlsplit

from _offline import NOW, SUNDAY, parse, row, schedule, week


class CalendarTests(unittest.TestCase):
    def test_exact_dates_and_shabbos(self):
        actual = parse(week(), SUNDAY)
        self.assertEqual(len(actual), 7)
        self.assertEqual(actual["2026-12-19"], [(425, "Shacharis"), (1041, "Mincha/Maariv")])

    def test_separate_calendars(self):
        general = week(calendar="0", override={1: row("11:30am", "Youth Groups")})
        self.assertEqual(parse(general, SUNDAY, "0")["2026-12-14"], [(690, "Youth Groups")])
        with self.assertRaises(ValueError):
            parse(general, SUNDAY)

    def test_only_exact_duplicates_are_removed(self):
        early = row("6:00am", "Shacharis")
        later = row("7:30am", "Shacharis")
        other = row("6:00am", "Shiur")
        actual = parse(week(override={0: later + early + other + early}), SUNDAY)
        self.assertEqual(actual["2026-12-13"],
                         [(360, "Shacharis"), (360, "Shiur"), (450, "Shacharis")])

    def test_noon_and_midnight(self):
        rows = row("12:07pm", "Class") + row("12:05am", "Class")
        times = parse(week(override={0: rows}), SUNDAY)["2026-12-13"]
        self.assertEqual([r[0] for r in times], [5, 727])

    def test_untimed_holiday_and_all_day_rows_do_not_become_events(self):
        holiday = ('<tr><td class="ce_time_start">&nbsp;</td><td class="ce_desc">'
                   '<div class="ce_holiday">Holiday</div></td></tr>')
        all_day = row("1:00am", "Holiday").replace(
            '<span class="ce_time">1:00am</span>', "All").replace("&nbsp;", "Day")
        actual = parse(week(override={0: holiday + all_day}), SUNDAY)
        self.assertEqual(actual["2026-12-13"], [])

    def test_reject_wrong_year_week_and_day(self):
        for invalid in (week().replace("2026", "2025"), week(SUNDAY + timedelta(days=7)),
                        week().replace("Tuesday,", "Monday,"), week().replace("day6", "day1"),
                        week().replace("December 14", "December 15")):
            with self.assertRaises(ValueError):
                parse(invalid, SUNDAY)

    def test_reject_truncated_duplicate_or_challenge_pages(self):
        for invalid in ("", "<html>Sign in</html>", week()[:-15], week() + week(),
                        week().replace("ce_time_start", "unknown", 1)):
            with self.assertRaises(ValueError):
                parse(invalid, SUNDAY)

    def test_ignore_descriptions_and_reject_unsafe_event_text(self):
        self.assertNotIn("Other hours", str(parse(week(), SUNDAY)))
        for unsafe in ("[Open](https://example.invalid)", "<script>bad</script>",
                       "Click https://example.invalid", "x" * 250):
            with self.assertRaises(ValueError):
                parse(week(override={4: row("7:00am", unsafe)}), SUNDAY)

    def test_reject_unverified_times(self):
        for value in ("6:60pm", "13:01pm", "8:15", "dusk", "00:30am"):
            with self.assertRaises(ValueError):
                parse(week(override={0: row(value, "Class")}), SUNDAY)

    def test_date_boundaries(self):
        start = date(2026, 12, 27)
        data = parse(week(start), start)
        self.assertIn("2027-01-02", data)
        leap = date(2028, 2, 27)
        self.assertIn("2028-02-29", parse(week(leap), leap))
        self.assertEqual(schedule.sunday_for(date(2027, 1, 3)), date(2027, 1, 3))

    def test_navigation_parameters(self):
        url = urlsplit(schedule.week_url(SUNDAY, "23225"))
        params = parse_qs(url.query)
        for k, v in {"calendar": "23225", "date_start_date": "2026-12-13",
                     "date_start": "specific date", "status[0]": "confirmed",
                     "view": "week"}.items():
            self.assertEqual(params[k], [v])
        with self.assertRaises(ValueError):
            schedule.week_url(SUNDAY, "other")


class SnapshotTests(unittest.TestCase):
    def setUp(self):
        self.page = schedule.Snapshot(SUNDAY, "23225", parse(week(), SUNDAY), NOW, NOW)

    def test_round_trip(self):
        encoded = json.loads(json.dumps(self.page.serialize()))
        self.assertEqual(schedule.Snapshot.restore(encoded, NOW), self.page)

    def test_expiry_and_future_dates(self):
        for delta in (timedelta(hours=6), timedelta(hours=-1)):
            attrs = schedule.daily(NOW.date(), NOW + delta,
                                   {self.page.key: self.page}, set(), False)
            self.assertEqual(attrs["freshness"], "expired")
            self.assertNotIn("Shacharis", attrs["schedule"])
        with self.assertRaises(ValueError):
            schedule.Snapshot.restore(self.page.serialize(), NOW - timedelta(minutes=1))

    def test_checksum_and_truncation(self):
        payload = self.page.serialize()
        payload["days"].pop("2026-12-16")
        with self.assertRaises(ValueError):
            schedule.Snapshot.restore(payload, NOW)
        with self.assertRaises(ValueError):
            schedule.Snapshot.restore(self.page.serialize(), NOW)
