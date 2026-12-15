"""Phase 10 (10.3) — clock semantics: deterministic recurrence fixtures.

Every expectation below is a recorded NOMINAL occurrence (wall time in the
schedule's timezone resolved to a UTC instant) — eligibility and actual
dispatch time are decided separately by the scheduler with its missed policies,
never here. The clock is injectable: every function takes `now`/`from_utc` —
no module-level time reads.

Regions: Asia/Kolkata (no DST), America/New_York + Europe/Berlin (DST gap and
fold), month-end clamping (Jan-31 monthly), leap-day clamping (Feb-29),
excluded local dates (an EXPLICIT chosen calendar — never a universal one),
and long-running schedules.
"""

from __future__ import annotations

import datetime as dt

import pytest

from app.automation import clock


class _Sched:
    """Minimal schedule shape for the pure clock functions."""

    def __init__(self, tz="Asia/Kolkata", rrule="FREQ=DAILY;BYHOUR=9;BYMINUTE=30",
                 dtstart=None, exdates=None, ws=0, we=1440):
        self.timezone = tz
        self.rrule = rrule
        self.dtstart = dtstart or dt.datetime(2026, 1, 1, 4, 30, tzinfo=dt.timezone.utc)
        self.exdates = exdates or []
        self.window_start_min = ws
        self.window_end_min = we


def _utc(y, m, d, hh, mm):
    return dt.datetime(y, m, d, hh, mm, tzinfo=dt.timezone.utc)


# ── validation ──────────────────────────────────────────────────────────────

def test_valid_rules_parse():
    rule = clock.parse_rule("FREQ=DAILY;BYHOUR=9;BYMINUTE=30")
    assert rule["freq"] == "DAILY" and rule["hour"] == 9 and rule["minute"] == 30


@pytest.mark.parametrize("bad", [
    "FREQ=YEARLY",                    # unsupported freq
    "FREQ=WEEKLY;BYDAY=XX",           # unsupported weekday token
    "FREQ=DAILY;BYDAY=MO",            # BYDAY outside WEEKLY
    "FREQ=MONTHLY;BYMONTHDAY=0",      # 0 is meaningless
    "FREQ=DAILY;COUNT=2;UNTIL=20260101T000000Z",  # COUNT+UNTIL ambiguous
    "FREQ=DAILY;UNTIL=not-a-time",    # malformed UNTIL
    "FREQ=MINUTELY;BYHOUR=3",         # BYHOUR unsupported on MINUTELY
    "", "FREQ",                       # empty / fragment without '='
])
def test_invalid_rules_rejected(bad):
    with pytest.raises(clock.RuleError):
        clock.parse_rule(bad)


@pytest.mark.parametrize("tz", ["Asia/Kolkata", "UTC", "America/New_York"])
def test_supported_timezones(tz):
    assert clock.validate_timezone(tz) is not None


@pytest.mark.parametrize("tz", ["Not/AZone", "Mars/Olympus", ""])
def test_unsupported_timezones_rejected(tz):
    with pytest.raises(clock.TimezoneError):
        clock.validate_timezone(tz)


# ── Asia/Kolkata: fixed offset, no DST ──────────────────────────────────────

def test_ist_daily_occurrence_is_deterministic():
    # IST = UTC+5:30 → 09:30 local = 04:00 UTC, every day
    s = _Sched(dtstart=_utc(2026, 11, 19, 4, 0))
    occ = clock.occurrences_between(s, from_utc=_utc(2026, 11, 20, 0, 0),
                                    to_utc=_utc(2026, 11, 22, 0, 0), limit=5)
    assert [o.local_time for o in occ] == ["2026-11-20 09:30", "2026-11-21 09:30"]
    assert all(o.nominal_utc.isoformat().endswith("+00:00") for o in occ)
    assert all(o.utc_offset_minutes == 330 and not o.dst_ambiguous and not o.dst_gap
               for o in occ)


# ── DST: spring-forward gap (America/New_York, 2026-03-08 02:30 local missing) ─

