"""Fetch complete, explicitly dated weeks from BJC's public ShulCloud calendars."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
import logging
from zoneinfo import ZoneInfo

import aiohttp
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.storage import Store
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator
from homeassistant.util import dt as dt_util

from .calendar_parser import parse_week
from .const import (
    DOMAIN, GENERAL, GENERAL_INTERVAL, INCLUDE_EVENTS, MAX_BYTES,
    MINYANIM, POLL_INTERVAL,
)
from .schedule import Snapshot, daily, sunday_for, week_url

_LOGGER = logging.getLogger(__name__)
_HEADERS = {
    "Accept": "text/html,application/xhtml+xml",
    "User-Agent": "BJC-Newsletter/1.4 (Home Assistant; +https://github.com/Daniellamm/ha-bjc-newsletter)",
}


@dataclass
class CalendarState:
    pages: dict[str, Snapshot] = field(default_factory=dict)
    failures: set[str] = field(default_factory=set)
    checked: datetime | None = None
    storage_error: bool = False


class BJCNewsletterCoordinator(DataUpdateCoordinator[CalendarState]):
    """Fetch once per hour, independently of how many sensors/dashboard views exist."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry, zone: ZoneInfo) -> None:
        super().__init__(
            hass, _LOGGER, name=DOMAIN, config_entry=entry, update_interval=POLL_INTERVAL
        )
        self.zone = zone
        self.include_events = entry.options.get(INCLUDE_EVENTS, True)
        self._session = async_get_clientsession(hass)
        # The old PDF cache is deliberately left untouched for a code rollback.
        self._store = Store(hass, 1, f"{DOMAIN}.calendar.{entry.entry_id}", atomic_writes=True)
        self.data = CalendarState()

    def local_day(self) -> date:
        return dt_util.utcnow().astimezone(self.zone).date()

    def for_date(self, target: date) -> dict:
        return daily(
            target, dt_util.utcnow(), self.data.pages, self.data.failures, self.include_events
        )

    async def async_load_from_cache(self) -> None:
        """Accept only versioned, intact snapshots. A miss never suppresses a fetch."""
        try:
            raw = await self._store.async_load()
        except Exception as err:
            _LOGGER.warning("Unable to read BJC cache (%s)", type(err).__name__)
            return
        if not isinstance(raw, dict) or not isinstance(raw.get("pages"), dict):
            return
        now = dt_util.utcnow()
        for key, value in raw["pages"].items():
            try:
                page = Snapshot.restore(value, now)
            except (ValueError, TypeError, OverflowError):
                continue
            if page.key == key:
                self.data.pages[key] = page

    async def _fetch_week(self, start: date, calendar: str) -> Snapshot:
        url = week_url(start, calendar)
        async with self._session.get(
            url, headers=_HEADERS, allow_redirects=False, raise_for_status=False,
            timeout=aiohttp.ClientTimeout(total=15),
        ) as response:
            if response.status != 200 or response.content_type != "text/html":
                raise ValueError(f"Unexpected calendar response (HTTP {response.status})")
            body = bytearray()
            async for chunk in response.content.iter_chunked(32768):
                if len(body) + len(chunk) > MAX_BYTES:
                    raise ValueError("Calendar exceeds the size limit")
                body.extend(chunk)
        # Parsing HTML is CPU work. Keep it off the HA event loop.
        days = await self.hass.async_add_executor_job(
            parse_week, body.decode("utf-8-sig"), start, calendar
        )
        old = self.data.pages.get(f"{start.isoformat()}:{calendar}")
        now = dt_util.utcnow()
        changed = old.changed if old and old.days == days and old.changed <= now else now
        return Snapshot(start, calendar, days, now, changed)

    async def _async_update_data(self) -> CalendarState:
        now = dt_util.utcnow()
        local = now.astimezone(self.zone)
        start = sunday_for(local.date())
        weeks = [start]
        # Saturday's tomorrow needs the next Sunday. Prefetch on Friday evening.
        if local.weekday() == 5 or (local.weekday() == 4 and local.hour >= 18):
            weeks.append(start + timedelta(days=7))

        calendars = (MINYANIM, GENERAL) if self.include_events else (MINYANIM,)
        state = CalendarState()
        pending = {}
        for week in weeks:
            for source in calendars:
                key = f"{week.isoformat()}:{source}"
                old = self.data.pages.get(key)
                if old is not None:
                    state.pages[key] = old
                if (source == GENERAL and old and key not in self.data.failures
                        and timedelta(0) <= now - old.checked < GENERAL_INTERVAL):
                    continue
                pending[key] = self._fetch_week(week, source)

        # One bad source must not block a valid independent week or services feed.
        replies = await asyncio.gather(*pending.values(), return_exceptions=True)
        for key, reply in zip(pending, replies, strict=True):
            if isinstance(reply, asyncio.CancelledError):
                raise reply
            if isinstance(reply, Exception):
                state.failures.add(key)
                _LOGGER.warning("BJC calendar %s unavailable (%s)", key, type(reply).__name__)
                continue
            state.pages[key] = reply

        state.checked = dt_util.utcnow()
        if state.pages != self.data.pages or self.data.storage_error:
            try:
                await self._store.async_save({
                    "pages": {key: page.serialize() for key, page in state.pages.items()}
                })
            except Exception as err:
                state.storage_error = True
                _LOGGER.warning("BJC cache save failed (%s)", type(err).__name__)
        return state
