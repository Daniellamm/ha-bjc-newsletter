"""Import the real component with minimal, isolated HA/aiohttp doubles."""

from datetime import date, datetime, timedelta, timezone
from importlib import import_module
import json
from pathlib import Path
import sys
from types import ModuleType, SimpleNamespace as NS
from unittest.mock import Mock, patch
from urllib.parse import parse_qs, urlsplit
from zoneinfo import ZoneInfo


class Coordinator:
    @classmethod
    def __class_getitem__(cls, item):
        return cls

    def __init__(self, hass, *args, **kwargs):
        self.hass = hass

    async def async_config_entry_first_refresh(self):
        self.data = await self._async_update_data()


class Entity:
    @classmethod
    def __class_getitem__(cls, item):
        return cls

    def __init__(self, coordinator):
        self.coordinator = coordinator
        self.hass = coordinator.hass
        self.async_write_ha_state = Mock()
        self.async_on_remove = Mock()

    async def async_added_to_hass(self):
        pass


class ConfigFlow:
    def __init_subclass__(cls, **kwargs):
        pass


ZONE = ZoneInfo("America/New_York")
SUNDAY = date(2026, 12, 13)
NOW = datetime(2026, 12, 16, 20, tzinfo=timezone.utc)


def _load():
    modules = {}

    def stub(path, **attrs):
        if path not in modules:
            modules[path] = ModuleType(path)
            if "." in path:
                parent, child = path.rsplit(".", 1)
                setattr(stub(parent), child, modules[path])
        vars(modules[path]).update(attrs)
        return modules[path]

    async def zone(name):
        return ZoneInfo(name)

    stub("voluptuous", Schema=lambda x: x, Optional=lambda x, **kw: x)
    stub("aiohttp", ClientTimeout=NS)
    stub("homeassistant.core", HomeAssistant=object, callback=lambda fn: fn)
    stub("homeassistant.const", Platform=NS(SENSOR="sensor"))
    stub("homeassistant.config_entries", ConfigEntry=object, ConfigFlow=ConfigFlow, OptionsFlow=object)
    stub("homeassistant.components.sensor", SensorEntity=object)
    stub("homeassistant.exceptions", ConfigEntryNotReady=RuntimeError)
    stub("homeassistant.helpers.device_registry", DeviceInfo=dict)
    stub("homeassistant.helpers.entity_platform", AddEntitiesCallback=object)
    stub("homeassistant.helpers.event", async_track_utc_time_change=Mock())
    stub("homeassistant.helpers.update_coordinator", DataUpdateCoordinator=Coordinator,
         CoordinatorEntity=Entity)
    stub("homeassistant.helpers.aiohttp_client", async_get_clientsession=lambda hass: hass.session)
    stub("homeassistant.helpers.storage", Store=lambda hass, *args, **kw: hass.store)
    stub("homeassistant.util.dt", utcnow=lambda: NOW, async_get_time_zone=zone)
    package = stub("_bjc_components")
    package.__path__ = [str(Path(__file__).resolve().parents[1] / "custom_components")]
    with patch.dict(sys.modules, modules):
        name = "_bjc_components.bjc_newsletter"
        component = import_module(name)
        for mod in ("sensor", "config_flow"):
            import_module(f"{name}.{mod}")
        return component


bjc = _load()
clock = bjc.dt_util
co = bjc.coordinator
parse = bjc.calendar_parser.parse_week
schedule = bjc.schedule


def row(time, name):
    return (
        '<tr><td class="ce_time_start"><span class="ce_time">' + time + '</span></td>'
        '<td class="ce_time_end">&nbsp;</td><td class="ce_type"></td><td class="ce_desc">'
        '<div class="ce_event_name">' + name + '</div><div class="ce_event_location"></div>'
        '<div class="ce_event_desc">Other hours 11:45am</div></td></tr>'
    )


def week(start=SUNDAY, calendar="23225", override=None):
    """Synthetic ShulCloud HTML. No source pages or real user details."""
    header = '<input name="calendar" type="hidden" value="' + calendar + '"/>'
    blocks = [header]
    for i in range(7):
        day = start + timedelta(days=i)
        weekday = "Sunday Monday Tuesday Wednesday Thursday Friday Shabbos".split()[i]
        month = "January February March April May June July August September October November December".split()[day.month - 1]
        heading = f"{weekday}, {month} {day.day}, {day.year} &nbsp;&bull; Hebrew date"
        rows = row("7:05am", "Shacharis") + row("5:21pm", "Mincha/Maariv") if calendar == "23225" else ""
        if override is not None:
            rows = override.get(i, rows)
        blocks.append(
            f'<div class="calendar_day_view " id="day{i}"><h2>{heading}</h2>'
            f'<table class="ce_table ce_view_week"><tbody>{rows}</tbody></table></div>'
        )
    return "".join(blocks)


class Response:
    def __init__(self, html, status=200, mime="text/html"):
        self.status = status
        self.content_type = mime
        self.body = html.encode()
        self.content = self

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        return False

    async def iter_chunked(self, size):
        for i in range(0, len(self.body), size):
            yield self.body[i:i + size]


class Session:
    def __init__(self):
        self.responses = {}
        self.requests = []

    def get(self, url, **kwargs):
        parts = urlsplit(url)
        if (parts.scheme != "https" or parts.netloc != "www.bocajewishcenter.org"
                or parts.path != "/calendar" or kwargs["allow_redirects"] is not False):
            raise AssertionError("Unexpected network destination")
        args = parse_qs(parts.query)
        key = (date.fromisoformat(args["date_start_date"][0]), args["calendar"][0])
        self.requests.append(key)
        value = self.responses.get(key)
        if isinstance(value, BaseException):
            raise value
        return value or Response(week(*key))


class Store:
    def __init__(self, data=None):
        self.data = data
        self.fail = False
        self.writes = 0

    async def async_load(self):
        if isinstance(self.data, Exception):
            raise self.data
        return self.data

    async def async_save(self, data):
        if self.fail:
            raise OSError("fixture")
        self.data = json.loads(json.dumps(data))
        self.writes += 1


async def executor(func, *args):
    return func(*args)


def make(store=None, events=True):
    hass = NS(session=Session(), store=store or Store(), async_add_executor_job=executor)
    entry = NS(entry_id="fixture", options={"include_events": events,
               "current_newsletter_url": "old", "last_attempted_url": "old"})
    return co.BJCNewsletterCoordinator(hass, entry, ZONE), entry
