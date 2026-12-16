"""Offline coordinator, sensor and recovery regressions. No live HTTP or paid APIs."""

import asyncio
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, Mock, patch
import unittest

from _offline import NOW, SUNDAY, Response, Store, bjc, clock, make, row, week


class RefreshTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.now = NOW
        ticker = patch.object(clock, "utcnow", side_effect=lambda: self.now)
        ticker.start()
        self.addCleanup(ticker.stop)
        self.c, self.entry = make()
        self.session = self.c.hass.session
        self.store = self.c.hass.store
        self.primary = (SUNDAY, "23225")
        self.general = (SUNDAY, "0")
        self.today = bjc.sensor.BJCTodayScheduleSensor(self.c, self.entry)
        self.tomorrow = bjc.sensor.BJCTomorrowScheduleSensor(self.c, self.entry)
        self.status = bjc.sensor.BJCNewsletterStatusSensor(self.c, self.entry)

    async def refresh(self):
        self.c.data = await self.c._async_update_data()

    async def test_preserves_dashboard_contract_without_api_keys(self):
        await self.refresh()
        self.assertEqual(self.status.native_value, "ready")
        self.assertEqual(self.today.native_value, "2026-12-16")
        self.assertEqual(self.tomorrow.native_value, "2026-12-17")
        self.assertIn("7:05 AM", self.today.extra_state_attributes["schedule"])
        self.assertIn("5:21 PM", self.today.extra_state_attributes["schedule"])
        self.assertEqual(self.today._attr_unique_id, "fixture_today_schedule")
        self.assertEqual(self.tomorrow._attr_unique_id, "fixture_tomorrow_schedule")
        self.assertEqual(self.status._attr_unique_id, "fixture_newsletter_status")
        self.assertEqual(self.status.extra_state_attributes["last_error"], "")

    async def test_missing_unreadable_and_legacy_caches_rebuild(self):
        for cached in (None, 123, OSError("private"), {"schedule": {"weekly": "old"}},
                       {"pages": {"2026-12-13:23225": {"schedule": "stale"}}}):
            coordinator, _ = make(Store(cached))
            await coordinator.async_load_from_cache()
            await coordinator.async_config_entry_first_refresh()
            self.assertTrue(coordinator.for_date(NOW.date())["has_dated_schedule"])
            self.assertIn(self.primary, coordinator.hass.session.requests)
            self.assertNotIn("old", str(coordinator.data.pages))

    async def test_same_url_changed_schedule_and_general_throttling(self):
        await self.refresh()
        first = self.status.extra_state_attributes["last_processed"]
        self.now += timedelta(hours=1)
        await self.refresh()
        self.assertEqual(first, self.status.extra_state_attributes["last_processed"])
        self.session.responses[self.primary] = Response(week().replace("5:21pm", "5:38pm"))
        self.now += timedelta(hours=1)
        await self.refresh()
        self.assertNotEqual(first, self.status.extra_state_attributes["last_processed"])
        self.assertIn("5:38 PM", self.today.extra_state_attributes["schedule"])
        self.assertNotIn("5:21 PM", self.today.extra_state_attributes["schedule"])
        self.assertEqual(self.session.requests.count(self.primary), 3)
        self.assertEqual(self.session.requests.count(self.general), 1)
        self.now += timedelta(hours=4)
        await self.refresh()
        self.assertEqual(self.session.requests.count(self.general), 2)

    async def test_corrupt_cache_after_success_rebuilds(self):
        await self.refresh()
        self.store.data["pages"]["2026-12-13:23225"]["days"]["2026-12-16"] = [[900, "old"]]
        restarted, _ = make(self.store)
        await restarted.async_load_from_cache()
        self.assertFalse(restarted.for_date(NOW.date())["has_dated_schedule"])
        await restarted.async_config_entry_first_refresh()
        self.assertTrue(restarted.for_date(NOW.date())["has_dated_schedule"])

    async def test_failure_after_success_never_presents_old_times_as_verified(self):
        await self.refresh()
        verified = self.status.extra_state_attributes["last_verified"]
        self.session.responses[self.primary] = TimeoutError("sensitive fixture")
        self.now += timedelta(hours=1)
        await self.refresh()
        attrs = self.today.extra_state_attributes
        self.assertIsNone(self.today.native_value)
        self.assertFalse(attrs["has_dated_schedule"])
        self.assertIn("Shacharis", attrs["cached_schedule"])
        self.assertNotIn("Shacharis", attrs["schedule"])
        self.assertEqual(self.status.native_value, "error")
        self.assertEqual(self.status.extra_state_attributes["last_verified"], verified)
        self.assertNotIn("sensitive", str(self.status.extra_state_attributes))
        self.now += timedelta(hours=5)
        self.assertNotIn("cached_schedule", self.today.extra_state_attributes)
        self.session.responses.clear()
        await self.refresh()
        self.assertEqual(self.status.native_value, "ready")

    async def test_restart_during_outage(self):
        await self.refresh()
        restarted, _ = make(self.store)
        await restarted.async_load_from_cache()
        restarted.hass.session.responses[self.primary] = Response("no", 503)
        await restarted.async_config_entry_first_refresh()
        attrs = restarted.for_date(NOW.date())
        self.assertFalse(attrs["has_dated_schedule"])
        self.assertEqual(attrs["freshness"], "unconfirmed")
        self.assertNotIn("Shacharis", attrs["schedule"])

    async def test_partial_day_does_not_inherit_previous_edition(self):
        await self.refresh()
        self.session.responses[self.primary] = Response(week(override={
            3: row("7:00am", "Shacharis"),
            4: row("7:15am", "Shacharis") + row("6:00pm", "Maariv"),
        }))
        await self.refresh()
        self.assertIsNone(self.today.native_value)
        self.assertEqual(self.today.extra_state_attributes["freshness"], "incomplete")
        self.assertNotIn("5:21", self.today.extra_state_attributes["schedule"])
        self.assertIn("6:00 PM", self.tomorrow.extra_state_attributes["schedule"])
        self.assertEqual(self.status.native_value, "error")

    async def test_missing_tomorrow_marks_status_partial(self):
        self.session.responses[self.primary] = Response(week(override={4: ""}))
        await self.refresh()
        self.assertEqual(self.today.native_value, "2026-12-16")
        self.assertIsNone(self.tomorrow.native_value)
        self.assertEqual(self.status.native_value, "partial")

    async def test_wrong_calendar_wrong_week_and_http_failures(self):
        for bad in (Response(week(SUNDAY + timedelta(days=7))), Response(week()[:-60]),
                    Response(week(calendar="0")), Response("x" * 1_000_001),
                    Response(week(), 302), Response(week(), 429), Response("private", 403),
                    Response(week(), mime="application/json")):
            self.session.responses[self.primary] = bad
            await self.refresh()
            self.assertEqual(self.status.native_value, "error")
            self.assertIsNone(self.today.native_value)
            self.assertNotIn("private", str(self.status.extra_state_attributes))

    async def test_general_events_cannot_override_service_times(self):
        extra = (row("5:13pm", "Candle Lighting") + row("9:00am", "Shacharis")
                 + row("10:00am", "Youth Groups"))
        self.session.responses[self.general] = Response(week(calendar="0", override={3: extra}))
        await self.refresh()
        text = self.today.extra_state_attributes["schedule"]
        self.assertIn("Youth Groups", text)
        self.assertNotIn("5:13 PM", text)
        self.assertNotIn("9:00 AM", text)
        self.assertEqual(text.count("Shacharis"), 1)

    async def test_optional_failure_keeps_services(self):
        self.session.responses[self.general] = Response("bad")
        await self.refresh()
        self.assertTrue(self.today.extra_state_attributes["has_dated_schedule"])
        self.assertEqual(self.status.native_value, "partial")
        self.assertEqual(self.today.extra_state_attributes["general_events"], "missing")

    async def test_optional_calendar_disabled(self):
        coordinator, _ = make(events=False)
        await coordinator.async_config_entry_first_refresh()
        self.assertEqual(coordinator.hass.session.requests, [self.primary])
        self.assertEqual(coordinator.for_date(NOW.date())["general_events"], "disabled")

    async def test_eastern_midnight_rollover_without_network(self):
        self.now = datetime(2026, 12, 17, 4, 59, tzinfo=timezone.utc)
        await self.refresh()
        self.assertEqual(self.today.native_value, "2026-12-16")
        requests = list(self.session.requests)
        await self.today.async_added_to_hass()
        self.now += timedelta(minutes=1)
        self.today._tick(self.now)
        self.today.async_write_ha_state.assert_called_once()
        self.today.async_on_remove.assert_called_once()
        self.assertEqual(self.today.native_value, "2026-12-17")
        self.assertEqual(self.tomorrow.native_value, "2026-12-18")
        self.assertEqual(self.session.requests, requests)

    async def test_saturday_through_sunday_uses_next_week_and_bounds_cache(self):
        self.now = datetime(2026, 12, 20, 4, 55, tzinfo=timezone.utc)
        await self.refresh()
        self.assertEqual(self.today.native_value, "2026-12-19")
        self.assertEqual(self.tomorrow.native_value, "2026-12-20")
        self.assertEqual(len(self.c.data.pages), 4)
        self.now += timedelta(minutes=5)
        self.assertEqual(self.today.native_value, "2026-12-20")
        self.assertEqual(self.tomorrow.native_value, "2026-12-21")
        await self.refresh()
        self.assertEqual(len(self.c.data.pages), 2)

    async def test_year_boundary_and_dst(self):
        for stamp, expected in (
            ((2027, 1, 1, 4), "2026-12-31"), ((2027, 1, 1, 5), "2027-01-01"),
            ((2027, 3, 14, 6), "2027-03-14"), ((2027, 3, 14, 7), "2027-03-14"),
            ((2027, 11, 7, 5), "2027-11-07"), ((2027, 11, 7, 6), "2027-11-07"),
        ):
            self.now = datetime(*stamp, tzinfo=timezone.utc)
            await self.refresh()
            self.assertEqual(self.today.native_value, expected)

    async def test_cache_write_failure_is_visible_and_retried(self):
        self.store.fail = True
        await self.refresh()
        self.assertTrue(self.today.extra_state_attributes["has_dated_schedule"])
        self.assertEqual(self.status.native_value, "partial")
        self.store.fail = False
        await self.refresh()
        self.assertEqual(self.status.native_value, "ready")
        self.assertEqual(self.store.writes, 1)

    async def test_cancel_propagates(self):
        self.session.responses[self.primary] = asyncio.CancelledError()
        with self.assertRaises(asyncio.CancelledError):
            await self.refresh()

    async def test_no_key_setup_and_safe_options(self):
        form = bjc.config_flow.BJCNewsletterConfigFlow()
        form.async_set_unique_id = AsyncMock()
        form._abort_if_unique_id_configured = Mock()
        form.async_create_entry = Mock(side_effect=lambda **kwargs: kwargs)
        result = await form.async_step_user({"include_events": False})
        self.assertEqual(result["data"], {})
        opt = form.async_get_options_flow(self.entry)
        opt.config_entry = self.entry
        opt.async_create_entry = Mock(side_effect=lambda **kwargs: kwargs)
        result = await opt.async_step_init({"include_events": True})
        self.assertTrue(result["data"]["include_events"])
        self.assertEqual(result["data"]["last_attempted_url"], "old")
