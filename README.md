# BJC Newsletter for Home Assistant

Version 1.4.0 uses the [Boca Jewish Center Minyan Times calendar](https://www.bocajewishcenter.org/weekday-minyanim) for dated services. It keeps Today’s Schedule, Tomorrow’s Schedule and Newsletter Status. The [current Insider](https://www.bocajewishcenter.org/insider) remains linked for announcements and items that appear only in the newsletter.

### Changes from 1.3.0

- The integration reads public calendar HTML. No paid service, AI model, browser session, API key, PDF upload or extra Python dependency is needed.
- Existing configuration entries retain their names and unique IDs. Old credentials and settings remain in the entry but are unused. Version 1.4.0 does not read, overwrite or delete the old newsletter cache or watch folder.
- The PDF watch folder and automatic newsletter extraction are retired in this version. Verify special schedules against BJC. A complete public calendar week can still omit an event that appears in the Insider.
- Requires Home Assistant Core 2024.12 or later. Upgrade the existing integration in Marketplace and restart Home Assistant. For a first installation, add the custom repository as an integration, install, restart and add **BJC Newsletter** in Devices & services.

### Source and timing

The site embeds a ShulCloud week calendar. The integration requests the confirmed Minyanim calendar (23225) with an explicit week start and a four-digit year. It uses Boca Raton local dates, including daylight saving changes. The view rolls over at Eastern midnight without a network call.

Services refresh hourly. A Friday evening prefetch prepares Sunday before the weekend changes over. The optional General calendar (0) refreshes every six hours and provides additional timed programs. Disable it in the integration settings for services only. Recognized service and candle-lighting labels in General are filtered to avoid conflicting times. An unavailable General page never blocks the services calendar.

The integration checks seven consecutive dates, the selected calendar, event structure and explicit AM/PM times. It ignores untimed holiday headings and all-day entries. It deduplicates exact events while preserving different times for the same service. Each day must include recognizable morning and afternoon or evening services. This conservative check can hide a valid abbreviated or unusually labeled schedule. It cannot guarantee that every service is listed.

### Dashboard behavior

Use the entity IDs assigned by your Home Assistant registry. Existing dashboards can continue reading the `schedule` attribute. The state of each schedule sensor is the matching ISO date while verified, otherwise unknown. The attributes `date`, `freshness`, `has_dated_schedule`, `event_count`, `general_events`, `last_verified` and `source_url` explain the result.

```yaml
type: markdown
title: Today's BJC schedule
content: >-
  {{ state_attr('sensor.bjc_newsletter_today_s_schedule', 'schedule')
     | default('BJC schedule unavailable.', true) }}
```

The status sensor shows `ready` for both days, `partial` for a verified today with another issue, or `error` when today is unverified. Check `last_error`, `last_checked`, `last_processed` (last change in the current services week), `last_verified`, `today`, `tomorrow`, `source_url` and `newsletter_url`. A verification timestamp refers to the most recent structurally valid page. Check the day’s freshness too.

### Failure handling

The integration keeps independent, checksummed snapshots of the current week and at most one upcoming week, saved atomically through Home Assistant storage. It does not reuse old weekly text or combine a partial edition with earlier service times. Every services poll rechecks the same URL, including after a cache miss or corruption.

If a fetch fails, the main schedule shows a warning and the sensor loses its verified date. A separate `cached_schedule` may contain that date’s previously checked service times for less than six hours. It is never rendered in the normal schedule. When a service page expires or a day is incomplete, times are withheld. General events expire after twelve hours. The next poll retries failed sources.

### Development

The mock-only suite uses Python 3.12+ and the standard library. Run `python3 -B -m unittest discover -s tests -v` in an isolated checkout. The historical scripts at the repository root concern the former PDF pipeline and can call external services. They are outside this suite.

## License

The integration code is available under the [MIT License](LICENSE). Shul calendars, newsletters and other third-party content remain subject to their respective terms.
