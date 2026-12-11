import { test, expect, type Page } from "@playwright/test";
import { readFileSync } from "node:fs";

async function admin(page: Page) {
  if (
    process.env.BLUEPULSE_ISOLATED_TESTS !== "1" ||
    !process.env.BLUEPULSE_STAFF_FIXTURE
  )
    throw new Error("Requires isolated fixtures");
  const credentials = JSON.parse(
    readFileSync(process.env.BLUEPULSE_STAFF_FIXTURE, "utf8"),
  ).accounts.admin;
  await page.goto("/login");
  await page.locator("[name=email]").fill(credentials.email);
  await page.locator("[name=password]").fill(credentials.password);
  await page.locator("[type=submit]").click();
  await page.waitForURL("**/admin");
  return {
    Authorization: `Bearer ${await page.evaluate(() => sessionStorage.getItem("bluepulse_token"))}`,
  };
}

test("action menus preserve room/staff/session editing, cancellation, disabled state and keyboard focus", async ({
  page,
}) => {
  test.setTimeout(90000);
  const headers = await admin(page);
  const suffix = Date.now();
  const roomName = `Menu room ${suffix}`;
  const room = await (
    await page.request.post("/api/admin/rooms", {
      headers,
      data: { name: roomName, max_capacity: 5 },
    })
  ).json();
  await page.goto("/admin/rooms");
  let trigger = page.getByRole("button", {
    name: `Действия: ${roomName}`,
    exact: true,
  });
  await trigger.focus();
  await trigger.press("Enter");
  await expect(
    page.getByRole("menuitem", { name: "Изменить", exact: true }),
  ).toBeFocused();
  await page.keyboard.press("ArrowDown");
  await expect(
    page.getByRole("menuitem", { name: "Удалить", exact: true }),
  ).toBeFocused();
  await expect(page.getByRole("menu").getByRole("separator")).toHaveCount(1);
  await page.keyboard.press("Escape");
  await expect(page.getByRole("menu")).toHaveCount(0);
  await expect(trigger).toBeFocused();
  await trigger.press("Enter");
  await page.getByRole("menuitem", { name: "Изменить", exact: true }).click();
  let dialog = page.getByRole("dialog");
  await dialog
    .getByLabel("Название", { exact: true })
    .fill(roomName + " edited");
  await dialog.getByLabel("Вместимость (человек)", { exact: true }).fill("6");
  await dialog.getByRole("button", { name: "Сохранить", exact: true }).click();
  await expect(dialog).not.toBeVisible();
  let list = await (
    await page.request.get("/api/admin/rooms", { headers })
  ).json();
  expect(list.find((r: { id: number }) => r.id === room.id).max_capacity).toBe(
    6,
  );
  const staffName = `Menu employee ${suffix}`;
  const employee = await (
    await page.request.post("/api/admin/staff", {
      headers,
      data: { display_name: staffName, position: "Trainer" },
    })
  ).json();
  await page.goto("/admin/staff");
  await page
    .getByRole("button", { name: `Действия: ${staffName}`, exact: true })
    .click();
  await page.getByRole("menuitem", { name: "Настроить", exact: true }).click();
  dialog = page.getByRole("dialog");
  await dialog.getByLabel(/^Должность/).fill("Senior trainer");
  await dialog.getByRole("button", { name: "Сохранить", exact: true }).click();
  await expect(dialog).not.toBeVisible();
  list = await (await page.request.get("/api/admin/staff", { headers })).json();
  expect(list.find((s: { id: number }) => s.id === employee.id).position).toBe(
    "Senior trainer",
  );
  const serviceName = `Menu service ${suffix}`;
  const service = await (
    await page.request.post("/api/admin/services", {
      headers,
      data: {
        code: `menu_${suffix}`,
        name: serviceName,
        booking_type: "group",
        duration_minutes: 60,
        requires_staff: false,
        price: 100,
        currency_code: "RUB",
      },
    })
  ).json();
  const start = new Date(Date.now() + 35 * 86400000);
  const lesson = await (
    await page.request.post("/api/admin/sessions", {
      headers,
      data: {
        service_id: service.id,
        room_id: room.id,
        capacity: 2,
        status: "open",
        starts_at: start.toISOString(),
        ends_at: new Date(start.getTime() + 3600000).toISOString(),
      },
    })
  ).json();
  await page.goto("/admin/services");
  await page
    .getByRole("button", { name: `Действия: ${serviceName}`, exact: true })
    .click();
  await page.getByRole("menuitem", { name: "Изменить", exact: true }).click();
  dialog = page.getByRole("dialog");
  await dialog.getByLabel("Цена за сеанс").fill("125");
  await dialog.getByRole("button", { name: "Сохранить", exact: true }).click();
  await expect(dialog).not.toBeVisible();
  expect(
    Number(
      (
        await (
          await page.request.get("/api/admin/services", { headers })
        ).json()
      ).find((s: { id: number }) => s.id === service.id).price,
    ),
  ).toBe(125);
  await page.goto("/admin/sessions");
  trigger = page.getByRole("button", {
    name: new RegExp(`^Действия: ${serviceName},`),
  });
  await trigger.click();
  await page.getByRole("menuitem", { name: "Изменить", exact: true }).click();
  dialog = page.getByRole("dialog");
  await dialog.getByLabel("Вместимость", { exact: true }).fill("3");
  await dialog.getByRole("button", { name: "Сохранить", exact: true }).click();
  await expect(dialog).not.toBeVisible();
  await trigger.click();
  await page.getByRole("menuitem", { name: "Отменить", exact: true }).click();
  dialog = page.getByRole("dialog");
  await dialog
    .getByRole("button", { name: "Отменить сеанс", exact: true })
    .click();
  await expect(dialog).not.toBeVisible();
  list = await (
    await page.request.get("/api/admin/sessions", { headers })
  ).json();
  const saved = list.find((s: { id: number }) => s.id === lesson.id);
  expect(saved.capacity).toBe(3);
  expect(saved.status).toBe("cancelled");
  await trigger.click();
  await expect(
    page.getByRole("menuitem", { name: "Изменить", exact: true }),
  ).toBeDisabled();
  await expect(
    page.getByRole("menuitem", { name: "Отменить", exact: true }),
  ).toHaveCount(0);
  await page.keyboard.press("Escape");
});

