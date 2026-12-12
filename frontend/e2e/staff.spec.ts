import { test, expect, type Page } from "@playwright/test";
import { readFileSync } from "node:fs";

type Fixture = {
  accounts: Record<string, { email: string; password: string }>;
  ui_past: number;
  future: number;
  service_id: number;
  service_name: string;
};
function fixture(): Fixture {
  if (
    process.env.BLUEPULSE_ISOLATED_TESTS !== "1" ||
    !process.env.BLUEPULSE_STAFF_FIXTURE
  )
    throw new Error("Requires isolated staff fixtures");
  return JSON.parse(readFileSync(process.env.BLUEPULSE_STAFF_FIXTURE, "utf8"));
}
async function login(page: Page, role: string) {
  const credentials = fixture().accounts[role];
  await page.goto("/login");
  await page.locator("[name=email]").fill(credentials.email);
  await page.locator("[name=password]").fill(credentials.password);
  await page.locator("button[type=submit]").click();
  await page.waitForURL(
    role.includes("staff")
      ? "**/staff/schedule"
      : role === "admin"
        ? "**/admin"
        : "**/",
  );
}
async function section(page: Page, label: string) {
  await page.getByRole("button", { name: "Открыть меню тренера" }).click();
  await page
    .getByRole("navigation", { name: "Разделы кабинета тренера" })
    .getByRole("link", { name: label, exact: true })
    .click();
}

test("staff: three sections, calendar, attendance, completion, profile, password rotation and logout", async ({
  page,
}) => {
  test.setTimeout(90000);
  const errors: string[] = [];
  page.on("pageerror", (error) => errors.push(error.message));
  page.on("console", (event) => {
    if (event.type() === "error") errors.push(event.text());
  });
  await login(page, "other_staff");
  await expect(
    page.getByRole("heading", { name: "Моё расписание", exact: true }),
  ).toBeVisible();
  await page.getByRole("button", { name: "Открыть меню тренера" }).click();
  const navigation = page.getByRole("navigation", {
    name: "Разделы кабинета тренера",
  });
  await expect(navigation.getByRole("link")).toHaveText([
    "Моё расписание",
    "Мой профиль",
    "Настройки",
  ]);
  await navigation
    .getByRole("link", { name: "Моё расписание", exact: true })
    .click();
  await expect(
    page
      .getByRole("region", { name: "Календарь расписания" })
      .getByRole("button"),
  ).toHaveCount(7);
  const calendar=page.getByRole('region',{name:'Календарь расписания'});
  const firstDay=await calendar.getByRole('button').first().getAttribute('aria-label');
  await calendar.getByRole('button').last().click();
  await expect(calendar.getByRole('button').last()).toHaveAttribute('aria-pressed','true');
  await page.getByRole('button',{name:'Следующая неделя',exact:true}).click();
  await expect(calendar.getByRole('button').first()).not.toHaveAttribute('aria-label',firstDay!);
  await page.getByRole('button',{name:'Предыдущая неделя',exact:true}).click();
  await expect(calendar.getByRole('button').first()).toHaveAttribute('aria-label',firstDay!);
  await page.getByRole("button", { name: "Сегодня", exact: true }).click();
  await expect(page.getByText("Занятий за выбранный период нет")).toBeVisible();
  await page
    .getByRole("button", { name: "Следующая неделя", exact: true })
    .click();
  await page.getByRole("button", { name: "Все даты", exact: true }).click();
  await expect(
    page.getByRole("button", { name: "Подробнее" }).first(),
  ).toBeVisible();
  await page.getByLabel("Статус", { exact: true }).click();
  await page.getByRole("option", { name: "Прошедшие", exact: true }).click();
  await page.getByRole("button", { name: "Подробнее" }).click();
  const dialog = page.getByRole("dialog");
  await expect(
    dialog.getByRole("button", { name: "Завершить занятие" }),
  ).toBeDisabled();
  await dialog.getByRole("button", { name: /^Действия:/ }).click();
  await page.getByRole("menuitem", { name: "Не явился", exact: true }).click();
  await expect(
    dialog.getByRole("button", { name: "Завершить занятие" }),
  ).toBeEnabled();
  await dialog.getByRole("button", { name: "Завершить занятие" }).click();
  await expect(dialog.getByText(/Завершено/)).toBeVisible();
  const summaryResponse=page.waitForResponse(r=>r.url().endsWith('/api/staff/me/schedule-summary')&&r.status()===200);
  await dialog.getByRole("button", { name: "Закрыть" }).click();
  const summary=await (await summaryResponse).json();
  await expect(page.getByText('Проведено за месяц',{exact:true}).locator('..').getByText(String(summary.completed_month),{exact:true})).toBeVisible();
  await section(page, "Мой профиль");
  await page.getByLabel("Имя аккаунта").fill("Тренер после изменения");
  await page.getByRole("button", { name: "Сохранить профиль" }).click();
  await expect(
    page.getByText("Профиль сохранён", { exact: true }),
  ).toBeVisible();
  await page.reload();
  await expect(page.getByLabel("Имя аккаунта")).toHaveValue(
    "Тренер после изменения",
  );
  await section(page, "Настройки");
  const oldToken = await page.evaluate(() =>
    sessionStorage.getItem("bluepulse_token"),
  );
  const password = fixture().accounts.other_staff.password;
  await page.getByLabel(/^Текущий пароль/).fill(password);
  await page.getByLabel(/^Новый пароль/).fill(password + "new");
  await page.getByLabel(/^Повторите пароль/).fill(password + "new");
  await page
    .getByRole("button", { name: "Изменить пароль", exact: true })
    .click();
  await expect(
    page.getByText("Пароль изменён. Другие сеансы завершены."),
  ).toBeVisible();
  const revoked = await page.request.get("/api/auth/me", {
    headers: { Authorization: `Bearer ${oldToken}` },
  });
  expect(revoked.status()).toBe(401);
  await page.setViewportSize({ width: 390, height: 844 });
  await section(page, "Моё расписание");
  await expect(
    page.getByRole("heading", { name: "Моё расписание", exact: true }),
  ).toBeVisible();
  expect(
    await page.evaluate(
      () => document.documentElement.scrollWidth <= window.innerWidth,
    ),
  ).toBe(true);
  await page.getByRole("button", { name: "Выйти", exact: true }).click();
  await page.waitForURL("**/login");
  expect(errors).toEqual([]);
});

