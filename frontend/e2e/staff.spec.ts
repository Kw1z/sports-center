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
    role.includes("staff") ? "**/staff" : role === "admin" ? "**/admin" : "**/",
  );
}
async function section(page: Page, label: string) {
  await page.getByRole("button", { name: "Открыть меню тренера" }).click();
  await page
    .getByRole("navigation", { name: "Разделы кабинета тренера" })
    .getByRole("link", { name: label, exact: true })
    .click();
}

test("staff: seven sections, attendance, completion, profile, password rotation and logout", async ({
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
    page.getByRole("heading", { name: "Обзор", exact: true }),
  ).toBeVisible();
  await section(page, "Расписание");
  await page.getByRole("button", { name: "Сегодня", exact: true }).click();
  await expect(page.getByText("Занятий за выбранный период нет")).toBeVisible();
  await page.getByRole("button", { name: "Неделя +", exact: true }).click();
  await page.getByRole("button", { name: "Все даты", exact: true }).click();
  await expect(
    page.getByRole("button", { name: "Подробнее" }).first(),
  ).toBeVisible();
  await section(page, "Занятия");
  await page.getByLabel("Статус", { exact: true }).click();
  await page.getByRole("option", { name: "Прошедшие", exact: true }).click();
  await page.getByRole("button", { name: "Подробнее" }).click();
  const dialog = page.getByRole("dialog");
  await expect(
    dialog.getByRole("button", { name: "Завершить занятие" }),
  ).toBeDisabled();
  await dialog.getByRole("button", { name: "Не явился", exact: true }).click();
  await expect(
    dialog.getByRole("button", { name: "Завершить занятие" }),
  ).toBeEnabled();
  await dialog.getByRole("button", { name: "Завершить занятие" }).click();
  await expect(dialog.getByText(/Завершено/)).toBeVisible();
  await dialog.getByRole("button", { name: "Закрыть" }).click();
  await section(page, "Клиенты");
  await page.getByLabel("Поиск клиента").fill("other_client");
  await page.getByRole("button", { name: "История занятий" }).click();
  await expect(page.getByRole("dialog").getByText(/Не явился/)).toBeVisible();
  await page
    .getByRole("dialog")
    .getByRole("button", { name: "Закрыть" })
    .click();
  await section(page, "Статистика");
  await expect(
    page.getByRole("heading", { name: "Статистика", exact: true }),
  ).toBeVisible();
  await expect(page.getByText("По услугам", { exact: true })).toBeVisible();
  await section(page, "Профиль");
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
  await section(page, "Обзор");
  await expect(
    page.getByRole("heading", { name: "Обзор", exact: true }),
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
  await row.getByRole("button", { name: "Описание", exact: true }).click();
  const dialog = page.getByRole("dialog");
  await dialog
    .getByLabel("Описание услуги", { exact: true })
    .fill("Описание сохранено через Playwright");
  await dialog.getByRole("button", { name: "Сохранить описание" }).click();
  await expect(dialog).not.toBeVisible();
  await expect(
    row.getByText("Описание сохранено через Playwright", { exact: true }),
  ).toBeVisible();
  await row.getByRole("button", { name: "Отключить", exact: true }).click();
  await expect(
    row.getByRole("button", { name: "Включить", exact: true }),
  ).toBeEnabled();
  await row.getByRole("button", { name: "Включить", exact: true }).click();
  await row
    .getByRole("button", {
      name: `Удалить ${fixture().service_name}`,
      exact: true,
    })
    .click();
  await page.getByRole("button", { name: "Подтвердить удаление" }).click();
  await expect(page.getByRole("dialog").getByRole("alert")).toBeVisible();
  await page
    .getByRole("dialog")
    .getByRole("button", { name: "Отмена", exact: true })
    .click();
});

for (const [width, height] of [[390, 844], [768, 1024], [1366, 768], [1920, 1080]]) {
  test(`staff: all sections render without overflow or console errors at ${width}px`, async ({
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
      "",
      "/schedule",
      "/lessons",
      "/clients",
      "/statistics",
      "/profile",
      "/settings",
    ]) {
      await page.goto("/staff" + route);
      await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
      await expect(page.getByLabel("Загрузка данных")).toHaveCount(0);
      expect(
        await page.evaluate(
          () => document.documentElement.scrollWidth <= innerWidth,
        ),
      ).toBe(true);
      if (process.env.BLUEPULSE_SCREENSHOTS) {
        await page.screenshot({
          path: `${process.env.BLUEPULSE_SCREENSHOTS}/staff-${width}-${route.slice(1) || "overview"}.png`,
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
      name: `Удалить ${name}`,
      exact: true,
    });
    await button.click();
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
