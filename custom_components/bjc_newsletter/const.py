"""Public calendar sources and stable Home Assistant entity identifiers."""

from datetime import timedelta

DOMAIN = "bjc_newsletter"
NAME = "BJC Newsletter"
SENSOR_TODAY = "today_schedule"
SENSOR_TOMORROW = "tomorrow_schedule"
SENSOR_STATUS = "newsletter_status"

TIME_ZONE = "America/New_York"
BJC_SITE = "https://www.bocajewishcenter.org"
INSIDER_URL = f"{BJC_SITE}/insider"
MINYANIM = "23225"
GENERAL = "0"
INCLUDE_EVENTS = "include_events"

POLL_INTERVAL = timedelta(hours=1)
GENERAL_INTERVAL = timedelta(hours=6)
MAX_AGE = timedelta(hours=6)
MAX_EVENT_AGE = timedelta(hours=12)
MAX_BYTES = 1_000_000
