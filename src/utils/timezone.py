from datetime import UTC, datetime, tzinfo
from functools import cache
from zoneinfo import ZoneInfo, available_timezones


@cache
def timezone_names() -> tuple[str, ...]:
    return tuple(sorted(available_timezones()))


def display_timezone(name: str, default: tzinfo | str) -> tzinfo:
    zone = name or default
    return ZoneInfo(zone) if isinstance(zone, str) else zone


def browser_timezone(zone: tzinfo) -> str:
    if isinstance(zone, ZoneInfo):
        return zone.key
    return zone.tzname(None).removeprefix("UTC") or "UTC"


def as_utc(value: datetime) -> datetime:
    """Normalize absolute timestamps; legacy offset-less values mean UTC."""
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def parse_datetime(value: str, local_zone: tzinfo = UTC, *, previous: datetime | None = None) -> datetime:
    """Interpret a form's wall time, or preserve an explicitly supplied offset."""
    if "T" not in value and " " not in value:
        raise ValueError("Invalid time")
    try:
        parsed = datetime.fromisoformat(value)
        if parsed.tzinfo is not None:
            return as_utc(parsed)
        if previous is not None:
            # Keep the exact stored instant when saving an unchanged form.
            wall_time = as_utc(previous).astimezone(local_zone).replace(tzinfo=None)
            if parsed == wall_time.replace(microsecond=0):
                return as_utc(previous)

        candidates = set()
        for fold in (0, 1):
            instant = parsed.replace(tzinfo=local_zone, fold=fold).astimezone(UTC)
            if instant.astimezone(local_zone).replace(tzinfo=None) == parsed:
                candidates.add(instant)
    except (ValueError, OverflowError):
        raise ValueError("Invalid time") from None
    if not candidates:
        raise ValueError(
            f"This local time is skipped when clocks move forward in {local_zone}. "
            "Choose a time outside the skipped period, or set your account time zone to UTC and try again."
        )
    if len(candidates) > 1:
        offsets = " or ".join(
            f"UTC{instant.astimezone(local_zone).isoformat()[-6:]}" for instant in sorted(candidates)
        )
        raise ValueError(
            f"This local time occurs twice when clocks move back in {local_zone} ({offsets}). "
            "Choose a time outside the repeated period, or set your account time zone to UTC and try again."
        )
    return candidates.pop()


def datetime_input(value: datetime | None, zone: tzinfo) -> str:
    if value is None:
        return ""
    return as_utc(value).astimezone(zone).replace(tzinfo=None).isoformat(timespec="seconds")