def test_dst_gap_resolves_to_post_gap_instant_with_annotation():
    s = _Sched(tz="America/New_York", rrule="FREQ=DAILY;BYHOUR=2;BYMINUTE=30",
               dtstart=_utc(2026, 3, 7, 7, 30))
    occ = clock.occurrences_between(s, from_utc=_utc(2026, 3, 7, 0, 0),
                                    to_utc=_utc(2026, 3, 10, 0, 0), limit=5)
    by_day = {o.local_time: o for o in occ}
    assert "2026-03-08 02:30" in by_day, "gap wall time still APPEARS (annotated, resolved)"
    gap = by_day["2026-03-08 02:30"]
    assert gap.dst_gap is True and gap.dst_ambiguous is False
    # the resolution must be a REAL instant in the gap's neighborhood: 02:30 EST
    # does not exist; the post-gap instant is 03:30 EDT (07:30 UTC)
    assert gap.nominal_utc == _utc(2026, 3, 8, 7, 30)
    normal = by_day["2026-03-09 02:30"]
    assert normal.dst_gap is False and normal.nominal_utc == _utc(2026, 3, 9, 6, 30)


# ── DST: fall-back fold (America/New_York, 2026-11-01 01:30 happens twice) ──

def test_dst_fold_picks_earlier_instant_with_annotation():
    s = _Sched(tz="America/New_York", rrule="FREQ=DAILY;BYHOUR=1;BYMINUTE=30",
               dtstart=_utc(2026, 10, 30, 5, 30))
    occ = clock.occurrences_between(s, from_utc=_utc(2026, 10, 31, 0, 0),
                                    to_utc=_utc(2026, 11, 3, 0, 0), limit=5)
    fold = [o for o in occ if o.local_time == "2026-11-01 01:30"]
    assert len(fold) == 1, "the fold yields ONE deterministic occurrence, not two"
    assert fold[0].dst_ambiguous is True and fold[0].dst_gap is False
    # earlier instant = EDT (UTC-4): 01:30 EDT = 05:30 UTC (the EST instant is 06:30)
    assert fold[0].nominal_utc == _utc(2026, 11, 1, 5, 30)
    assert fold[0].utc_offset_minutes == -240


# ── month-end + leap-day clamping ───────────────────────────────────────────

def test_monthly_jan31_clamps_into_short_months():
    s = _Sched(rrule="FREQ=MONTHLY;BYMONTHDAY=31;BYHOUR=9;BYMINUTE=0",
               dtstart=_utc(2026, 1, 31, 3, 30))  # 09:00 IST
    occ = clock.occurrences_between(s, from_utc=_utc(2026, 1, 31, 0, 0),
                                    to_utc=_utc(2026, 5, 1, 0, 0), limit=5)
    days = {o.local_time.split()[0] for o in occ}
    assert "2026-01-31" in days
    assert "2026-02-28" in days, "Feb (common year) clamps to the 28th — never skipped"
    assert "2026-03-31" in days
    assert "2026-04-30" in days, "April clamps to the 30th"


def test_monthly_by_monthday_minus1_is_last_day():
    s = _Sched(rrule="FREQ=MONTHLY;BYMONTHDAY=-1;BYHOUR=9;BYMINUTE=0",
               dtstart=_utc(2026, 1, 31, 3, 30))  # 09:00 IST
    occ = clock.occurrences_between(s, from_utc=_utc(2026, 2, 1, 0, 0),
                                    to_utc=_utc(2026, 5, 1, 0, 0), limit=5)
    days = [o.local_time.split()[0] for o in occ]
    assert days == ["2026-02-28", "2026-03-31", "2026-04-30"]


def test_feb29_schedule_clamps_in_common_years():
    s = _Sched(rrule="FREQ=MONTHLY;BYMONTHDAY=29;BYHOUR=9;BYMINUTE=0",
               dtstart=_utc(2026, 1, 29, 3, 30))  # 09:00 IST
    occ = clock.occurrences_between(s, from_utc=_utc(2026, 1, 29, 0, 0),
                                    to_utc=_utc(2026, 4, 1, 0, 0), limit=5)
    days = [o.local_time.split()[0] for o in occ]
    assert days == ["2026-01-29", "2026-02-28", "2026-03-29"]


# ── exdates: the operator's chosen holiday list (LOCAL dates) ────────────────