for (const [width, height] of [
  [1920, 1080],
  [1366, 768],
  [768, 1024],
  [390, 844],
]) {
  test(`action menus remain inside viewport and work by keyboard at ${width}x${height}`, async ({
    page,
  }) => {
    test.setTimeout(60000);
    await page.setViewportSize({ width, height });
    await admin(page);
    const errors: string[] = [];
    page.on("pageerror", (e) => errors.push(e.message));
    page.on("console", (e) => {
      if (e.type() === "error") errors.push(e.text());
    });
    for (const route of [
      "/admin/services",
      "/admin/rooms",
      "/admin/staff",
      "/admin/sessions",
    ]) {
      await page.goto(route);
      const trigger = page.getByRole("button", { name: /^Действия:/ }).first();
      await trigger.click();
      const menu = page.getByRole("menu");
      await expect(menu).toBeVisible();
      await expect(menu.locator('..')).toHaveCSS('opacity','1');
      const bounds = await menu.boundingBox();
      expect(bounds).not.toBeNull();
      expect(bounds!.x).toBeGreaterThanOrEqual(0);
      expect(bounds!.x + bounds!.width).toBeLessThanOrEqual(width);
      expect(bounds!.y + bounds!.height).toBeLessThanOrEqual(height);
      expect(
        await page.evaluate(
          () => document.documentElement.scrollWidth <= innerWidth,
        ),
      ).toBe(true);
      if (process.env.BLUEPULSE_SCREENSHOTS)
        await page.screenshot({
          path: `${process.env.BLUEPULSE_SCREENSHOTS}/menu-${width}-${route.split("/").pop()}.png`,
          fullPage: false,
          animations: 'disabled',
        });
      await page.keyboard.press("Escape");
      await expect(menu).toHaveCount(0);
      await expect(trigger).toBeFocused();
    }
    expect(errors).toEqual([]);
  });
}
