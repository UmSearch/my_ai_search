import { test, expect } from "@playwright/test";

test("stand admin receives a sourced answer and processes a persisted support ticket", async ({ page }) => {
  const origin = "http://presentation.localhost:8085";
  const client = page.context().request;
  const endpoint = path => "/api/v1" + path;
  expect([401, 403]).toContain((await client.get(endpoint("/admin/users"))).status());
  expect((await client.post(endpoint("/presentation/session"), { headers: { Origin: "http://localhost" } })).status()).toBe(403);
  await page.goto("/");
  await expect(page.locator(".demo-bar")).toBeVisible({ timeout: 90000 });
  await page.getByRole("button", { name: "Пропустить обучение" }).click();
  const cookies = await page.context().cookies();
  expect(cookies.find(cookie => cookie.name === "access_token")).toMatchObject({ domain: "presentation.localhost", httpOnly: true });
  const get = async path => {
    const reply = await client.get(endpoint(path));
    expect(reply.ok(), path + ": " + reply.status()).toBeTruthy();
    return reply.json();
  };
  const post = async (path, data) => {
    const reply = await client.post(endpoint(path), { data, headers: { Origin: origin }, timeout: 120000 });
    expect(reply.ok(), path + ": " + reply.status()).toBeTruthy();
    return reply.json();
  };
  expect(await get("/auth/me")).toMatchObject({ role: "admin", email: "presenter@example.com" });
  expect(await get("/support/status")).toMatchObject({ models: "ready", engine: "llm", knowledge_ready: true });
  const conversation = await post("/conversations");
  const reply = await post("/chat/messages", { conversation_id: conversation.id, message: "Как заправить чековую ленту в АТОЛ FPrint-22ПТК?" });
  expect(reply.status).toBe("answered");
  expect(reply.answer?.length).toBeGreaterThan(0);
  expect(reply.sources.length).toBeGreaterThan(0);
  const session = await post("/support/sessions");
  const turn = (message, extra = {}) => post(`/support/sessions/${session.id}/messages`, { message, ...extra });
  const choice = session.choices[0];
  await turn(choice.label, { choice_id: choice.id });
  expect((await turn("передать специалисту")).phase).toBe("confirm");
  const ticket = await turn("Отправить без дополнения", { action: "send_without_details" });
  expect(ticket.phase).toBe("ticket_created");
  expect(await get(`/support/tickets/${ticket.ticket_id}`)).toMatchObject({ id: ticket.ticket_id });
  await page.locator('[data-tour="admin-open"]').click();
  await expect(page.locator(".ad-shell")).toBeVisible();
  await page.locator('[data-tour="admin-escalations"]').click();
  const card = page.locator(".support-ticket-card").filter({ hasText: ticket.ticket_id });
  await card.click();
  await page.locator("#support-ticket-status").selectOption("resolved");
  await page.locator("#support-resolution").fill("Проверено на презентационном стенде.");
  await page.getByRole("button", { name: "Сохранить и назначить на себя" }).click();
  await expect.poll(async () => (await get(`/support/tickets/${ticket.ticket_id}`)).status).toBe("resolved");
});
