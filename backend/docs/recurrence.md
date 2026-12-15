# Preview a recurring run

The clock computes candidate times locally. It does not connect to a queue, write a schedule, send notifications or execute an agent. Use Python 3.11+ with a system IANA time zone database. From the repository root run

```sh
PYTHONPATH=backend python - <<'PY'
from datetime import datetime, timezone
from types import SimpleNamespace
from app.automation.clock import occurrences_between

def utc(month, day):
    return datetime(2026, month, day, 4, 0, tzinfo=timezone.utc)

schedule = SimpleNamespace(
    timezone="Asia/Kolkata", dtstart=utc(1, 31), rrule="FREQ=MONTHLY", exdates=[]
)
for row in occurrences_between(schedule, from_utc=utc(2, 1), to_utc=utc(4, 1)):
    print(row.local_time, row.nominal_utc.isoformat())
PY
```

February clamps to the 28th at 09:30 in Kolkata. March returns to the 31st at 09:30. The clock keeps January’s original day even when the query starts in February.

## Contract

- Use aware datetimes for query boundaries. The lower bound is inclusive and the upper bound is exclusive. `next_occurrence` searches strictly after the supplied time for up to 366 days.
- The supported recurrence subset includes minutely, hourly, daily, weekly and monthly schedules. A weekly rule can set `BYDAY=MO,FR`. Monthly rules allow days 1 through 31 or -1 for month end. `COUNT` and UTC `UNTIL` are mutually exclusive.
- Exclusions are local ISO dates. A repeated wall time uses the earlier instant. Nonexistent times move forward by the gap. Each row carries flags for these cases.
- The default result limit is 50 and a query examines up to 5,000 candidates. Use narrower windows for dense schedules. This is a preview module, not a durable scheduler.

## Verification

Run `PYTHONPATH=backend python -m unittest discover -s backend/tests -p test_calendar_anchor.py`. With pytest installed, also run `PYTHONPATH=backend python -m pytest --noconftest backend/tests/test_phase10_clock.py`. Please include the timezone, start, query window and expected UTC instants with any regression.
