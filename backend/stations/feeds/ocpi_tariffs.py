"""OCPI 2.2 tariffs (as NDW publishes them) -> the ad-hoc model.Price that applies right now.

A tariff is a list of elements, each with price components (ENERGY per kWh, FLAT per session, TIME per hour,
PARKING_TIME) and optional restrictions (time of day, dates, weekdays, session duration, ...). Per component
type, the first element whose restrictions match is the one that applies (OCPI 2.2, "Tariff module").

We evaluate it for "now" at the start of a session: time and date restrictions are checked, elements that only
apply later in a session (min_duration, min_kwh: e.g. idle fees after 2 hours) are skipped, and parking fees are
left out. Prices with a stated VAT rate are converted to incl. VAT; without one they're shown as published.
"""
from datetime import datetime, timedelta, timezone

from ..model import Price, with_vat

from .common import iter_json_array

COMPONENTS = ("ENERGY", "FLAT", "TIME")
LATER_IN_SESSION = ("min_duration", "min_kwh")
WEEKDAYS = ("MONDAY", "TUESDAY", "WEDNESDAY", "THURSDAY", "FRIDAY", "SATURDAY", "SUNDAY")


def load(text_stream):
    """Streams a JSON array of OCPI tariffs -> {tariff id: (currency, [(restrictions, {type: (price, vat)})])}."""
    tariffs = {}
    for tariff in iter_json_array(text_stream):
        elements = []
        for element in tariff.get("elements") or []:
            restrictions = {k: v for k, v in (element.get("restrictions") or {}).items() if v not in (None, [], "")}
            components = {}
            for component in element.get("price_components") or []:
                components.setdefault(component.get("type"), (component.get("price"), component.get("vat")))
            elements.append((restrictions, components))
        tariffs[tariff["id"]] = (tariff.get("currency") or "EUR", elements)
    return tariffs


def price_now(tariff, local_now):
    """tariff: one value of load(). local_now: naive local time where the charger is. -> Price or None."""
    currency, elements = tariff
    values = {}
    for kind in COMPONENTS:
        for restrictions, components in elements:
            if kind in components and _applies(restrictions, local_now):
                values[kind] = with_vat(*components[kind])
                break
    if not any(values.values()):
        return None  # free, or nothing that applies now: don't claim a price
    return Price(per_kwh=values.get("ENERGY"), per_session=values.get("FLAT"), per_hour=values.get("TIME"),
                 currency=currency)


def _applies(restrictions, now):
    if any(restrictions.get(key) for key in LATER_IN_SESSION):
        return False
    today, time = now.strftime("%Y-%m-%d"), now.strftime("%H:%M")
    if "start_date" in restrictions and today < restrictions["start_date"]:
        return False
    if "end_date" in restrictions and today >= restrictions["end_date"]:
        return False
    if "day_of_week" in restrictions and WEEKDAYS[now.weekday()] not in restrictions["day_of_week"]:
        return False
    start, end = restrictions.get("start_time"), restrictions.get("end_time")
    if start and end:
        # end before start: the window crosses midnight (e.g. 23:00-07:00)
        return start <= time < end if start <= end else (time >= start or time < end)
    return (not start or time >= start) and (not end or time < end)


def central_european_now(utc_now=None):
    """Local time in NL/BE/LU (CET, CEST in summer) without needing tz data in the container."""
    utc_now = utc_now or datetime.now(timezone.utc)
    year = utc_now.year
    summer_starts = _last_sunday(year, 3).replace(hour=1, tzinfo=timezone.utc)  # EU: 01:00 UTC
    summer_ends = _last_sunday(year, 10).replace(hour=1, tzinfo=timezone.utc)
    offset = 2 if summer_starts <= utc_now < summer_ends else 1
    return (utc_now + timedelta(hours=offset)).replace(tzinfo=None)


def _last_sunday(year, month):
    first_of_next = datetime(year + (month == 12), month % 12 + 1, 1)
    last = first_of_next - timedelta(days=1)
    return last - timedelta(days=(last.weekday() - 6) % 7)
