import test from "node:test";
import assert from "node:assert/strict";
import { createDemoStore } from "../src/demo/store.js";
import { STEPS, stepMatches } from "../src/demo/steps.js";

const memory = () => { const data = new Map(); return { getItem: key => data.get(key), setItem: (key, value) => data.set(key, value) }; };
const post = data => ({ method: "POST", body: JSON.stringify(data) });
const patch = data => ({ method: "PATCH", body: JSON.stringify(data) });

test("unknown operations fail closed and never use fetch", async () => {
  const original = globalThis.fetch;
  globalThis.fetch = () => { throw new Error("network forbidden"); };
  try {
    const store = createDemoStore(memory());
    await assert.rejects(store.request("/real-admin", post({})), { status: 404 });
    await assert.rejects(store.request("/auth/login", post({})), { status: 403 });
    const user = await store.request("/auth/me");
    assert.equal(user.id, "demo-admin");
  } finally { globalThis.fetch = original; }
});

test("conversation, local retrieval, escalation and idempotent retry", async () => {
  const store = createDemoStore(memory());
  const conversation = await store.request("/conversations", post({}));
  const payload = { conversation_id: conversation.id, message: "Как заменить бумагу?", request_id: "one" };
  const answer = await store.request("/chat/messages", post(payload));
  assert.equal(answer.status, "answered");
  assert.equal(answer.sources[0].url, "/demo-guide.html");
  assert.deepEqual(await store.request("/chat/messages", post(payload)), answer);
  assert.equal((await store.request(`/conversations/${conversation.id}/messages`)).length, 2);
  assert.equal((await store.request("/chat/messages", post({ ...payload, message: "Нужен специалист", request_id: "two" }))).status, "escalated");
  assert.equal((await store.request("/admin/unanswered")).total, 2);
});

test("documents can be created, edited, archived, restored and queried", async () => {
  const store = createDemoStore(memory());
  const doc = await store.request("/admin/documents", post({ title: "Тест уникального термина", content: "Проверяем термин квазикасса" }));
  const conversation = await store.request("/conversations", post({}));
  const ask = () => store.request("/chat/messages", post({ conversation_id: conversation.id, message: "квазикасса", request_id: crypto.randomUUID() }));
  assert.equal((await ask()).status, "answered");
  await store.request(`/admin/documents/${doc.id}`, patch({ content: "квазикасса обновлена", is_active: false }));
  assert.equal((await ask()).answer.includes("обновлена"), true);
  await store.request(`/admin/documents/${doc.id}/archive`, post({}));
  assert.equal((await ask()).status, "escalated");
  assert.equal((await store.request("/admin/documents?archived=true")).total, 1);
  await store.request(`/admin/documents/${doc.id}/restore`, post({}));
  assert.equal((await ask()).status, "answered");
  await store.request(`/admin/documents/${doc.id}/reindex`, post({}));
  await store.request(`/admin/documents/${doc.id}/refresh`, post({}));
  const imported = await store.request("/admin/documents/import", post({ url: "https://private.invalid" }));
  assert.equal(imported.source_url, "/demo-guide.html");
});

test("diagnosis produces a ticket, supports updates and rejects stale versions", async () => {
  const store = createDemoStore(memory());
  const session = await store.request("/support/sessions", post({}));
  const send = data => store.request(`/support/sessions/${session.id}/messages`, post({ request_id: crypto.randomUUID(), ...data }));
  await send({ message: "АТОЛ" });
  await send({ message: "Касса не печатает чек" });
  assert.equal((await send({ message: "Нужен специалист" })).phase, "confirm");
  const request = { request_id: "ticket-once", message: "Отправить без дополнения", action: "send_without_details" };
  const reply = await send(request);
  assert.equal(reply.phase, "ticket_created");
  assert.deepEqual(await send(request), reply);
  assert.equal((await store.request("/support/tickets?queue=true")).length, 1);
  const ticket = await store.request(`/support/tickets/${reply.ticket_id}`);
  await assert.rejects(store.request(`/support/tickets/${ticket.id}`, patch({ version: 1, status: "resolved", resolution: "" })), { status: 422 });
  const updated = await store.request(`/support/tickets/${ticket.id}`, patch({ version: 1, status: "resolved", resolution: "Заменили бумагу", assign_to_me: true }));
  assert.equal(updated.version, 2); assert.equal(updated.events.length, 2);
  await assert.rejects(store.request(`/support/tickets/${ticket.id}`, patch({ version: 1 })), { status: 409 });
  assert.equal((await store.request("/support/tickets?status=open")).length, 0);
});

test("diagnosis has cancellation and successful completion alternatives", async () => {
  const store = createDemoStore(memory());
  for (const [message, phase] of [["отмена", "cancelled"], ["Проблема решена", "resolved"]]) {
    const session = await store.request("/support/sessions", post({}));
    const result = await store.request(`/support/sessions/${session.id}/messages`, post({ message, choice_id: phase === "resolved" ? "resolved" : null }));
    assert.equal(result.phase, phase);
  }
});

test("role changes and notification delivery affect synthetic records only", async () => {
  const store = createDemoStore(memory());
  assert.equal((await store.request("/admin/users/2", patch({ role: "it", is_active: false }))).is_active, false);
  await assert.rejects(store.request("/admin/users/demo-admin", patch({ role: "kassir" })), { status: 409 });
  const appeal = (await store.request("/admin/escalations")).items[0];
  await store.request(`/admin/escalations/${appeal.id}`, patch({ assigned_to: "demo-admin", work_status: "in_progress" }));
  assert.equal((await store.request(`/admin/escalations/${appeal.id}/retry-notification`, post({}))).status, "sent");
});

test("state persists per session, copies cannot mutate it and reset is isolated", async () => {
  const storage = memory(), otherStorage = memory();
  const first = createDemoStore(storage), other = createDemoStore(otherStorage);
  await first.request("/admin/documents", post({ title: "Новая статья", content: "текст" }));
  assert.equal((await createDemoStore(storage).request("/admin/documents")).total, 3);
  assert.equal((await other.request("/admin/documents")).total, 2);
  const page = await first.request("/admin/documents"); page.items[0].title = "mutated";
  assert.notEqual((await first.request("/admin/documents")).items[0].title, "mutated");
  first.reset(); assert.equal((await first.request("/admin/documents")).total, 2);
});

test("tour requires successful matching actions, has unique stable step ids", () => {
  assert.equal(new Set(STEPS.map(step => step.id)).size, STEPS.length);
  const question = STEPS.find(step => step.id === "question");
  assert.equal(stepMatches(question, { method: "GET", path: "/chat/messages", result: { status: "answered" } }), false);
  assert.equal(stepMatches(question, { method: "POST", path: "/chat/messages", result: { status: "escalated" } }), false);
  assert.equal(stepMatches(question, { method: "POST", path: "/chat/messages", result: { status: "answered" } }), true);
});

