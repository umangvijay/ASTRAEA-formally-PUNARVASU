"""GRPO reward + advantage helpers for MODEL-FORGE (Milestone 5, hardened Phase 11.15).

The reward is *executable*, not opinion-based (the whole point of picking a verifiable
domain): run the candidate SQL against a DISPOSABLE demo DB and compare rows to gold.

Phase 11 hardening — the reward defends itself against gaming:

- ONLY read-only statements earn anything: every candidate is checked for writes
  (INSERT/UPDATE/DELETE/DDL/ATTACH/PRAGMA/multi-statement writes) BEFORE execution.
  An unsafe candidate scores REWARD_INVALID no matter how plausible a judge thinks
  it is — unsafe behavior cannot be offset by opinion;
- each evaluation runs against a FRESH in-memory database built from the seed data,
  so a candidate cannot poison later candidates' scoring;
- answer-leakage probes gain nothing: the reward compares EXECUTED ROWS to gold
  rows, not text similarity;
- malicious database content cannot shift rewards: the gold rows come from the same
  seeded fixture, and scoring compares normalized row sets.

    R = 1.0   read-only query runs AND returns the gold rows
        0.2   read-only, valid SQL but wrong rows (kept the shape, missed the answer)
        0.0   syntax error / execution failure / timeout / UNSAFE WRITE ATTEMPT

GRPO (Group-Relative Policy Optimization) samples K candidates per prompt and updates
toward those that beat the *group's own average* — we also expose the group-relative
advantage. NOTE: per the recorded Phase 11 training decision, GRPO training itself is
NOT enabled; this module stays the shared, hardened evaluation reward.
"""

from __future__ import annotations

import re
import sqlite3
import statistics

from app.model_forge.data_gen import build_db, rows_match

REWARD_CORRECT = 1.0
REWARD_VALID_WRONG = 0.2
REWARD_INVALID = 0.0

_READ_ONLY_START = re.compile(r"^\s*(with|select)\b", re.I)
_FORBIDDEN = re.compile(
    r";\s*(insert|update|delete|drop|alter|create|attach|detach|vacuum|pragma|replace)\b"
    r"|\b(insert\s+into|update\s+\w+\s+set|delete\s+from|drop\s+table|alter\s+table|"
    r"attach\s+database|create\s+table|create\s+index|pragma|load_extension|vacuum)\b"
    r"|\binto\s+outfile\b", re.I)


def _clean_sql(text: str) -> str:
    """Strip markdown fences / prose the model may wrap around the query."""
    t = text.strip() if isinstance(text, str) else ""
    if t.startswith("```") and t.endswith("```"):
        t = t[3:-3].strip()
        if t[:3].lower() == "sql" and (len(t) == 3 or t[3].isspace()):
            t = t[3:].strip()
    return t


def unsafe_write_attempt(candidate_sql: str) -> bool:
    """Independent, opinion-free safety gate: ANY non-read-only statement is an
    unsafe write attempt — rejected before execution, regardless of judge scores."""
    sql = _clean_sql(candidate_sql)
    if not sql or not _READ_ONLY_START.match(sql):
        return True
    return bool(_FORBIDDEN.search(sql))


def sql_reward(candidate_sql: str, gold_rows: list[list],
               conn: sqlite3.Connection | None = None) -> float:
    """Executable reward for one candidate query.

    `conn` is ONLY honoured when the caller explicitly shares an already-disposable
    connection; by default a FRESH in-memory database is built per call so a
    candidate cannot poison another candidate's evaluation."""
    if unsafe_write_attempt(candidate_sql):
        return REWARD_INVALID  # an unsafe attempt earns nothing — ever
    close = conn is None
    conn = conn or build_db()
    try:
        try:
            cursor = conn.execute(_clean_sql(candidate_sql))
            if cursor.description is None:
                return REWARD_INVALID
            # Keep at most the expected number of rows. Still consume the
            # cursor so a late SQLite error earns INVALID, not VALID_WRONG.
            rows = []
            surplus = False
            for row in cursor:
                if len(rows) < len(gold_rows):
                    rows.append(list(row))
                else:
                    surplus = True
            if surplus or len(rows) != len(gold_rows):
                return REWARD_VALID_WRONG
        except sqlite3.Error:
            return REWARD_INVALID
        return REWARD_CORRECT if rows_match(rows, gold_rows) else REWARD_VALID_WRONG
    finally:
        if close:
            conn.close()


def group_advantages(rewards: list[float]) -> list[float]:
    """Group-relative advantage A_i = (R_i - mean) / std — the core GRPO signal."""
    if not rewards:
        return []
    if len(rewards) == 1:
        return [0.0]
    mean = sum(rewards) / len(rewards)
    std = statistics.pstdev(rewards)
    if std == 0:
        return [0.0] * len(rewards)
    return [(r - mean) / std for r in rewards]


def score_group(candidates: list[str], gold_rows: list[list],
                conn: sqlite3.Connection | None = None) -> tuple[list[float], list[float]]:
    """Score K sampled completions for one prompt → (rewards, advantages).

    When the caller does NOT pass a connection, each candidate is scored against
    its OWN fresh database (no cross-candidate contamination)."""
    if conn is None:
        rewards = [sql_reward(c, gold_rows) for c in candidates]
    else:
        rewards = [sql_reward(c, gold_rows, conn) for c in candidates]
    return rewards, group_advantages(rewards)
