// Phase 04 (4.9) — pure run-state reconciliation.
//
// Framework-free and deterministic so the reconnect/dedupe/version-ordering
// rules can be tested without React or a network. The server contract this
// integrates is Phase 03's: `GET /api/runs/{id}?since=` returns a versioned
// snapshot + one page of events with `next_cursor`/`caught_up` truth, and
// `GET /api/runs/{id}/stream?since=` replays to a subscribe-time high-water
// mark, then tails the bus. Every event carries a durable monotonically
// increasing `id`; snapshots carry `state.version` (bumped by every server
// transition).
//
// Rules encoded here:
//  - Events deduplicate by durable id and are always ordered by id.
//  - A snapshot with a LOWER `state.version` than the one already applied is
//    stale (a racing older response) — its run fields are rejected, its events
//    still merge (ids are the replay truth).
//  - Live events carry `run_status` (the server status at emit time). A live
//    status hint is applied only when the event is newer than the versioned
//    snapshot's boundary — a versioned snapshot always beats unversioned hints.
//  - Client caches are disposable views: nothing here persists to storage.

export const REPLAY_PAGE_LIMIT = 500;

export type RunEvent = {
  id: number;
  type: string;
  node: string | null;
  payload: Record<string, unknown> | null;
  tokens_in?: number;
  tokens_out?: number;
  at: string;
  run_status?: string;
};

export type RunStateBlock = {
  reason: string | null;
  wait_reason: string | null;
  version: number;
  changed_at: string | null;
  settled: boolean;
  cancel_requested: boolean;
  next_action: string | null;
};

export type RunSnapshot = {
  id: string;
  goal: string;
  origin_module: string;
  status: string;
  workflow: unknown;
  result: Record<string, unknown> | null;
  error: string | null;
  created_at: string;
  updated_at: string;
  state?: RunStateBlock;
  attempt?: Record<string, unknown> | null;
  contract?: { version: number; criteria: unknown[]; scope: Record<string, unknown> } | null;
  bounds?: Record<string, unknown> | null;
};

export type RunEffect = {
  id: string;
  operation: string;
  connector?: string | null;
  effect_key: string;
  state: string;
  provider?: string | null;
  receipt?: string | null;
  dispatch_count?: number;
  attempts?: unknown[];
  uncertainty?: string | null;
  idempotency_key?: string | null;
};

export type RunVerification = {
  id: string;
  criterion_id: string;
  kind: string;
  verifier: string;
  verifier_version?: number;
  outcome: string;
  detail?: string | null;
  evidence?: unknown;
  at: string;
};

export type SnapshotPage = {
  run: RunSnapshot;
  events: RunEvent[];
  next_cursor: number;
  caught_up: boolean;
  total_events?: number;
  effects?: RunEffect[];
  verifications?: RunVerification[];
};

export type RunRecord = {
  snapshot: RunSnapshot | null;
  /** durable events, deduped, ascending by id */
  events: RunEvent[];
  effects: RunEffect[];
  verifications: RunVerification[];
  lastEventId: number;
  /** true once a server response confirmed the replay reached the tail */
  caughtUp: boolean;
  /** the state.version of the snapshot that supplied the current run fields */
  statusVersion: number;
  /** highest event id whose run_status hint has been applied over the snapshot */
  statusEventBoundary: number;
  /** snapshot revision this record was built from (monotonic counter) */
  revision: number;
};

export function emptyRunRecord(): RunRecord {
  return {
    snapshot: null,
    events: [],
    effects: [],
    verifications: [],
    lastEventId: 0,
    caughtUp: false,
    statusVersion: -1,
    statusEventBoundary: 0,
    revision: 0,
  };
}

function mergeEvents(existing: RunEvent[], incoming: RunEvent[]): { events: RunEvent[]; lastId: number } {
  if (incoming.length === 0) return { events: existing, lastId: existing.length ? existing[existing.length - 1].id : 0 };
  const seen = new Map<number, RunEvent>();
  for (const e of existing) seen.set(e.id, e);
  for (const e of incoming) {
    if (e && typeof e.id === "number") seen.set(e.id, e); // durable id: last writer is the same server row
  }
  const events = [...seen.values()].sort((a, b) => a.id - b.id);
  return { events, lastId: events.length ? events[events.length - 1].id : 0 };
}

/**
 * Merge one snapshot page (REST replay page or a fresh reload) into the record.
 * Older-version snapshots lose their run fields to a newer one but never poison
 * the event log. Returns a new record; inputs are never mutated.
 */
