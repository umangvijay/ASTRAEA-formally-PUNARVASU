"""Recurrence clock (Phase 10, 10.3) — the ONE place schedule time is computed.

Rules the phase contract pins:

- Timezone-aware instants everywhere; the wall-clock schedule lives in the
  schedule's IANA timezone and is resolved to UTC instants via zoneinfo.
- DST is never hand-waved: a wall time missing inside a spring-forward gap and
  a wall time that happens twice in a fall-back fold each carry an explicit
  annotation on the produced occurrence (dst_gap / dst_ambiguous) and a
  deterministic resolution (gap → the post-gap instant; fold → the earlier
  instant, fold=0).
- Short months and leap days clamp (Jan-31 monthly → Feb-28/29; Feb-29 →
  Feb-28 in common years) — a schedule never silently skips a month.
- Excluded dates (exdates) are LOCAL calendar dates — a chosen holiday list is
  the operator's input, never a universal calendar (the contract forbids
  assuming one).
- All functions take `now`/`from_utc` as parameters — the injectable clock.
  No module-level time reads here.

The supported RRULE subset is deliberately small and fully deterministic:
FREQ=MINUTELY|HOURLY|DAILY|WEEKLY|MONTHLY with INTERVAL, BYDAY (weekly),
BYMONTHDAY (monthly, -1 = last day), BYHOUR/BYMINUTE (time of day; defaults to
dtstart's local time), COUNT and UNTIL. Anything else is rejected loudly —
never approximately honored.
"""

from __future__ import annotations

import calendar
import datetime as dt
from dataclasses import dataclass
from zoneinfo import ZoneInfo

MINUTELY, HOURLY, DAILY, WEEKLY, MONTHLY = "MINUTELY", "HOURLY", "DAILY", "WEEKLY", "MONTHLY"
SUPPORTED_FREQS = {MINUTELY, HOURLY, DAILY, WEEKLY, MONTHLY}
_WEEKDAYS = {"MO": 0, "TU": 1, "WE": 2, "TH": 3, "FR": 4, "SA": 5, "SU": 6}
MAX_EXPANSION = 5000  # hard iteration bound: a rule must terminate or be rejected


class RuleError(ValueError):
    """The recurrence rule is invalid or uses unsupported syntax."""


class TimezoneError(ValueError):
    """The timezone name is not a usable IANA zone."""


@dataclass(frozen=True)
class Occurrence:
    """One deterministic candidate: the nominal UTC instant plus the local-time
    explanation (10.2 requires retaining local-time/offset information)."""
    nominal_utc: dt.datetime
    local_time: str          # local wall clock "YYYY-MM-DD HH:MM" in the schedule tz
    utc_offset_minutes: int
    dst_ambiguous: bool
    dst_gap: bool


def validate_timezone(name: str) -> ZoneInfo:
    try:
        return ZoneInfo(name)
    except Exception as exc:  # noqa: BLE001 — any zoneinfo failure is invalid input
        raise TimezoneError(f"unsupported timezone {name!r}") from exc


