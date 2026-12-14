const { test } = require("node:test");
const assert = require("node:assert/strict");
const { chromium } = require("playwright");
const fs = require("node:fs/promises");
const path = require("node:path");
const http = require("node:http");

test("workshop retains disabled services, filters 1C and preserves cents", {
  skip: !process.env.MASTER_PREVIEW_HTML, timeout: 90000,
}, async () => {
  const root = path.resolve(__dirname, "../../apps/web/static");
  const html = await fs.readFile(process.env.MASTER_PREVIEW_HTML);
  const server = http.createServer(async (req, res) => {
    const pathname = new URL(req.url, "http://localhost").pathname;
    if (pathname === "/master/") { res.setHeader("Content-Type", "text/html; charset=utf-8"); res.end(html); return; }
    if (!pathname.startsWith("/static/")) { res.writeHead(404); res.end(); return; }
    const file = path.resolve(root, pathname.slice(8));
    if (!file.startsWith(root + path.sep)) { res.writeHead(403); res.end(); return; }
    try {
      res.setHeader("Content-Type", file.endsWith(".js") ? "application/javascript" : file.endsWith(".css") ? "text/css" : "image/svg+xml");
      res.end(await fs.readFile(file));
    } catch { res.writeHead(404); res.end(); }
  });
  await new Promise(resolve => server.listen(0, "127.0.0.1", resolve));
  const base = `http://127.0.0.1:${server.address().port}`;
  const browser = await chromium.launch({ headless: true, executablePath: process.env.PW_EXECUTABLE });
  try {
    for (const width of [1440, 390, 360]) {
      const page = await browser.newPage({ viewport: { width, height: 1000 } });
      const errors = [];
      const unexpected = [];
      const downloads = [];
      const role = width === 390 ? "master" : "admin";
      page.on("pageerror", error => errors.push(error.message));
      await page.addInitScript(() => {
        localStorage.setItem("staff.access", "ui-test"); localStorage.setItem("staff.refresh", "ui-test");
      });
      const rows = [
        { id: "s1", category: "c1", name: "Шиномонтаж", description: "", is_active: true,
          price: "1250.99", material_price: "50.15", work_price: "1200.84", quantity: 0,
          is_limited: false, sort_order: 100, onec_managed: true, onec_code: "НФ-00000003",
          onec_name: "Шиномонтаж", onec_deleted: false, client_visible: true },
        { id: "s2", category: "c1", name: "Новая услуга", description: "", is_active: false,
          price: "0.00", material_price: "0.00", work_price: "0.00", quantity: 0,
          is_limited: false, sort_order: 100, onec_managed: true, onec_code: "NEW-42",
          onec_name: "Новая услуга", onec_deleted: false, client_visible: false },
      ];
      await page.route("**/api/v1/**", async route => {
        const request = route.request();
        const p = new URL(request.url()).pathname.replace("/api/v1", "");
        let data;
        if (p === "/auth/me/") data = { role, full_name: "Тестовый сотрудник" };
        else if (p === "/service-points/") data = [{ id: "p1", name: "Полевая 4" }];
        else if (p === "/master/bookings/") data = { results: [] };
        else if (p === "/master/bookings/summary/") data = { total: 0, pending: 0, in_progress: 0, completed: 0 };
        else if (p === "/master/live-drafts/") data = [];
        else if (p === "/master/service-categories/") data = {
          points: [{ id: "p1", name: "Полевая 4", split_posts: true, posts_count: 2, slot_minutes: 30, timezone: "Asia/Yekaterinburg" }],
          categories: [{ id: "c1", service_point: "p1", name: "Услуги 1С", is_active: true, services: rows }],
          service_sync: { last_success_at: "2026-11-29T12:00:00Z", last_error: "" },
        };
        else if (p === "/master/schedule/") data = {
          enabled:true, posts_count:2, timezone:"Asia/Yekaterinburg", slot_minutes:30,
          settings:{opens_at:"09:00:00",closes_at:"19:00:00",workdays:[],calendar_step_minutes:15,
            break_start:null,break_end:null}, paused:[], busy:[],
          bookings:[{ id:"b1", post_number:1, start_at:"2026-11-30T04:00:00Z", end_at:"2026-11-30T05:00:00Z", client_name:"Тестовый клиент", car_model:"Lada Vesta", service_title:"Шиномонтаж", status:"in_progress" }],
          reservations:[{ id:"r1", post_number:2, start_at:"2026-11-30T05:00:00Z", end_at:"2026-11-30T09:00:00Z", reason:"Резерв под ремонт" }],
          conflicts:[], overdue:[],
        };
        else if (p === "/master/finance/") {
          const totals = { revenue: 900.01, cost: 950.02, gross: -50.01, reward: null, after_reward: null };
          data = {
            period: { date_from: "2026-12-01", date_to: "2026-12-08" },
            employees: { sem: "Семёнов" }, totals, incomplete: [],
            breakdown: [{ label: "Услуги", totals, by_employee: { sem: totals } }],
            documents: [{ number: "НФ-125", point: "Полевая 4", totals,
              rows: [{ date: "2026-12-08", name: "Диагностика", employee: "sem", ...totals }],
              composition: [] }],
          };
        } else if (p === "/master/finance/xlsx/") {
          downloads.push(new URL(request.url()).searchParams);
          await route.fulfill({ contentType: "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            body: "download fixture" });
          return;
        } else if (p.startsWith("/master/services/") && request.method() === "PATCH") {
          const row = rows.find(row => p.includes(row.id));
          Object.assign(row, request.postDataJSON()); row.client_visible = row.is_active; data = row;
        } else { unexpected.push(p); data = {}; }
        await route.fulfill({ json: data });
      });
      await page.goto(base + "/master/");
      const financeTab = page.locator('[data-tab="finance"]');
      if (role === "admin") {
        await financeTab.click();
        await page.locator("#finance-output summary").filter({ hasText: "НФ-125" }).click();
        assert.match(await page.locator("#finance-output").innerText(), /Диагностика/);
        const total = page.getByRole("region", { name: "Итоги", exact: true });
        assert.match(await total.innerText(), /900,01\s₽.*950,02\s₽.*-50,01\s₽.*—.*—/);
        assert.equal(await page.evaluate(() => document.documentElement.scrollWidth > innerWidth), false);
        await total.focus();
        assert.ok(await total.evaluate(el => el === document.activeElement));
        await page.screenshot({path: `test-results/finance-${width}.png`});
        const downloaded = page.waitForEvent("download");
        await page.getByRole("button", { name: "Excel", exact: true }).click();
        assert.equal((await downloaded).suggestedFilename(), "onec-finance.xlsx");
        assert.equal(downloads[0].get("date_from"), "2026-12-01");
        await page.locator("#finance-form [name=date_from]").fill("2026-12-03");
        assert.equal(await page.locator("#finance-export").isDisabled(), true);
        assert.equal(await page.locator("#finance-output").innerText(), "");
      } else {
        await page.locator("#workspace").waitFor();
        assert.equal(await financeTab.isVisible(), false);
      }
      await page.locator('[data-tab="services"]').click();
      await page.locator("#s-rows tr").filter({ hasText: "NEW-42" }).waitFor();
      assert.equal(await page.locator("#s-rows tr").count(), 2);
      assert.match(await page.locator("#s-rows").innerText(), /1\s*250,99/);
      assert.equal(await page.getByRole("button", { name: "Кому позвонить" }).count(), 0);
      await page.getByRole("checkbox", { name: "В работе: Шиномонтаж", exact: true }).uncheck();
      await page.waitForTimeout(100);
      assert.equal(await page.locator("#s-rows tr").count(), 2);
      await page.locator("#s-state").selectOption("active");
      assert.match(await page.locator("#s-rows").innerText(), /По этим фильтрам услуг нет/);
      await page.locator("#s-state").selectOption("all");
      await page.locator("#s-search").fill("NEW-42");
      assert.equal(await page.locator("#s-rows tr").count(), 1);
      await page.locator("#s-search").fill("");
      await page.getByRole("button", { name: "Изменить Шиномонтаж", exact: true }).click();
      assert.equal(await page.locator("#svc-name").getAttribute("readonly"), "");
      assert.equal(await page.locator("#svc-price").inputValue(), "1250.99");
      assert.equal(await page.locator("#svc-material").count(), 0);
      assert.equal(await page.locator("#svc-minutes").inputValue(), "0");
      await page.locator("#svc-price").fill("50.14");
      await page.getByRole("button", { name: "Сохранить", exact: true }).click();
      assert.match(await page.locator("#svc-price").evaluate(el => el.validationMessage), /50,15/);
      assert.equal(rows[0].price, "1250.99");
      await page.locator("#svc-price").fill("1250.99");
      assert.ok(await page.locator("#svc-revised-material").isHidden());
      await page.getByRole("button", { name: "Сохранить", exact: true }).click();
      await page.locator("#svc-price").waitFor({ state: "detached" });
      assert.equal(rows[0].price, "1250.99");
      assert.equal(rows[0].material_price, "50.15");
      await page.getByRole("button", { name: "Изменить Шиномонтаж", exact: true }).click();
      await page.locator("#svc-price").fill("50.14");
      await page.locator("#svc-revised-material").fill("50.15");
      await page.getByRole("button", { name: "Сохранить", exact: true }).click();
      assert.equal(rows[0].price, "1250.99");
      await page.locator("#svc-revised-material").fill("30.13");
      await page.getByRole("button", { name: "Сохранить", exact: true }).click();
      await page.locator("#svc-price").waitFor({ state: "detached" });
      assert.equal(rows[0].price, "50.14");
      assert.equal(rows[0].material_price, "30.13");
      await fs.mkdir("test-results", { recursive: true });
      await page.evaluate(() => window.scrollTo(0, 0));
      await page.screenshot({ path: `test-results/master-${width}.png`, fullPage: true });
      assert.deepEqual(errors, []);
      assert.deepEqual(unexpected, []);
      await page.close();
    }
  } finally {
    await browser.close();
    await new Promise(resolve => server.close(resolve));
  }
});
