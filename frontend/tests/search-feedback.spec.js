import { test, expect } from "@playwright/test";

async function mockSession(page, role, respond) {
  await page.route("**/api/v1/**", async (route) => {
    const req = route.request();
    const url = new URL(req.url());
    const path = url.pathname.slice("/api/v1".length);
    if (path === "/auth/me") return route.fulfill({ json: { id: 7, email: "demo@example.com", role } });
    if (path === "/admin/notifications/summary") return route.fulfill({ json: { total_open: 0 } });
    return respond({ route, req, path, params: url.searchParams });
  });
  await page.goto("/");
}

for (const width of [390, 1280]) {
  test(`history opens an old answer, votes persist and ticket filters work at ${width}px`, async ({ page }) => {
    await page.setViewportSize({ width, height: 810 });
    const time = new Date().toISOString();
    let helpful = null;
    const answer = { conversation_id: "one", id: "old", role: "assistant", content: "Настройка учёта остатков", created_at: time };
    await mockSession(page, "user", async ({ route, req, path }) => {
      if (path === "/conversations/my-escalations") return route.fulfill({
        json: ["new", "in_progress", "resolved", "closed"].map((status) => ({
          work_status: status, id: status, question: status, created_at: time, resolution: "Готово",
        })),
      });
      if (path === "/conversations/search") {
        expect(req.postDataJSON().query).toBe("ОСТАТ");
        return route.fulfill({ json: { items: [{ ...answer, message_id: "old", excerpt: answer.content }], has_more: false } });
      }
      if (path === "/conversations/one/messages") return route.fulfill({
        json: [{ ...answer, helpful }, ...Array.from({ length: 20 }, (_, i) => ({
          ...answer, id: `m${i}`, content: "Другое сообщение",
        }))],
      });
      if (path.endsWith("/old/feedback")) {
        expect(req.method()).toBe("PUT");
        helpful = req.postDataJSON().helpful;
        return route.fulfill({ json: { helpful } });
      }
      return route.abort();
    });

    if (width < 900) await page.getByLabel("Открыть историю диалогов").click();
    await page.getByRole("searchbox").fill("ОСТАТ");
    await page.locator(".history-hit").click();
    const match = page.locator("#message-old");
    await expect(match).toBeInViewport();
    const down = match.getByRole("button", { name: "Ответ не помог" });
    await down.click();
    await expect(down).toHaveAttribute("aria-pressed", "true");
    await expect(match).toBeInViewport();
    await page.reload();
    await expect(down).toHaveAttribute("aria-pressed", "true");
    const up = match.getByRole("button", { name: "Ответ полезен" });
    await up.click();
    await expect(up).toHaveAttribute("aria-pressed", "true");
    await expect(down).toHaveAttribute("aria-pressed", "false");
    await up.click();
    await expect(up).toHaveAttribute("aria-pressed", "false");

    await page.getByRole("button", { name: "Мои заявки" }).click();
    const tickets = page.getByRole("dialog").locator("article h3");
    await expect(tickets).toHaveCount(4);
    await page.getByRole("button", { name: "Активные" }).click();
    await expect(tickets).toHaveText(["new", "in_progress"]);
    await page.getByRole("button", { name: "Решённые" }).click();
    await expect(tickets).toHaveText(["resolved", "closed"]);
  });
}

test("IT combines assignment and status filters", async ({ page }) => {
  await mockSession(page, "it", ({ route, params }) => {
    const mine = params.get("assigned_to_me") === "true";
    const status = params.get("work_status");
    const row = { id: "ticket", question: mine ? (status ? "Мои в работе" : "Мои обращения") : "Общая очередь",
      created_at: new Date().toISOString(), work_status: "in_progress" };
    return route.fulfill({ json: { items: [row], total: 1 } });
  });
  await expect(page.getByText("Общая очередь")).toBeVisible();
  await page.getByLabel("Назначенные мне").check();
  await expect(page.getByText("Мои обращения")).toBeVisible();
  await page.getByLabel("Показать").selectOption("in_progress");
  await expect(page.getByText("Мои в работе")).toBeVisible();
});

test("admin reads negative answers, downloads the selected period and searches archived titles", async ({ page }) => {
  await mockSession(page, "admin", ({ route, path, params }) => {
    const days = params.get("days");
    if (path.endsWith("/dashboard")) return route.fulfill({ json: { overview: {} } });
    if (path.endsWith("/feedback")) return route.fulfill({
      json: { total: 1, positive: 3, items: [{ id: "bad", rated_at: new Date().toISOString(),
        question: `Вопрос за ${days} дн.`, answer: "Неточный ответ" }] },
    });
    if (path.endsWith("/export")) {
      expect(days).toBe("7");
      return route.fulfill({ body: "test download", contentType: "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet" });
    }
    if (path.endsWith("/documents")) {
      const title = (params.get("archived") === "true" ? "Архив" : "Поиск") + " · " + (params.get("q") || "Все");
      return route.fulfill({ json: { total: 1, items: [{ id: "doc", title }] } });
    }
    return route.abort();
  });
  await page.getByText("Вопрос за 30 дн.", { exact: false }).click();
  await expect(page.getByText("Неточный ответ")).toBeVisible();
  await page.getByRole("button", { name: "7 дней" }).click();
  await expect(page.getByText("Вопрос за 7 дн.", { exact: false })).toBeVisible();
  const download = page.waitForEvent("download");
  await page.getByRole("button", { name: "Скачать Excel" }).click();
  expect((await download).suggestedFilename()).toBe("analytics-7d.xlsx");
  await page.getByRole("button", { name: "База знаний", exact: true }).click();
  await page.getByRole("searchbox").fill("  1С & НДС  ");
  await expect(page.getByText("Поиск · 1С & НДС")).toBeVisible();
  await page.getByLabel("Показать").selectOption("archived");
  await expect(page.getByText("Архив · 1С & НДС")).toBeVisible();
});

