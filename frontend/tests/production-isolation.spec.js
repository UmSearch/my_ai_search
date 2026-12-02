import { test, expect } from "@playwright/test";

test("URL and stored demo flags cannot bypass normal authentication", async ({ page }) => {
  let authChecks = 0;
  await page.addInitScript(() => {
    localStorage.setItem("demo", "true");
    localStorage.setItem("VITE_DEMO_MODE", "true");
    sessionStorage.setItem("ai-search-demo-tour-v1", JSON.stringify({ id: "admin", active: true }));
  });
  await page.route("**/api/v1/auth/me", route => { authChecks++; return route.fulfill({ status: 401, json: { detail: "Unauthorized" } }); });
  await page.goto("/?demo=true&mode=demo");
  await expect(page.locator(".auth-page")).toBeVisible();
  await expect(page.locator(".demo-bar")).toHaveCount(0);
  await expect(page.locator(".admin-entry")).toHaveCount(0);
  expect(authChecks).toBeGreaterThan(0);
  await page.getByRole("button", { name: "Продолжить без входа →", exact: true }).click();
  await expect(page.locator(".composer-input")).toBeVisible();
  await expect(page.locator(".admin-entry")).toHaveCount(0);
});

