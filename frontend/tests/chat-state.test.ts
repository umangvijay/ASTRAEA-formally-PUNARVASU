import test from "node:test";
import assert from "node:assert/strict";
import { finishChatTurn, mergeChatMessages } from "../lib/chat-state.ts";

type Message = { role: string; content: string; id?: string; submissionId?: string; status?: string };
const user: Message = { role: "user", content: "Book an appointment", submissionId: "request-1", status: "sending" };

test("completed and partially failed replies keep exactly one user submission", () => {
  for (const status of ["delivered", "failed"]) {
    const done = finishChatTurn([user], { ...user, status: "delivered" },
      { role: "assistant", content: "Reply", id: "reply-1", status });
    assert.equal(done.length, 2);
    assert.equal(done.filter(m => m.role === "user").length, 1);
    assert.equal(done[0].status, "delivered");
  }
});

test("server reconciliation replaces the optimistic user and repeated pages stay unique", () => {
  const incoming: Message[] = [
    { ...user, id: "user-1", status: "delivered" },
    { role: "assistant", id: "reply-1", content: "Reply" },
  ];
  const once = mergeChatMessages([user], incoming);
  assert.deepEqual(mergeChatMessages(once, incoming), once);
  assert.equal(once.length, 2);
  assert.equal(once[0].id, "user-1");
});

test("identical text in separate submissions remains separate history", () => {
  const merged = mergeChatMessages([user], [{ ...user, submissionId: "request-2" }]);
  assert.equal(merged.length, 2);
});

test("reconciliation preserves local attribution and updates delivery status", () => {
  const local = [{ role: "assistant", id: "reply-1", content: "Reply", attribution: "model", status: "streaming" }];
  const merged = mergeChatMessages<Message>(local,
    [{ role: "assistant", id: "reply-1", content: "Reply", status: "delivered" }]);
  assert.equal(merged[0].status, "delivered");
  assert.equal((merged[0] as typeof local[0]).attribution, "model");
});

test("replayed completions merge by id without replacing unrelated legacy turns", () => {
  const legacy: Message = { role: "user", content: "Earlier" };
  const submitted: Message = { role: "user", id: "u2", content: "Later" };
  const answer: Message = { role: "assistant", id: "a2", content: "Reply" };
  const first = finishChatTurn([legacy], submitted, answer);
  assert.deepEqual(first, [legacy, submitted, answer]);
  assert.deepEqual(finishChatTurn(first, submitted, answer), first);
});