test("server history syncs new messages, deletion and empty chats without losing failed deletes", async ({ page }) => {
  await page.clock.install();
  let rows = [{ id: "first", title: "Склад", preview: "Старый ответ", last_message_id: "before" }];
  let creates = 0;
  let failed = true;
  await mockSession(page, "user", ({ req, path, route }) => {
    if (path === "/conversations" && req.method() === "GET") return route.fulfill({ json: rows });
    if (path === "/conversations" && req.method() === "POST") {
      creates++;
      rows = [{ id: "empty", title: "Новый диалог", last_message_id: null }, ...rows];
      return route.fulfill({ json: rows[0] });
    }
    if (path === "/conversations/first/messages") {
      const item = rows.find(({ id }) => id === "first");
      return route.fulfill({ json: [{ id: item.last_message_id, role: "assistant", content: item.preview }] });
    }
    if (path === "/conversations/empty" && req.method() === "DELETE") {
      if (failed) return route.fulfill({ status: 503 });
      rows = rows.filter(({ id }) => id !== "empty");
      return route.fulfill({ status: 204 });
    }
    return route.fulfill({ json: [] });
  });
  await expect(page.locator(".chat-thread")).toContainText("Старый ответ");
  rows[0] = { ...rows[0], preview: "Ответ со второго устройства", last_message_id: "after" };
  await page.clock.fastForward(11000);
  await expect(page.locator(".chat-thread")).toContainText("Ответ со второго устройства");
  await page.getByTitle("Новый диалог", { exact: true }).click();
  await expect(page.locator(".conversation-entry")).toHaveCount(2);
  await page.getByTitle("Новый диалог", { exact: true }).click();
  expect(creates).toBe(1);
  page.on("dialog", (dialog) => dialog.accept());
  const remove = page.getByLabel("Удалить диалог «Новый диалог»");
  await remove.click();
  await expect(page.getByRole("alert")).toContainText("Не удалось удалить");
  await expect(remove).toBeVisible();
  failed = false;
  await remove.click();
  await expect(remove).toHaveCount(0);
  await expect(page.locator(".chat-thread")).toContainText("Ответ со второго устройства");
  rows = [];
  await page.clock.fastForward(11000);
  await expect(page.locator(".conversation-entry")).toHaveCount(0);
  await expect(page.locator(".chat-thread")).not.toContainText("Ответ со второго устройства");
});

test("only viewed replies are marked as read across reloads", async ({ page }) => {
  const ticket = { id: "ticket", work_status: "resolved", question: "Вопрос", resolution: "Решение" };
  await mockSession(page, "user", ({ route, path }) =>
    route.fulfill({ json: path.endsWith("my-escalations") ? [ticket] : [] }));
  await expect(page.locator(".reply-notice")).toBeVisible();
  await page.reload();
  await page.getByText("Посмотреть ответ").click();
  await expect(page.locator(".ticket-answer")).toContainText("Решение");
  await expect(page.locator(".ticket-answer[data-unread]")).toHaveCount(0);
  await page.getByLabel("Закрыть", { exact: true }).click();
  await page.reload();
  await expect(page.getByRole("button", { name: "Мои заявки" })).toContainText("1");
  await expect(page.locator(".reply-notice")).toHaveCount(0);
});

test("mobile admin can reach navigation and logout, and dismiss a spam topic", async ({ page }) => {
  await page.setViewportSize({ width: 375, height: 780 });
  let dismissed = false;
  await mockSession(page, "admin", ({ route, req, path }) => {
    if (path.endsWith("/unanswered-clusters")) {
      const items = dismissed ? [] : [{ cluster_key: "spam", question: "Рекламная рассылка", unique_users_count: 1, total_attempts: 2 }];
      return route.fulfill({ json: { items, total: items.length } });
    }
    if (path.endsWith("/dismiss")) {
      expect(req.postDataJSON()).toEqual({ cluster_key: "spam" });
      dismissed = true;
      return route.fulfill({ status: 204 });
    }
    return route.fulfill({ json: { items: [], total: 0, overview: {} } });
  });
  const logout = page.getByRole("button", { name: "Выйти" });
  await expect(logout).toBeInViewport();
  const nav = page.getByRole("navigation");
  const logoutBox = await logout.boundingBox();
  expect(logoutBox.y + logoutBox.height).toBeLessThanOrEqual((await nav.boundingBox()).y);
  await nav.getByText("Без ответа").click();
  await page.getByText("Рекламная рассылка", { exact: true }).click();
  await page.getByText("Отклонить как спам", { exact: false }).click();
  await page.getByRole("button", { name: "Подтвердить" }).click();
  await expect(page.getByText("Вопросов без ответа пока нет")).toBeVisible();
  await nav.getByText("Пользователи").click();
  await expect(logout).toBeInViewport();
  await logout.click();
  await expect(page.locator(".auth-card")).toBeVisible();
});
