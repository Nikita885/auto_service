// Only run against a fresh, isolated Django ui_test DB with bootstrap_demo.
const { test } = require("node:test");
const assert = require("node:assert/strict");
const { chromium } = require("playwright");
const base = "http://127.0.0.1:8765";

test("Django + PostgreSQL: consent, OTP, session recovery and staff roles", {
  skip: process.env.UI_LIVE_DEMO !== "1" || process.env.UI_BASE_URL !== base,
  timeout: 120000,
}, async () => {
  const browser = await chromium.launch({ executablePath: process.env.PW_EXECUTABLE });
  const errors = [];
  try {
    const page = await browser.newPage({ viewport: { width: 360, height: 800 } });
    page.on("pageerror", e => errors.push(e.message));
    await page.goto(base + "/");
    await page.getByRole("link", { name: "Записаться в приложении", exact: true }).click();
    await page.waitForURL(base + "/app/");
    const phone = "+7900" + String(Date.now()).slice(-7);
    await page.locator("#phone").fill(phone);
    const next = page.getByRole("button", { name: "Продолжить", exact: true });
    assert.ok(await next.isDisabled());
    await page.locator("#phone-consent").check();
    await page.locator("#phone").fill(phone.slice(0, -1));
    assert.ok(!(await page.locator("#phone-consent").isChecked()));
    await page.locator("#phone").fill(phone);
    await page.locator("#phone-consent").check();
    const challenge = page.waitForResponse(r => r.url().endsWith("/auth/otp/request/"));
    await next.click();
    assert.equal((await challenge).status(), 200);
    // The local console transport pre-fills the code. Never print it or tokens.
    const verified = page.waitForResponse(r => r.url().endsWith("/auth/otp/verify/"));
    await page.getByRole("button", { name: "Войти", exact: true }).click();
    assert.equal((await verified).status(), 200);
    await page.locator("#name").fill("Тест");
    await page.getByRole("button", { name: "Дальше", exact: true }).click();
    await page.getByRole("button", { name: "Добавлю машину позже" }).click();
    const book = page.getByRole("button", { name: "Записаться в сервис", exact: true });
    await book.waitFor();
    await page.reload();
    await book.waitFor();
    await book.click();
    await page.getByRole("button", { name: /Северная/ }).click();
    await page.locator(".wizard .choice").first().click();
    await page.locator(".wizard .choice").filter({ hasText: /5W/i }).first().click();
    // Keep the visit clear of today's rescheduling and cancellation cutoffs.
    await page.locator(".days .day").nth(1).click();
    await page.locator('.days .day[aria-pressed=true]').waitFor();
    await page.locator(".slot-btn").last().click();
    await page.getByRole("button", { name: /Проверить запись/ }).click();
    await page.getByRole("button", { name: "Подтвердить запись", exact: true }).click();
    await page.locator(".done-head").waitFor();
    await page.getByRole("button", { name: "Готово", exact: true }).click();
    await page.getByRole("button", { name: "Перенести", exact: true }).click();
    // The first free slot today may already be inside the cancellation cutoff.
    // Pick a different future day and verify the actual decision of the API.
    await page.locator(".days .day").nth(2).click();
    await page.locator(".days .day").nth(2).and(page.locator('[aria-pressed=true]')).waitFor();
    await page.locator('.slot-btn[aria-pressed=false]').first().click();
    const rescheduled = page.waitForResponse(r => r.url().endsWith("/reschedule/"));
    await page.locator(".sticky-actions button").filter({ hasText: /Перенести/ }).click();
    const moved = await rescheduled;
    assert.equal(moved.status(), 200);
    assert.equal((await moved.json()).can_cancel, true);
    await page.getByText("Запись перенесена", { exact: true }).waitFor();
    await page.getByRole("button", { name: "Управление записью" }).click();
    await page.getByRole("button", { name: /Отменить запись/ }).click();
    await page.getByRole("button", { name: "Отменить запись", exact: true }).click();
    await page.locator(".ticket").waitFor({ state: "detached" });
    await page.close();

    for (const [role, number, path] of [["master", "1", "/master/"], ["admin", "0", "/admin-panel/"]]) {
      const staff = await browser.newPage({ viewport: { width: 1366, height: 768 } });
      staff.on("pageerror", e => errors.push(e.message));
      await staff.goto(base + path);
      await staff.locator("#phone").fill("+7900000000" + number);
      await staff.locator("#password").fill(role + "12345");
      await staff.locator("#btn-login").click();
      await staff.locator("#workspace").waitFor();
      const finance = staff.locator('[data-tab="finance"]');
      if (role === "admin") {
        const report = staff.waitForResponse(r => r.url().includes("/master/finance/?"));
        await finance.click();
        assert.equal((await report).status(), 200);
        await staff.locator("#finance-export:enabled").waitFor();
      } else {
        assert.ok(await finance.isHidden());
        await staff.locator('[data-tab="services"]').click();
        await staff.locator("#s-rows tr").first().waitFor();
      }
      await staff.close();
    }
    assert.deepEqual(errors, []);
  } finally { await browser.close(); }
});
