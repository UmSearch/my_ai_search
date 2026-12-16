import { test, expect } from '@playwright/test';

for (const viewport of [{ width: 390, height: 844 }, { width: 390, height: 430 }, { width: 1280, height: 800 }]) {
  test(`tickets and send remain accessible at ${viewport.width}x${viewport.height}`, async ({ page }) => {
    await page.setViewportSize(viewport);
    const errors = [];
    page.on('pageerror', error => errors.push(error.message));
    let sent = false;
    await page.route('**/api/v1/**', async route => {
      const path = new URL(route.request().url()).pathname;
      let body = [];
      if (path.endsWith('/auth/me')) body = { id: 'test-user', email: 'test@example.com', role: 'user' };
      if (path.endsWith('/conversations')) body = { id: 'test-conversation' };
      if (path.endsWith('/chat/messages')) {
        sent = true;
        body = { message_id: 'test-answer', status: 'answered', answer: 'Тестовый ответ.', sources: [], confidence: 1 };
      }
      await route.fulfill({ json: body });
    });
    await page.goto('/');
    const support = page.getByRole('button', { name: 'Мои заявки', exact: true });
    await expect(page.getByText('Помочь с неисправностью')).toHaveCount(0);
    await expect(support).toBeVisible();
    await page.locator('.composer-input').fill('Проверка отправки\nВторая строка\nТретья строка');
    const send = page.locator('.composer-send');
    await expect(send).toBeEnabled();
    const supportBox = await support.boundingBox();
    const sendBox = await send.boundingBox();
    expect(supportBox.x + supportBox.width <= sendBox.x || sendBox.x + sendBox.width <= supportBox.x ||
      supportBox.y + supportBox.height <= sendBox.y || sendBox.y + sendBox.height <= supportBox.y).toBeTruthy();
    await send.click();
    await expect.poll(() => sent).toBe(true);
    await expect(page.locator('.chat-thread').getByText('Тестовый ответ.', { exact: true })).toBeVisible();
    if (process.env.MOBILE_SCREENSHOT && viewport.width === 390 && viewport.height === 844) {
      await page.screenshot({ path: process.env.MOBILE_SCREENSHOT });
    }
    await support.click();
    await expect(page.getByRole('dialog', { name: 'Мои заявки' })).toBeVisible();
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
    await page.getByRole('button', { name: 'Закрыть', exact: true }).click();
    await expect(page.getByRole('dialog')).toHaveCount(0);
    await expect(page.locator('.composer-input')).toBeVisible();
    expect(errors).toEqual([]);
  });
}