def test_exdates_exclude_local_calendar_dates():
    # Nov 20 2026 is a Friday in IST; exclude it
    s = _Sched(exdates=["2026-11-20"], dtstart=_utc(2026, 11, 19, 4, 0))
    occ = clock.occurrences_between(s, from_utc=_utc(2026, 11, 19, 0, 0),
                                    to_utc=_utc(2026, 11, 23, 0, 0), limit=5)
    locals_ = [o.local_time for o in occ]
    assert "2026-11-20 09:30" not in locals_
    assert "2026-11-21 09:30" in locals_ and "2026-11-22 09:30" in locals_


def test_exdates_are_validated_at_the_clock_boundary():
    with pytest.raises(clock.RuleError):
        clock.parse_rule("FREQ=DAILY;EXDATE=2026-11-20")  # not part of the subset


# ── weekly byday + count bounds ─────────────────────────────────────────────

def test_weekly_byday_is_ordered_and_count_bounded():
    s = _Sched(rrule="FREQ=WEEKLY;BYDAY=FR,MO;BYHOUR=10;BYMINUTE=0;COUNT=4",
               dtstart=_utc(2026, 11, 16, 4, 30))  # Monday 10:00 IST
    occ = clock.occurrences_between(s, from_utc=_utc(2026, 11, 16, 0, 0),
                                    to_utc=_utc(2026, 12, 31, 0, 0), limit=10)
    assert len(occ) == 4, "COUNT bounds the total expansion"
    days = [o.nominal_utc.strftime("%a") for o in occ]
    assert days == ["Mon", "Fri", "Mon", "Fri"]


def test_until_bounds_expansion():
    s = _Sched(rrule="FREQ=DAILY;BYHOUR=9;BYMINUTE=0;UNTIL=20261120T090000Z",
               dtstart=_utc(2026, 11, 18, 3, 30))  # 09:00 IST
    occ = clock.occurrences_between(s, from_utc=_utc(2026, 11, 18, 0, 0),
                                    to_utc=_utc(2026, 11, 30, 0, 0), limit=10)
    assert [o.nominal_utc for o in occ] == [_utc(2026, 11, 18, 3, 30),
                                            _utc(2026, 11, 19, 3, 30),
                                            _utc(2026, 11, 20, 3, 30)]


# ── execution window shifts dispatch, never identity ────────────────────────

def test_window_shifts_dispatch_outside_allowed_minutes():
    s = _Sched(ws=540, we=1020, dtstart=_utc(2026, 11, 19, 4, 0))  # 09:00–17:00 local
    from_utc = _utc(2026, 11, 20, 0, 0)
    occ = clock.occurrences_between(s, from_utc=from_utc,
                                    to_utc=from_utc + dt.timedelta(days=2), limit=3)
    # 09:30 IST is INSIDE the window → no shift
    assert occ and clock.window_opens_at(s, after=occ[0].nominal_utc) == occ[0].nominal_utc
    # a 07:00 local (01:30 UTC) nominal shifts to the 09:00 window opening
    shifted = clock.window_opens_at(s, after=_utc(2026, 11, 20, 1, 30))
    assert shifted == _utc(2026, 11, 20, 3, 30)  # 09:00 IST


def test_long_lived_schedule_far_past_dtstart_still_expands():
    s = _Sched(rrule="FREQ=MINUTELY;INTERVAL=1", dtstart=_utc(2026, 1, 1, 0, 0))
    # 322 days later: > 5000 periods past dtstart — the fast-forward keeps phase
    occ = clock.occurrences_between(s, from_utc=_utc(2026, 11, 19, 0, 0),
                                    to_utc=_utc(2026, 11, 19, 0, 10), limit=20)
    assert len(occ) == 10, "a minutely schedule queried ~10 months later still fires"
    assert occ[0].nominal_utc == _utc(2026, 11, 19, 0, 0)
    # phase preserved: candidates are dtstart + k minutes
    assert occ[-1].nominal_utc == _utc(2026, 11, 19, 0, 9)


def test_injectable_clock_no_module_time_reads():
    """The same query with the same `now` returns the same list — the clock is
    a pure function of its inputs."""
    s = _Sched(dtstart=_utc(2026, 11, 19, 4, 0))
    a = clock.occurrences_between(s, from_utc=_utc(2026, 11, 25, 0, 0),
                                  to_utc=_utc(2026, 11, 27, 0, 0), limit=5)
    b = clock.occurrences_between(s, from_utc=_utc(2026, 11, 25, 0, 0),
                                  to_utc=_utc(2026, 11, 27, 0, 0), limit=5)
    assert a == b
