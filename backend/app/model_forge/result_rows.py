"""Compare SQL row multisets from a cursor without materializing the result."""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from typing import Iterable

__all__ = ["RowComparison", "compare_rows", "rows_match"]

Rows = Iterable[Iterable[object]]


@dataclass(frozen=True)
class RowComparison:
    """Duplicate-aware counts. No raw column values are retained in the report."""

    matched: int
    missing: int
    unexpected: int

    @property
    def equal(self) -> bool:
        return self.missing == self.unexpected == 0


def _key(row: Iterable[object]) -> tuple[str, ...]:
    if isinstance(row, (str, bytes, bytearray)):
        raise TypeError("each row must contain columns, not a single string or bytes")
    return tuple(str(value).strip().lower() for value in row)


def compare_rows(actual: Rows, expected: Rows) -> RowComparison:
    """Consume both inputs once, counting duplicates and ignoring row order.

    Column order matters. Cells use the original evaluator's string conversion,
    trimming and lowercase rules. Iteration errors propagate, including late
    failures after an earlier mismatch. Memory scales with distinct gold rows.
    """
    remaining = Counter(_key(row) for row in expected)
    matched = unexpected = 0
    for row in actual:
        key = _key(row)
        count = remaining.get(key, 0)
        if not count:
            unexpected += 1
        else:
            matched += 1
            if count == 1:
                del remaining[key]
            else:
                remaining[key] = count - 1
    return RowComparison(matched, sum(remaining.values()), unexpected)


def rows_match(a: Rows, b: Rows) -> bool:
    """Return True if actual rows a match expected rows b, including duplicates."""
    return compare_rows(a, b).equal
