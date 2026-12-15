"""Offline, no application startup or dispatch."""
import unittest
from datetime import datetime, timezone
from types import SimpleNamespace

from app.automation import clock


def at(month, day):
    return datetime(2026, month, day, 9, 17, tzinfo=timezone.utc)


def schedule(rule, start):
    return SimpleNamespace(timezone="UTC", dtstart=start, rrule=rule, exdates=[])


class AnchorTests(unittest.TestCase):
    def test_monthly_anchor_survives_february_and_new_year(self):
        s = schedule("FREQ=MONTHLY", at(10, 31).replace(year=2025))
        rows = clock.occurrences_between(s, from_utc=at(2, 1), to_utc=at(4, 1))
        self.assertEqual([x.nominal_utc for x in rows], [at(2, 28), at(3, 31)])

    def test_weekday_survives_fast_forward(self):
        s = schedule("FREQ=WEEKLY", at(1, 7))
        self.assertEqual(clock.next_occurrence(s, now=at(2, 3)).nominal_utc, at(2, 4))

    def test_exclusive_next_and_inclusive_range(self):
        s = schedule("FREQ=DAILY;BYHOUR=9;BYMINUTE=17", at(1, 2))
        self.assertEqual(clock.next_occurrence(s, now=at(1, 2)).nominal_utc, at(1, 3))
        self.assertEqual(clock.occurrences_between(s, from_utc=at(1, 2), to_utc=at(1, 3))[0].nominal_utc, at(1, 2))

    def test_sparse_monthly_rule_does_not_overflow(self):
        s = schedule("FREQ=MONTHLY;INTERVAL=36", at(8, 17))
        rows = clock.occurrences_between(s, from_utc=at(8, 1), to_utc=at(9, 1))
        self.assertEqual([x.nominal_utc for x in rows], [at(8, 17)])

    def test_reject_ambiguous_or_ignored_fields(self):
        for rule in ("FREQ=DAILY;FREQ=WEEKLY", "FREQ=MONTHLY;BYMONTHDAY=-2", "FREQ=HOURLY;BYHOUR=3"):
            with self.subTest(rule=rule), self.assertRaises(clock.RuleError):
                clock.parse_rule(rule)