test("guest and client cannot open staff or administrator pages", async ({
  page,
}) => {
  await page.goto("/staff/clients");
  await page.waitForURL("**/login");
  // Avoid the saved protected-page redirect from the previous navigation.
  await page.goto("/login");
  await login(page, "client");
  await page.goto("/staff/clients");
  await page.waitForURL("**/");
  await page.goto("/admin/users");
  await page.waitForURL("**/");
});

test("admin service details, activation and guarded delete are functional", async ({
  page,
}) => {
  await login(page, "admin");
  await page.goto("/admin/services");
  // The fixture's linked service must never be physically deleted.
  const row = page
    .getByText(fixture().service_name, { exact: true })
    .locator("..")
    .locator("..");
  await row.getByRole("button", { name: /^Действия:/ }).click();
  await page
    .getByRole("menuitem", { name: "Редактировать описание", exact: true })
    .click();
  const dialog = page.getByRole("dialog");
  await dialog
    .getByLabel("Описание услуги", { exact: true })
    .fill("Описание сохранено через Playwright");
  await dialog.getByRole("button", { name: "Сохранить описание" }).click();
  await expect(dialog).not.toBeVisible();
  await expect(
    row.getByText("Описание сохранено через Playwright", { exact: true }),
  ).toBeVisible();
  await row.getByRole("button", { name: /^Действия:/ }).click();
  const conflict = page.waitForResponse(r=>r.url().endsWith(`/api/admin/services/${fixture().service_id}/status`)&&r.status()===409);
  await page.getByRole("menuitem", { name: "Отключить", exact: true }).click();
  await conflict;
  await expect(row.getByRole('alert')).toContainText('опубликованные занятия');
  // Activation remains available for an unused service; published obligations block disable.
  const headers={Authorization:`Bearer ${await page.evaluate(()=>sessionStorage.getItem('bluepulse_token'))}`};
  const suffix=Date.now();
  const unused=await page.request.post('/api/admin/services',{headers,data:{code:`toggle_${suffix}`,name:`Toggle ${suffix}`,booking_type:'group',duration_minutes:60,requires_staff:false,price:100,currency_code:'RUB'}});
  expect(unused.status()).toBe(201);
  const unusedService=await unused.json();
  await page.reload();
  const toggleRow=page.getByText(`Toggle ${suffix}`,{exact:true}).locator('..').locator('..');
  await toggleRow.getByRole('button',{name:/^Действия:/}).click();
  const disabled=page.waitForResponse(r=>r.url().endsWith(`/api/admin/services/${unusedService.id}/status`)&&r.status()===200);
  await page.getByRole('menuitem',{name:'Отключить',exact:true}).click();
  await disabled;
  await toggleRow.getByRole('button',{name:/^Действия:/}).click();
  await expect(
    page.getByRole("menuitem", { name: "Включить", exact: true }),
  ).toBeEnabled();
  const enabled=page.waitForResponse(r=>r.url().endsWith(`/api/admin/services/${unusedService.id}/status`)&&r.status()===200);
  await page.getByRole("menuitem", { name: "Включить", exact: true }).click();
  await enabled;
  await row.getByRole("button", { name: /^Действия:/ }).click();
  await page.getByRole("menuitem", { name: "Удалить", exact: true }).click();
  await page.getByRole("button", { name: "Подтвердить удаление" }).click();
  await expect(page.getByRole("dialog").getByRole("alert")).toBeVisible();
  await page
    .getByRole("dialog")
    .getByRole("button", { name: "Отмена", exact: true })
    .click();
});