def parse_rule(rrule: str) -> dict:
    """Parse + validate the supported subset. Returns the normalized parts.
    Raises RuleError on anything unsupported — never silently approximates."""
    if not rrule or not isinstance(rrule, str):
        raise RuleError("rrule must be a non-empty string")
    parts: dict[str, str] = {}
    for chunk in rrule.upper().split(";"):
        chunk = chunk.strip()
        if not chunk:
            continue
        if "=" not in chunk:
            raise RuleError(f"invalid rrule fragment {chunk!r}")
        k, v = chunk.split("=", 1)
        k = k.strip()
        if k not in {"FREQ", "INTERVAL", "BYHOUR", "BYMINUTE", "BYDAY",
                     "BYMONTHDAY", "COUNT", "UNTIL"}:
            raise RuleError(f"unsupported rrule key {k!r} (deterministic subset only)")
        if k in parts:
            raise RuleError(f"duplicate rrule key {k!r}")
        parts[k] = v.strip()
    freq = parts.get("FREQ", "")
    if freq not in SUPPORTED_FREQS:
        raise RuleError(f"FREQ must be one of {sorted(SUPPORTED_FREQS)}")
    interval = 1
    if "INTERVAL" in parts:
        try:
            interval = int(parts["INTERVAL"])
        except ValueError as exc:
            raise RuleError("INTERVAL must be an integer") from exc
        if interval < 1 or interval > 1000:
            raise RuleError("INTERVAL out of range (1..1000)")
    hour, minute = None, None
    if freq == HOURLY and "BYHOUR" in parts:
        raise RuleError("BYHOUR is not supported with FREQ=HOURLY")
    if "BYHOUR" in parts:
        try:
            hour = int(parts["BYHOUR"])
        except ValueError as exc:
            raise RuleError("BYHOUR must be an integer") from exc
        if not 0 <= hour <= 23:
            raise RuleError("BYHOUR out of range")
    if "BYMINUTE" in parts:
        try:
            minute = int(parts["BYMINUTE"])
        except ValueError as exc:
            raise RuleError("BYMINUTE must be an integer") from exc
        if not 0 <= minute <= 59:
            raise RuleError("BYMINUTE out of range")
    byday: list[int] = []
    if "BYDAY" in parts:
        if freq != WEEKLY:
            raise RuleError("BYDAY is only supported with FREQ=WEEKLY")
        for token in parts["BYDAY"].split(","):
            token = token.strip()
            if token not in _WEEKDAYS:
                raise RuleError(f"BYDAY token {token!r} unsupported (use MO..SU)")
            byday.append(_WEEKDAYS[token])
        if not byday:
            raise RuleError("BYDAY must list at least one weekday")
    if freq == MINUTELY and ("BYHOUR" in parts or "BYMINUTE" in parts):
        raise RuleError("BYHOUR/BYMINUTE are not supported with FREQ=MINUTELY")
    bymonthday: int | None = None
    if "BYMONTHDAY" in parts:
        if freq != MONTHLY:
            raise RuleError("BYMONTHDAY is only supported with FREQ=MONTHLY")
        try:
            bymonthday = int(parts["BYMONTHDAY"])
        except ValueError as exc:
            raise RuleError("BYMONTHDAY must be an integer") from exc
        if bymonthday != -1 and not 1 <= bymonthday <= 31:
            raise RuleError("BYMONTHDAY out of range (1..31 or -1 for last day)")
    count: int | None = None
    if "COUNT" in parts:
        try:
            count = int(parts["COUNT"])
        except ValueError as exc:
            raise RuleError("COUNT must be an integer") from exc
        if count < 1 or count > MAX_EXPANSION:
            raise RuleError(f"COUNT out of range (1..{MAX_EXPANSION})")
    until: dt.datetime | None = None
    if "UNTIL" in parts:
        try:
            until = dt.datetime.strptime(parts["UNTIL"], "%Y%m%dT%H%M%SZ").replace(
                tzinfo=dt.timezone.utc)
        except ValueError as exc:
            raise RuleError("UNTIL must be UTC basic format YYYYMMDDTHHMMSSZ") from exc
    if count is not None and until is not None:
        raise RuleError("COUNT and UNTIL are mutually exclusive (deterministic subset)")
    return {"freq": freq, "interval": interval, "hour": hour, "minute": minute,
            "byday": sorted(set(byday)), "bymonthday": bymonthday,
            "count": count, "until": until}


def _localize(tz: ZoneInfo, wall: dt.datetime) -> tuple[dt.datetime, bool, bool]:
    """Resolve a naive local wall time to an aware instant with explicit DST
    semantics (PEP 495). Returns (aware_utc, dst_ambiguous, dst_gap).

    The two PEP-495 interpretations decide everything:
    - SAME instant from fold=0 and fold=1 → the wall time is unambiguous.
    - fold=0 EARLIER than fold=1 → the wall time happens TWICE (fall-back
      fold): choose the EARLIER instant (fold=0) deterministically, annotated.
    - fold=0 LATER than fold=1 → the wall time does NOT exist (spring-forward
      gap): use the pre-transition interpretation — the first real instant at
      the intended wall reading — annotated as a gap."""
    u0 = wall.replace(tzinfo=tz, fold=0).astimezone(dt.timezone.utc)
    u1 = wall.replace(tzinfo=tz, fold=1).astimezone(dt.timezone.utc)
    if u0 == u1:
        return u0, False, False
    if u0 < u1:  # fold: the same wall clock twice — earlier instant wins
        return u0, True, False
    return u0, False, True  # gap: the wall clock is skipped — first real instant


