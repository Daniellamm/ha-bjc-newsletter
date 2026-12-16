"""Keep the existing BJC sensor IDs and publish only verified times as current."""

from __future__ import annotations

from datetime import timedelta

from homeassistant.components.sensor import SensorEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.event import async_track_utc_time_change
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import (
    BJC_SITE, DOMAIN, INSIDER_URL, MINYANIM, NAME,
    SENSOR_STATUS, SENSOR_TODAY, SENSOR_TOMORROW,
)
from .coordinator import BJCNewsletterCoordinator
from .schedule import sunday_for


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    coordinator = hass.data[DOMAIN][entry.entry_id]
    async_add_entities([
        BJCTodayScheduleSensor(coordinator, entry),
        BJCTomorrowScheduleSensor(coordinator, entry),
        BJCNewsletterStatusSensor(coordinator, entry),
    ])


class BJCBaseSensor(CoordinatorEntity[BJCNewsletterCoordinator], SensorEntity):
    _attr_has_entity_name = True

    def __init__(self, coordinator, entry, key):
        super().__init__(coordinator)
        self._attr_unique_id = f"{entry.entry_id}_{key}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)},
            name=NAME,
            manufacturer="Boca Jewish Center",
            model="Weekly Newsletter",
            configuration_url=f"{BJC_SITE}/weekday-minyanim",
        )

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        # Every Eastern midnight falls on a UTC hour, including DST changes.
        # Refresh the display without an HTTP request or an HA time zone assumption.
        self.async_on_remove(
            async_track_utc_time_change(self.hass, self._tick, minute=0, second=0)
        )

    @callback
    def _tick(self, _now):
        self.async_write_ha_state()


class BJCTodayScheduleSensor(BJCBaseSensor):
    _attr_name = "Today's Schedule"
    _attr_icon = "mdi:calendar-today"
    offset = 0
    key = SENSOR_TODAY

    def __init__(self, coordinator, entry):
        super().__init__(coordinator, entry, self.key)

    @property
    def native_value(self) -> str | None:
        attrs = self.extra_state_attributes
        return attrs["date"] if attrs["has_dated_schedule"] else None

    @property
    def extra_state_attributes(self) -> dict:
        day = self.coordinator.local_day() + timedelta(days=self.offset)
        return self.coordinator.for_date(day)


class BJCTomorrowScheduleSensor(BJCTodayScheduleSensor):
    _attr_name = "Tomorrow's Schedule"
    _attr_icon = "mdi:calendar-arrow-right"
    offset = 1
    key = SENSOR_TOMORROW


class BJCNewsletterStatusSensor(BJCBaseSensor):
    _attr_name = "Newsletter Status"
    _attr_icon = "mdi:newspaper"

    def __init__(self, coordinator, entry):
        super().__init__(coordinator, entry, SENSOR_STATUS)

    def _summary(self):
        today = self.coordinator.local_day()
        current = self.coordinator.for_date(today)
        tomorrow = self.coordinator.for_date(today + timedelta(days=1))
        state = self.coordinator.data
        warnings = []
        if not current["has_dated_schedule"]:
            warnings.append("Today’s schedule is " + current["freshness"] + ".")
        if not tomorrow["has_dated_schedule"]:
            warnings.append("Tomorrow’s schedule is " + tomorrow["freshness"] + ".")
        if any(day["general_events"] == "missing" and day["has_dated_schedule"]
               for day in (current, tomorrow)):
            warnings.append("Additional general events could not be verified.")
        if state.storage_error:
            warnings.append("The latest cache could not be saved.")
        return current, tomorrow, warnings

    @property
    def native_value(self) -> str:
        current, _, warnings = self._summary()
        if not current["has_dated_schedule"]:
            return "error"
        return "partial" if warnings else "ready"

    @property
    def extra_state_attributes(self) -> dict:
        current, tomorrow, warnings = self._summary()
        state = self.coordinator.data
        week = sunday_for(self.coordinator.local_day())
        page = state.pages.get(f"{week.isoformat()}:{MINYANIM}")
        return {
            "newsletter_url": INSIDER_URL,
            "source_url": current["source_url"],
            "last_checked": state.checked.isoformat() if state.checked else None,
            "last_processed": page.changed.isoformat() if page else None,
            "last_verified": current["last_verified"],
            "today": current["freshness"],
            "tomorrow": tomorrow["freshness"],
            "last_error": " ".join(warnings),
        }