export function applySnapshotPage(rec: RunRecord, page: SnapshotPage): RunRecord {
  if (!page || !page.run || page.run.id == null) return rec;
  const next: RunRecord = { ...rec, revision: rec.revision + 1 };
  const merged = mergeEvents(rec.events, Array.isArray(page.events) ? page.events : []);
  next.events = merged.events;
  next.lastEventId = Math.max(rec.lastEventId, merged.lastId);
  if (page.caught_up) next.caughtUp = true;

  const pageVersion = typeof page.run.state?.version === "number" ? page.run.state.version : null;
  const stale = pageVersion !== null && rec.statusVersion > pageVersion;
  if (!stale) {
    next.snapshot = page.run;
    if (pageVersion !== null) {
      next.statusVersion = pageVersion;
      // events up to this snapshot's replay boundary are reflected in its
      // status; only events BEYOND may legitimately override run_status
      next.statusEventBoundary = Math.max(next.statusEventBoundary, page.next_cursor ?? next.lastEventId);
    }
    if (Array.isArray(page.effects)) next.effects = page.effects;
    if (Array.isArray(page.verifications)) next.verifications = page.verifications;
  }
  return next;
}

/**
 * Apply live-tail events (SSE). New events may carry `run_status` — applied
 * only when the event sits beyond the versioned snapshot's boundary, so a
 * racing snapshot can never be overwritten by an older emit.
 */
export function applyLiveEvents(rec: RunRecord, events: RunEvent[]): RunRecord {
  if (!events || events.length === 0) return rec;
  const fresh = events.filter((e) => e && typeof e.id === "number" && e.id > rec.lastEventId);
  const merged = mergeEvents(rec.events, events);
  const next: RunRecord = { ...rec, events: merged.events, lastEventId: Math.max(rec.lastEventId, merged.lastId) };
  const newest = fresh.length ? fresh[fresh.length - 1] : null;
  if (newest && typeof newest.run_status === "string" && newest.id > rec.statusEventBoundary && next.snapshot) {
    const prev = next.snapshot.status;
    next.snapshot = { ...next.snapshot, status: newest.run_status };
    next.statusEventBoundary = newest.id;
    // reason/wait_reason describe the state they were issued FOR; once the
    // status moves they are stale until the next versioned snapshot refreshes
    // them — carrying them forward would show "waiting: approval" on a
    // completed run (observed in the live journey; fixed here).
    if (newest.run_status !== prev && next.snapshot.state) {
      next.snapshot = {
        ...next.snapshot,
        state: { ...next.snapshot.state, reason: null, wait_reason: null },
      };
    }
  }
  return next;
}

/** Drop cached server truth (revocation, tenant switch, session change). */
export function resetRunRecord(): RunRecord {
  return emptyRunRecord();
}

// ── status semantics (mirrors backend/app/core/states.py, display-side only) ──

export const EXECUTION_STATUSES = {
  queued: "queued",
  running: "running",
  waiting_input: "waiting for your input",
  awaiting_approval: "awaiting approval",
  waiting_backoff: "waiting — automatic retry scheduled",
  verifying: "verifying outcome",
  cancelled: "cancelling/cancelled",
} as const;

export const OUTCOME_STATUSES = {
  completed: "verified — all required criteria held",
  partial: "partial — some steps completed",
  failed: "failed",
  uncertain: "uncertain — an external effect needs reconciliation",
} as const;

export const RESUMABLE_STATUSES = new Set([
  "queued", "interrupted", "partial", "failed", "uncertain",
  "waiting_input", "awaiting_approval", "waiting_backoff",
]);

/** Execution axis: is a worker actively owning this run? */
export function isExecuting(status: string): boolean {
  return status === "running" || status === "verifying";
}

/** Terminal + settled: no further transition is owed to this run. */
export function isSettled(status: string, settled?: boolean): boolean {
  if (status === "completed" || status === "failed" || status === "cancelled") return true;
  return status === "partial" && settled === true;
}

export function isResumable(status: string): boolean {
  return RESUMABLE_STATUSES.has(status);
}

export function connectionLabel(c: "connecting" | "replaying" | "live" | "reconnecting" | "offline"): string {
  switch (c) {
    case "connecting": return "connecting";
    case "replaying": return "replaying history";
    case "live": return "live";
    case "reconnecting": return "reconnecting — resuming from last event";
    case "offline": return "offline — updates paused";
  }
}

/** Derived task/step progress from authoritative events — never incremented
 * per completion event; recomputed from the deduplicated event set. */
export function deriveProgress(rec: RunRecord): { completedSteps: number; totalSteps: number; failedSteps: number } {
  const wf = rec.snapshot?.workflow;
  const steps = Array.isArray(wf) ? (wf as { name?: string }[]) : [];
  const names = new Set(steps.map((s) => (s && typeof s.name === "string" ? s.name : "")).filter(Boolean));
  let completedSteps = 0;
  let failedSteps = 0;
  const done = new Set<string>();
  const failed = new Set<string>();
  for (const e of rec.events) {
    if (e.type === "step_completed" && e.node) done.add(e.node);
    if (e.type === "step_failed" && e.node) failed.add(e.node);
  }
  for (const n of names) {
    if (done.has(n)) completedSteps += 1;
    else if (failed.has(n)) failedSteps += 1;
  }
  return { completedSteps, totalSteps: names.size, failedSteps };
}