def _iter_walls(rule, start, after_wall=None, limit=MAX_EXPANSION):
    """Jump by whole periods, keeping the original local anchor for defaults."""
    freq, interval = rule["freq"], rule["interval"]
    hour = start.hour if rule["hour"] is None else rule["hour"]
    minute = start.minute if rule["minute"] is None else rule["minute"]
    target = start if rule["count"] or after_wall is None else max(start, after_wall)
    cap = min(limit, rule["count"] or MAX_EXPANSION, MAX_EXPANSION)
    if cap <= 0:
        return
    anchor = start.replace(hour=hour, minute=minute, second=0, microsecond=0)
    if freq == MINUTELY:
        anchor = start
        step = dt.timedelta(minutes=interval)
    elif freq == HOURLY:
        step = dt.timedelta(hours=interval)
    elif freq == DAILY:
        step = dt.timedelta(days=interval)
    elif freq == WEEKLY:
        days = rule["byday"] or [start.weekday()]
        anchor -= dt.timedelta(days=start.weekday())
        step = dt.timedelta(weeks=interval)
    if freq == MONTHLY:
        month0 = start.year * 12 + start.month - 1
        index = max(0, (target.year * 12 + target.month - 1 - month0) // interval)
        requested = rule["bymonthday"] or start.day
    else:
        index = max(0, (target - anchor) // step)
    emitted = 0
    while emitted < cap:
        try:
            if freq == MONTHLY:
                year, month = divmod(month0 + index * interval, 12)
                if year > dt.MAXYEAR:
                    return
                last = calendar.monthrange(year, month + 1)[1]
                day = last if requested == -1 else min(requested, last)
                base = anchor.replace(year=year, month=month + 1, day=day)
            else:
                base = anchor + index * step
            for offset in (days if freq == WEEKLY else (0,)):
                candidate = base + dt.timedelta(days=offset)
                if candidate >= start:
                    yield candidate
                    emitted += 1
                    if emitted >= cap:
                        return
        except OverflowError:
            return
        index += 1


def candidates(tz: ZoneInfo, rule: dict, dtstart: dt.datetime, *,
               after_wall: dt.datetime | None = None,
               limit: int = MAX_EXPANSION) -> list[dt.datetime]:
    """Return local candidates before timezone resolution, preserving phase."""
    return list(_iter_walls(rule, dtstart, after_wall, limit))


def occurrences_between(schedule, *, from_utc: dt.datetime, to_utc: dt.datetime,
                        limit: int = 50) -> list[Occurrence]:
    """Every occurrence whose nominal UTC instant falls in [from_utc, to_utc),
    resolved through the schedule's timezone with DST annotations, UNTIL/count
    bounds applied and exdates removed. `schedule` needs: timezone, rrule,
    dtstart, exdates, window_start_min, window_end_min."""
    tz = validate_timezone(schedule.timezone)
    rule = parse_rule(schedule.rrule)
    dtstart_local = _as_local_wall(schedule.dtstart, tz)
    exdates = set(schedule.exdates or [])
    from_wall = from_utc.astimezone(tz).replace(tzinfo=None) - dt.timedelta(minutes=2)
    found: list[Occurrence] = []
    for wall in _iter_walls(rule, dtstart_local, from_wall):
        if len(found) >= limit:
            break
        if wall.strftime("%Y-%m-%d") in exdates:
            continue
        utc_val, ambiguous, gap = _localize(tz, wall)
        if rule["until"] is not None and utc_val > rule["until"]:
            break
        if utc_val < from_utc:
            continue
        if utc_val >= to_utc:
            break
        offset = int(utc_val.astimezone(tz).utcoffset().total_seconds() // 60)
        found.append(Occurrence(
            nominal_utc=utc_val,
            local_time=wall.strftime("%Y-%m-%d %H:%M"),
            utc_offset_minutes=offset,
            dst_ambiguous=ambiguous,
            dst_gap=gap,
        ))
    return found


def next_occurrence(schedule, *, now: dt.datetime) -> Occurrence | None:
    """The first occurrence strictly after now within the next 366 days."""
    return (occurrences_between(schedule, from_utc=now + dt.timedelta(microseconds=1),
                                to_utc=now + dt.timedelta(days=366), limit=1) or [None])[0]


def window_opens_at(schedule, *, after: dt.datetime) -> dt.datetime | None:
    """Next instant at/after `after` inside the schedule's local execution
    window — a nominal time outside the window shifts dispatch to the next
    window opening (recorded as scheduled_dispatch_at, never changing the
    occurrence identity)."""
    tz = validate_timezone(schedule.timezone)
    ws, we = int(schedule.window_start_min), int(schedule.window_end_min)
    if we <= ws:
        return after  # degenerate window → no restriction
    local = after.astimezone(tz)
    minutes = local.hour * 60 + local.minute
    day0 = local.replace(hour=0, minute=0, second=0, microsecond=0)
    if minutes < ws:
        return (day0 + dt.timedelta(minutes=ws)).astimezone(dt.timezone.utc)
    if minutes >= we:
        return (day0 + dt.timedelta(minutes=ws + 1440)).astimezone(dt.timezone.utc)
    return after


def as_utc(value: dt.datetime) -> dt.datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=dt.timezone.utc)
    return value.astimezone(dt.timezone.utc)


def _as_local_wall(value: dt.datetime | None, tz: ZoneInfo) -> dt.datetime:
    """dtstart as a naive LOCAL wall datetime (the schedule author's intent)."""
    if value is None:
        raise RuleError("schedule dtstart is required")
    aware = as_utc(value)
    return aware.astimezone(tz).replace(tzinfo=None)