for (const [width, height] of [
  [390, 844],
  [768, 1024],
  [1366, 768],
  [1920, 1080],
]) {
  test(`staff: retained sections and redirects render without overflow or console errors at ${width}px`, async ({
    page,
  }) => {
    test.setTimeout(60000);
    const errors: string[] = [];
    page.on("pageerror", (e) => errors.push(e.message));
    page.on("console", (e) => {
      if (e.type() === "error") errors.push(e.text());
    });
    await page.setViewportSize({ width, height });
    await login(page, "staff");
    for (const route of [
      "/schedule",
      "/profile",
      "/settings",
      "",
      "/lessons",
      "/clients",
      "/statistics",
    ]) {
      await page.goto("/staff" + route);
      await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
      if (["", "/lessons", "/clients", "/statistics"].includes(route))
        await expect(page).toHaveURL(/\/staff\/schedule$/);
      await expect(page.getByLabel("Загрузка данных")).toHaveCount(0);
      expect(
        await page.evaluate(
          () => document.documentElement.scrollWidth <= innerWidth,
        ),
      ).toBe(true);
      if (process.env.BLUEPULSE_SCREENSHOTS) {
        await page.screenshot({
          path: `${process.env.BLUEPULSE_SCREENSHOTS}/staff-${width}-${route.slice(1) || "redirect"}.png`,
          fullPage: true,
        });
      }
    }
    expect(errors).toEqual([]);
  });
}

test("admin can delete unused services, rooms and staff through confirmation dialogs", async ({
  page,
}) => {
  await login(page, "admin");
  const token = await page.evaluate(() =>
    sessionStorage.getItem("bluepulse_token"),
  );
  const headers = { Authorization: `Bearer ${token}` };
  const suffix = Date.now();
  for (const resource of ["services", "rooms", "staff"] as const) {
    const name = `Unused ${resource} ${suffix}`;
    const body =
      resource === "services"
        ? {
            code: `unused_${suffix}`,
            name,
            booking_type: "group",
            duration_minutes: 60,
            requires_staff: false,
            price: 0,
            currency_code: "RUB",
          }
        : resource === "rooms"
          ? { name, max_capacity: 2 }
          : { display_name: name, position: "Trainer" };
    const created = await page.request.post(`/api/admin/${resource}`, {
      headers,
      data: body,
    });
    expect(created.status()).toBe(201);
    const id = (await created.json()).id;
    await page.goto(`/admin/${resource}`);
    const button = page.getByRole("button", {
      name: `Действия: ${name}`,
      exact: true,
    });
    await button.click();
    await page.getByRole("menuitem", { name: "Удалить", exact: true }).click();
    const response = page.waitForResponse(
      (r) =>
        r.url().endsWith(`/api/admin/${resource}/${id}`) &&
        r.request().method() === "DELETE",
    );
    await page.getByRole("button", { name: "Подтвердить удаление" }).click();
    expect((await response).status()).toBe(204);
    await expect(button).toHaveCount(0);
    const list = await page.request.get(`/api/admin/${resource}`, { headers });
    expect(
      (await list.json()).some((row: { id: number }) => row.id === id),
    ).toBe(false);
  }
});
