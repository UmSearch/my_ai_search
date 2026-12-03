import { test, expect } from "@playwright/test";

// Browser contract fixtures. The live suite uses the Compose server.
async function stand(page, { role = "admin", models = "ready", sessionStatus = 200 } = {}) {
  const calls = [];
  let nextId = 0;
  await page.route("**/api/v1/**", async route => {
    const path = new URL(route.request().url()).pathname.slice("/api/v1".length);
    calls.push([route.request().method(), path, route.request().postData()]);
    const json = (payload, status = 200) => route.fulfill({ json: payload, status });
    if (path === "/health") return json({ status: "ok", models });
    if (path === "/presentation/session") return json({ status: "OK" }, sessionStatus);
    if (path === "/auth/me") return json({ id: 1, role, email: "presenter@example.com" });
    if (path === "/conversations") return json({ id: `00000000-0000-0000-0000-${String(++nextId).padStart(12, "0")}` }, 201);
    if (path === "/chat/messages") return json({ status: "answered", answer: "Ответ от проверочного сервера", confidence: 0.95,
      sources: [{ title: "Руководство АТОЛ", url: "https://example.com/manual", score: 0.95 }] });
    if (path === "/admin/documents") return json({ items: [], total: 0 });
    return json([]);
  });
  await page.goto("/");
  return calls;
}

test("automatic server login, sourced chat and presentation admin", async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 980 });
  const calls = await stand(page);
  await expect(page.locator(".demo-bar")).toBeVisible();
  expect(calls.slice(0, 3).map(call => call.slice(0, 2))).toEqual([
    ["GET", "/health"], ["POST", "/presentation/session"], ["GET", "/auth/me"],
  ]);
  expect(calls[1][2]).toBeNull();
  await page.getByRole("button", { name: "Начать", exact: true }).click();
  await page.locator('[data-tour="new-chat"]').click();
  await expect(page.locator(".demo-coach h2")).toHaveText("Задайте вопрос");
  await expect(page.locator(".demo-highlight")).toBeVisible();
  await page.locator(".composer-input").fill("Как заправить ленту?");
  await page.locator(".composer-send").click();
  await expect(page.locator(".demo-coach h2")).toHaveText("Проверьте источник");
  await expect(page.getByText("Ответ от проверочного сервера", { exact: true }).first()).toBeVisible();
  await expect(page.locator('[data-tour="sources"] a').first()).toHaveAttribute("href", "https://example.com/manual");
  await page.getByRole("button", { name: "Пропустить обучение" }).click();
  await page.locator('[data-tour="admin-open"]').click();
  await expect(page.locator(".ad-shell")).toBeVisible();
  await expect.poll(() => calls.some(call => call[1] === "/admin/documents")).toBe(true);
  await page.getByRole("button", { name: "Повторить обучение" }).click();
  await expect(page.locator(".demo-coach h2")).toContainText("Пройдите путь");
});
test("refuses a cashier session", async ({ page }) => {
  await stand(page, { role: "kassir" });
  await expect(page.getByRole("status")).toContainText("не подтвердил");
  await expect(page.locator(".admin-entry,.demo-bar,.composer-input")).toHaveCount(0);
});
test("unavailable AI is visible and prevents automatic login", async ({ page }) => {
  const calls = await stand(page, { models: "failed" });
  await expect(page.getByRole("status")).toContainText("Модели ИИ не готовы");
  expect(calls.some(call => call[1] === "/presentation/session")).toBe(false);
});
test("denied session never opens the product", async ({ page }) => {
  const calls = await stand(page, { sessionStatus: 403 });
  await expect(page.getByRole("button", { name: "Попробовать снова" })).toBeVisible();
  await expect(page.locator(".admin-entry,.demo-bar")).toHaveCount(0);
  expect(calls.some(call => call[1] === "/auth/me")).toBe(false);
});
test("mobile progress survives reload and can restart", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await stand(page);
  await page.getByRole("button", { name: "Начать", exact: true }).click();
  await page.getByRole("button", { name: "Пропустить шаг" }).click();
  await page.reload();
  await expect(page.locator(".demo-coach h2")).toHaveText("Задайте вопрос");
  await page.getByRole("button", { name: "Повторить обучение" }).click();
  await expect(page.locator(".demo-coach h2")).toContainText("Пройдите путь");
});
