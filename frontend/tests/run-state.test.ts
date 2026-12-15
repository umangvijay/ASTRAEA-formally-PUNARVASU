// Phase 04 (4.9) — deterministic reconciliation tests (node:test, no deps).
// Run: node --test tests/run-state.test.ts   (Node ≥22 type stripping)

import test from "node:test";
import assert from "node:assert/strict";

import {
  applyLiveEvents,
  applySnapshotPage,
  deriveProgress,
  emptyRunRecord,
  isSettled,
  resetRunRecord,
  type RunEvent,
  type SnapshotPage,
} from "../lib/run-state.ts";

let seq = 0;
function ev(partial: Partial<RunEvent> & { id?: number }): RunEvent {
  seq += 1;
  return {
    id: partial.id ?? seq,
    type: partial.type ?? "step_started",
    node: partial.node ?? null,
    payload: partial.payload ?? null,
    at: partial.at ?? "2026-11-17T00:00:00Z",
    run_status: partial.run_status,
  };
}

function page(partial: {
  run?: Partial<SnapshotPage["run"]> & { id?: string };
  events?: RunEvent[];
  caught_up?: boolean;
  next_cursor?: number;
  total_events?: number;
  effects?: SnapshotPage["effects"];
  verifications?: SnapshotPage["verifications"];
}): SnapshotPage {
  return {
    run: {
      id: partial.run?.id ?? "run-1",
      goal: partial.run?.goal ?? "demo goal",
      origin_module: partial.run?.origin_module ?? "console",
      status: partial.run?.status ?? "running",
      workflow: partial.run?.workflow ?? [],
      result: partial.run?.result ?? null,
      error: partial.run?.error ?? null,
      created_at: "2026-11-17T00:00:00Z",
      updated_at: "2026-11-17T00:00:00Z",
      state: partial.run?.state ?? { reason: null, wait_reason: null, version: 1, changed_at: null, settled: false, cancel_requested: false, next_action: null },
      contract: partial.run?.contract ?? null,
    },
    events: partial.events ?? [],
    next_cursor: partial.next_cursor ?? (partial.events ?? []).length
      ? (partial.next_cursor ?? (partial.events ?? []).slice(-1)[0]?.id ?? 0)
      : 0,
    caught_up: partial.caught_up ?? true,
    total_events: partial.total_events,
    effects: partial.effects,
    verifications: partial.verifications,
  };
}

test("duplicate events are deduplicated by durable id", () => {
  let rec = emptyRunRecord();
  rec = applySnapshotPage(rec, page({ events: [ev({ id: 1 }), ev({ id: 2 })] }));
  rec = applyLiveEvents(rec, [ev({ id: 2 }), ev({ id: 3 })]);
  rec = applyLiveEvents(rec, [ev({ id: 3 })]);
  assert.deepEqual(rec.events.map((e) => e.id), [1, 2, 3]);
  assert.equal(rec.lastEventId, 3);
});

test("out-of-order events are ordered ascending by id", () => {
  let rec = emptyRunRecord();
  rec = applyLiveEvents(rec, [ev({ id: 7 }), ev({ id: 4 })]);
  rec = applySnapshotPage(rec, page({ events: [ev({ id: 5 }), ev({ id: 4, payload: { authoritative: true } })] }));
  assert.deepEqual(rec.events.map((e) => e.id), [4, 5, 7]);
  // the durable row (first writer into the dedupe map for id 4 was the live
  // copy; the snapshot page's copy replaces it — same server row, either way
  // ordering holds and there is exactly one)
  assert.equal(rec.events.filter((e) => e.id === 4).length, 1);
});

test("an older snapshot (lower state.version) cannot overwrite newer run fields", () => {
  let rec = emptyRunRecord();
  rec = applySnapshotPage(rec, page({ run: { status: "completed", state: { reason: null, wait_reason: null, version: 9, changed_at: null, settled: true, cancel_requested: false, next_action: null } as never } }));
  const older = applySnapshotPage(rec, page({ run: { status: "running", state: { reason: null, wait_reason: null, version: 3, changed_at: null, settled: false, cancel_requested: false, next_action: null } as never }, events: [ev({ id: 50 })] }));
  assert.equal(older.snapshot?.status, "completed");
  assert.equal(older.statusVersion, 9);
  // but the older response's events still merge (ids are replay truth)
  assert.ok(older.events.some((e) => e.id === 50));
});

test("a racing newer snapshot beats an older one regardless of arrival order", () => {
  let rec = emptyRunRecord();
  rec = applySnapshotPage(rec, page({ run: { status: "queued", state: { reason: null, wait_reason: null, version: 4, changed_at: null, settled: false, cancel_requested: false, next_action: null } as never } }));
  rec = applySnapshotPage(rec, page({ run: { status: "running", state: { reason: null, wait_reason: null, version: 6, changed_at: null, settled: false, cancel_requested: false, next_action: null } as never } }));
  assert.equal(rec.snapshot?.status, "running");
  assert.equal(rec.statusVersion, 6);
});

