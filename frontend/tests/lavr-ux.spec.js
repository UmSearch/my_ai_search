import { test, expect } from '@playwright/test';

test('history search, rating and ticket filters', async ({ page }) => {
  const cid = '11111111-1111-4111-8111-111111111111';
  const mid = '22222222-2222-4222-8222-222222222222';
  const errors = [];
  const ratings = [];
  page.on('pageerror', error => errors.push(error.message));
  await page.setViewportSize({ width: 1280, height: 800 });
  await page.route('**/api/v1/**', async route => {
    const path = new URL(route.request().url()).pathname;
    let body = [];
    if (path.endsWith('/auth/me')) body = { id: 1, email: 'user@example.com', role: 'user' };
    if (path.endsWith('/conversations')) body = { id: cid, created_at: new Date().toISOString() };
    if (path.endsWith('/chat/messages')) body = { message_id: mid, status: 'answered', answer: 'Ответ про склад.', sources: [], confidence: 1 };
    if (path.endsWith('/conversations/search')) body = route.request().postDataJSON().query === 'склад' ? [cid] : [];
    if (path.endsWith('/feedback')) {
      const { rating } = route.request().postDataJSON();
      ratings.push(rating);
      body = { rating };
    }
    if (path.endsWith('/my-escalations')) body = [
      { id: '1', question: 'Активная задача', work_status: 'new', created_at: new Date().toISOString() },
      { id: '2', question: 'Решённая задача', work_status: 'resolved', resolution: 'Готово', created_at: new Date().toISOString() },
    ];
    await route.fulfill({ json: body });
  });
  await page.goto('/');
  await page.locator('.composer-input').fill('Где остатки?');
  await page.locator('.composer-send').click();
  await expect(page.getByText('Ответ про склад.', { exact: true }).first()).toBeVisible();
  const down = page.getByRole('button', { name: 'Неполезный ответ' });
  await down.click();
  await expect(down).toHaveAttribute('aria-pressed', 'true');
  await down.click();
  await expect(down).toHaveAttribute('aria-pressed', 'false');
  expect(ratings).toEqual(['down', null]);
  const search = page.getByRole('searchbox', { name: 'Поиск по истории диалогов' });
  if (!(await search.isVisible())) await page.getByRole('button', { name: 'Переключить панель диалогов' }).click();
  await search.fill('несуществующий');
  await expect(page.getByText('Диалоги не найдены')).toBeVisible();
  await search.fill('склад');
  await expect(page.locator('.conversation-item')).toHaveCount(1);
  await page.getByRole('button', { name: 'Мои заявки', exact: true }).first().click();
  const dialog = page.getByRole('dialog', { name: 'Мои заявки' });
  await expect(dialog).toBeVisible();
  await dialog.getByRole('combobox', { name: 'Статус моих заявок' }).selectOption('active');
  await expect(dialog.getByText('Активная задача')).toBeVisible();
  await expect(dialog.getByText('Решённая задача')).toHaveCount(0);
  await dialog.getByRole('combobox', { name: 'Статус моих заявок' }).selectOption('done');
  await expect(dialog.getByText('Решённая задача')).toBeVisible();
  await expect(dialog.getByText('Активная задача')).toHaveCount(0);
  expect(errors).toEqual([]);
});
