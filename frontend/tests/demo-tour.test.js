import test from "node:test";
import assert from "node:assert/strict";
import { STEPS, stepMatches } from "../src/demo/steps.js";

const match = (id, method, path, result) => stepMatches(STEPS.find(step => step.id === id), { method, path, result });
test("search requires a sourced answer from the chat endpoint", () => {
  assert.ok(match("question", "POST", "/chat/messages", { status: "answered", sources: [{ url: "https://example.com" }] }));
  for (const status of ["not_found", "off_topic", "answered"]) {
    assert.equal(match("question", "POST", "/chat/messages", { status, sources: [] }), false);
  }
  assert.ok(match("escalate", "POST", "/chat/messages", { status: "not_found" }));
});
test("diagnosis uses the native reply and ticket contracts", () => {
  const path = "/support/sessions/123/messages";
  assert.ok(match("model", "POST", path, { answer: "Опишите симптом", phase: "collect", version: 1 }));
  assert.equal(match("ticket", "POST", path, { phase: "confirm" }), false);
  assert.ok(match("ticket", "POST", path, { phase: "ticket_created", ticket_id: "abc" }));
  assert.equal(match("mine", "GET", "/support/tickets?queue=true&offset=0", []), false);
  assert.ok(match("mine", "GET", "/support/tickets?queue=false&offset=0", []));
  assert.equal(match("resolve", "PATCH", "/support/tickets/123", { status: "open" }), false);
});