test("live run_status applies only for events beyond the snapshot boundary", () => {
  let rec = emptyRunRecord();
  // snapshot taken at boundary 10, status running (version 2)
  rec = applySnapshotPage(rec, page({
    run: { status: "running", state: { reason: null, wait_reason: null, version: 2, changed_at: null, settled: false, cancel_requested: false, next_action: null } as never },
    events: [ev({ id: 10, run_status: "running" })],
    next_cursor: 10,
  }));
  // a LATE DUPLICATE of an older event must not touch status
  rec = applyLiveEvents(rec, [ev({ id: 5, run_status: "failed" })]);
  assert.equal(rec.snapshot?.status, "running");
  // a genuinely new event may advance the status hint
  rec = applyLiveEvents(rec, [ev({ id: 11, run_status: "awaiting_approval" })]);
  assert.equal(rec.snapshot?.status, "awaiting_approval");
  // then a NEWER VERSIONED snapshot wins over any unversioned hint
  rec = applySnapshotPage(rec, page({
    run: { status: "running", state: { reason: null, wait_reason: null, version: 3, changed_at: null, settled: false, cancel_requested: false, next_action: null } as never },
    events: [ev({ id: 12 })],
    next_cursor: 12,
  }));
  assert.equal(rec.snapshot?.status, "running");
});

test("caught_up is sticky once the server confirmed the tail", () => {
  let rec = emptyRunRecord();
  rec = applySnapshotPage(rec, page({ caught_up: true, total_events: 3 }));
  rec = applySnapshotPage(rec, page({ caught_up: false, events: [ev({ id: 99 })] }));
  assert.equal(rec.caughtUp, true);
});

test("replay pages beyond the old 500-event cap accumulate across pages", () => {
  let rec = emptyRunRecord();
  const ids = (from: number, to: number) => Array.from({ length: to - from + 1 }, (_, i) => ev({ id: from + i }));
  rec = applySnapshotPage(rec, page({ events: ids(1, 500), caught_up: false, next_cursor: 500, total_events: 1200 }));
  rec = applySnapshotPage(rec, page({ events: ids(501, 1000), caught_up: false, next_cursor: 1000, total_events: 1200 }));
  rec = applySnapshotPage(rec, page({ events: ids(1001, 1200), caught_up: true, next_cursor: 1200, total_events: 1200 }));
  assert.equal(rec.events.length, 1200);
  assert.equal(rec.lastEventId, 1200);
  assert.equal(rec.caughtUp, true);
});

test("progress derives from the step set, not from counting completion events", () => {
  let rec = emptyRunRecord();
  const wf = [{ name: "plan" }, { name: "act" }, { name: "verify" }];
  rec = applySnapshotPage(rec, page({
    run: { workflow: wf },
    events: [
      ev({ id: 1, type: "step_completed", node: "plan" }),
      ev({ id: 2, type: "step_completed", node: "act" }),
      ev({ id: 3, type: "step_failed", node: "verify" }),
      // a duplicate completion of the same step must NOT inflate progress
      ev({ id: 4, type: "step_completed", node: "act" }),
    ],
  }));
  const p = deriveProgress(rec);
  assert.equal(p.totalSteps, 3);
  assert.equal(p.completedSteps, 2);
  assert.equal(p.failedSteps, 1); // "verify" is failed-not-completed; duplicates never inflate
});


test("live status change invalidates stale reason/wait_reason until the next snapshot", () => {
  let rec = emptyRunRecord();
  rec = applySnapshotPage(rec, page({
    run: {
      status: "awaiting_approval",
      state: { reason: "approval_required", wait_reason: "approval", version: 2, changed_at: null, settled: false, cancel_requested: false, next_action: null } as never,
    },
    events: [ev({ id: 21 })],
    next_cursor: 21,
  }));
  rec = applyLiveEvents(rec, [ev({ id: 22, type: "run_completed", run_status: "completed" })]);
  assert.equal(rec.snapshot?.status, "completed");
  assert.equal(rec.snapshot?.state?.wait_reason, null);
  assert.equal(rec.snapshot?.state?.reason, null);
  // the next versioned snapshot restores authoritative reason values
  rec = applySnapshotPage(rec, page({
    run: {
      status: "completed",
      state: { reason: null, wait_reason: null, version: 3, changed_at: null, settled: true, cancel_requested: false, next_action: null } as never,
    },
    events: [ev({ id: 23 })],
    next_cursor: 23,
  }));
  assert.equal(rec.snapshot?.status, "completed");
});

test("reset clears all cached server truth", () => {
  let rec = emptyRunRecord();
  rec = applySnapshotPage(rec, page({
    run: { status: "completed" },
    effects: [{ id: "fx1", operation: "book", effect_key: "k", state: "confirmed_applied" }],
    verifications: [{ id: "v1", criterion_id: "c", kind: "steps_all_completed", verifier: "v", outcome: "pass", at: "2026-11-17" }],
  }));
  assert.ok(rec.snapshot && rec.effects.length === 1);
  rec = resetRunRecord();
  assert.equal(rec.snapshot, null);
  assert.equal(rec.events.length, 0);
  assert.equal(rec.effects.length, 0);
  assert.equal(rec.verifications.length, 0);
  assert.equal(rec.statusVersion, -1);
});

test("settled semantics match the server state machine", () => {
  assert.equal(isSettled("completed"), true);
  assert.equal(isSettled("failed"), true);
  assert.equal(isSettled("cancelled"), true);
  assert.equal(isSettled("partial", true), true);
  assert.equal(isSettled("partial", false), false);
  assert.equal(isSettled("uncertain"), false);
  assert.equal(isSettled("running"), false);
});
