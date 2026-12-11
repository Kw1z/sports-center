import { test, expect } from "@playwright/test";
import { readFileSync } from "node:fs";
import { resolve } from "node:path";

test.beforeEach(() => {
  if (!process.env.BLUEPULSE_E2E_URL) throw new Error("Укажите URL изолированного BLUEPULSE_E2E_URL");
});

test("BP-001: calendar includes the current week and disables past days", async ({ page }) => {
  await page.goto("/schedule");
  await expect(page.getByText("Текущая неделя", { exact: true })).toBeVisible();
  const today = new Date();
  const buttons = page.getByRole("button", { name: /^(пн|вт|ср|чт|пт|сб|вс)\s*\d/i });
  await expect(buttons).toHaveCount(7);
  const todayIndex = (today.getDay() + 6) % 7;
  for (let i = 0; i < 7; i++) {
    if (i < todayIndex) await expect(buttons.nth(i)).toBeDisabled();
    else await expect(buttons.nth(i)).toBeEnabled();
  }
});

test("BP-016: login and registration fields are associated with labels", async ({ page }) => {
  await page.goto("/login");
  await expect(page.getByLabel("Электронная почта")).toBeVisible();
  await expect(page.getByLabel(/^Пароль/)).toBeVisible();
  await page.goto("/register");
  await expect(page.getByLabel("Электронная почта")).toBeVisible();
  await expect(page.getByRole("link", { name: "условиями использования" })).toHaveAttribute("href", "/terms");
});

test("BP-027: terms document is available before registration", async ({ page }) => {
  await page.goto("/terms");
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("Условия использования BluePulse");
  await expect(page.getByRole("link", { name: "Вернуться к регистрации" })).toHaveAttribute("href", "/register");
});

test("BP-019: empty price is rejected before creating a service", async ({ page }) => {
  if (process.env.BLUEPULSE_ISOLATED_TESTS !== "1") throw new Error("Укажите BLUEPULSE_ISOLATED_TESTS=1");
  const local = process.env.DEMO_ADMIN_PASSWORD ? "" : readFileSync(resolve("../backend/.env"), "utf8");
  const password = process.env.DEMO_ADMIN_PASSWORD ?? local.match(/^DEMO_ADMIN_PASSWORD=(.+)$/m)?.[1].trim().replace(/^['"]|['"]$/g, "");
  if (!password) throw new Error("Требуется локальный DEMO_ADMIN_PASSWORD");
  await page.goto("/login");
  await page.locator("[name=email]").fill("bluepulse.admin.test2026@example.com");
  await page.locator("[name=password]").fill(password);
  await page.locator("button[type=submit]").click();
  await page.waitForURL("**/admin");
  await page.goto("/admin/services");
  await page.getByRole("button", { name: /Добавить/ }).click();
  const dialog = page.getByRole("dialog");
  const code = `blank_price_${Date.now()}`;
  await dialog.getByLabel("Название", { exact: true }).fill("Проверка пустой цены");
  await dialog.getByLabel("Код (a-z, 0-9, _)").fill(code);
  await dialog.getByLabel("Цена", { exact: true }).fill("");
  await dialog.locator("button[type=submit]").click();
  await expect(dialog.getByRole("alert")).toHaveText(/Укажите цену услуги/);
  const found = await page.evaluate(async code => {
    const response = await fetch("/api/admin/services", { headers: { Authorization: `Bearer ${sessionStorage.getItem("bluepulse_token")}` } });
    return (await response.json()).some((service: {code: string}) => service.code === code);
  }, code);
  expect(found).toBe(false);
});
