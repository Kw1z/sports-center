import { test, expect, type Page } from "@playwright/test";
import { readFileSync } from "node:fs";

const fixtures = () => {
  if (
    process.env.BLUEPULSE_ISOLATED_TESTS !== "1" ||
    !process.env.BLUEPULSE_STAFF_FIXTURE
  )
    throw new Error("Requires isolated media fixtures");
  return JSON.parse(readFileSync(process.env.BLUEPULSE_STAFF_FIXTURE, "utf8"));
};
const uploadFile = () => {
  if (!process.env.BLUEPULSE_MEDIA_PNG)
    throw new Error("Set BLUEPULSE_MEDIA_PNG to a synthetic PNG fixture");
  return {
    name: "media.png",
    mimeType: "image/png",
    buffer: readFileSync(process.env.BLUEPULSE_MEDIA_PNG),
  };
};
async function login(page: Page, role: string) {
  const credentials = fixtures().accounts[role];
  await page.goto("/login");
  await page.locator("[name=email]").fill(credentials.email);
  await page.locator("[name=password]").fill(credentials.password);
  await page.locator("[type=submit]").click();
  await page.waitForURL(
    role === "admin"
      ? "**/admin"
      : role === "staff"
        ? "**/staff/schedule"
        : "**/",
  );
}
const assertLoaded = async (page: Page, alt: string) => {
  const image = page.getByRole("img", { name: alt, exact: true });
  await expect(image).toBeVisible();
  await expect
    .poll(() =>
      image.evaluate((element: HTMLImageElement) => element.naturalWidth),
    )
    .toBeGreaterThan(0);
};

test("media: create trainers and arbitrary service, preview, replace, delete and display inherited lesson images", async ({
  page,
}) => {
  test.setTimeout(120000);
  page.setDefaultTimeout(10000);
  const errors: string[] = [];
  page.on("pageerror", (e) => errors.push(e.message));
  page.on("console", (e) => {
    if (e.type() === "error") errors.push(e.text());
  });
  await login(page, "admin");
  const suffix = Date.now();
  const trainerNames = [];
  for (let index = 0; index < 3; index++) {
    await page.goto("/admin/staff");
    await page.getByRole("button", { name: /Добавить сотрудника/ }).click();
    const dialog = page.getByRole("dialog");
    const name = `Media UI trainer ${suffix} ${index}`;
    trainerNames.push(name);
    await dialog.getByLabel("Имя сотрудника").fill(name);
    await dialog.getByLabel(/^Должность/).fill("Trainer");
    await dialog
      .getByLabel("Уникальный код тренера")
      .fill(`media_ui_${suffix}_${index}`);
    await dialog.getByLabel("Направление", { exact: true }).fill("Fitness");
    await dialog.getByLabel("Специализация тренера").fill("Mobility");
    await dialog.getByLabel("Стаж работы (лет)").fill("3");
    await dialog.getByLabel("Описание тренера").fill("Public test trainer");
    if (index === 0)
      await dialog.locator("input[type=file]").setInputFiles(uploadFile());
    if (index === 1) {
      const transfer = await page.evaluateHandle(
        (bytes) => {
          const data = new DataTransfer();
          data.items.add(
            new File([new Uint8Array(bytes)], "dropped.png", {
              type: "image/png",
            }),
          );
          return data;
        },
        [...uploadFile().buffer],
      );
      await dialog
        .locator('div[aria-label="Фото нового тренера"]')
        .dispatchEvent("drop", { dataTransfer: transfer });
    }
    if (index < 2)
      await assertLoaded(page, "Предпросмотр: Фото нового тренера");
    await dialog
      .getByRole("button", { name: "Создать сотрудника", exact: true })
      .click();
    await expect(dialog).not.toBeVisible();
    await assertLoaded(page, `Тренер: ${name}`);
    if (index === 2)
      await expect(
        page.getByRole("img", { name: `Тренер: ${name}`, exact: true }),
      ).toHaveAttribute("src", "/images/media-placeholder.svg");
  }
  // Existing staff photo: add, replace, delete, re-add without creating a new staff record.
  const row = page
    .getByText(trainerNames[2], { exact: true })
    .locator("..")
    .locator("..");
  await row.getByRole("button", { name: /^Действия:/ }).click();
  await page.getByRole("menuitem", { name: "Настроить", exact: true }).click();
  let dialog = page.getByRole("dialog");
  for (let repeat = 0; repeat < 2; repeat++) {
    await dialog.locator("input[type=file]").setInputFiles(uploadFile());
    await dialog
      .getByRole("button", { name: "Сохранить изображение", exact: true })
      .click();
    await expect(
      dialog.getByText("Изображение сохранено", { exact: true }),
    ).toBeVisible();
  }
  await dialog
    .getByRole("button", { name: "Удалить изображение", exact: true })
    .click();
  await expect(
    dialog.getByText("Изображение удалено", { exact: true }),
  ).toBeVisible();
  await dialog.locator("input[type=file]").setInputFiles(uploadFile());
  await dialog
    .getByRole("button", { name: "Сохранить изображение", exact: true })
    .click();
  await expect(
    dialog.getByText("Изображение сохранено", { exact: true }),
  ).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(dialog).not.toBeVisible();
  await page.goto("/trainers");
  for (const name of trainerNames) await assertLoaded(page, name);
  await page.goto("/admin/services");
  await page.getByRole("button", { name: /Добавить услугу/ }).click();
  dialog = page.getByRole("dialog");
  const serviceName = `Arbitrary cover ${suffix}`;
  await dialog.getByLabel("Название", { exact: true }).fill(serviceName);
  await dialog.getByLabel("Код (a-z, 0-9, _)").fill(`media_ui_${suffix}`);
  await dialog.getByLabel("Цена", { exact: true }).fill("100");
  await dialog.locator("input[type=file]").setInputFiles(uploadFile());
  await assertLoaded(page, "Предпросмотр: Изображение новой услуги");
  await dialog
    .getByRole("button", { name: "Создать услугу", exact: true })
    .click();
  await expect(dialog).not.toBeVisible();
  await page.goto("/catalog");
  await assertLoaded(page, serviceName);
  await page.goto("/admin/services");
  const serviceRow = page
    .getByText(serviceName, { exact: true })
    .locator("..")
    .locator("..");
  await serviceRow.getByRole("button", { name: /^Действия:/ }).click();
  await page
    .getByRole("menuitem", { name: "Изменить изображение", exact: true })
    .click();
  dialog = page.getByRole("dialog");
  await dialog.locator("input[type=file]").setInputFiles(uploadFile());
  await dialog
    .getByRole("button", { name: "Сохранить изображение", exact: true })
    .click();
  await expect(
    dialog.getByText("Изображение сохранено", { exact: true }),
  ).toBeVisible();
  await dialog
    .getByRole("button", { name: "Удалить изображение", exact: true })
    .click();
  await expect(
    dialog.getByText("Изображение удалено", { exact: true }),
  ).toBeVisible();
  await dialog.locator("input[type=file]").setInputFiles(uploadFile());
  await dialog
    .getByRole("button", { name: "Сохранить изображение", exact: true })
    .click();
  await expect(
    dialog.getByText("Изображение сохранено", { exact: true }),
  ).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(dialog).not.toBeVisible();
  // Create the lesson through the actual API, then verify both inherited images in public schedule.
  const token = await page.evaluate(() =>
    sessionStorage.getItem("bluepulse_token"),
  );
  const headers = { Authorization: `Bearer ${token}` };
  const staff = (
    await (await page.request.get("/api/admin/staff", { headers })).json()
  ).find((s: { display_name: string }) => s.display_name === trainerNames[0]);
  const service = (
    await (await page.request.get("/api/admin/services", { headers })).json()
  ).find((s: { name: string }) => s.name === serviceName);
  const room = await (
    await page.request.post("/api/admin/rooms", {
      headers,
      data: { name: `Media UI room ${suffix}`, max_capacity: 5 },
    })
  ).json();
  await page.request.post(`/api/admin/staff/${staff.id}/services`, {
    headers,
    data: { service_id: service.id },
  });
  const start = new Date(Date.now() + 3600000);
  const end = new Date(start.getTime() + 3600000);
  const lesson = await page.request.post("/api/admin/sessions", {
    headers,
    data: {
      service_id: service.id,
      staff_id: staff.id,
      room_id: room.id,
      capacity: 5,
      status: "open",
      starts_at: start.toISOString(),
      ends_at: end.toISOString(),
    },
  });
  expect(lesson.status()).toBe(201);
  await page.goto("/schedule");
  // The added lesson is one hour ahead, occasionally on the next club day.
  const day = start.toLocaleDateString("ru-RU", {
    timeZone: "Europe/Moscow",
    day: "numeric",
  });
  await page
    .getByRole("button", {
      name: new RegExp(`^(пн|вт|ср|чт|пт|сб|вс)\\s*${day}\\s`, "i"),
    })
    .click();
  await assertLoaded(page, `Услуга: ${serviceName}`);
  await assertLoaded(page, `Тренер: ${staff.display_name}`);
  const featured = (
    await (await page.request.get("/api/admin/services", { headers })).json()
  ).find((s: { code: string }) => s.code === "yoga");
  const updated = await page.request.post(
    `/api/admin/services/${featured.id}/image`,
    { headers, multipart: { photo: uploadFile() } },
  );
  expect(updated.status()).toBe(200);
  await page.goto("/");
  await expect(
    page.getByRole("img", { name: featured.name, exact: true }),
  ).toHaveAttribute("src", (await updated.json()).image_url);
  await assertLoaded(page, featured.name);
  await page.request.delete(`/api/admin/services/${featured.id}/image`, {
    headers,
  });
  await page.reload();
  await expect(
    page.getByRole("img", { name: featured.name, exact: true }),
  ).toHaveAttribute("src", "/images/media-placeholder.svg");
  expect(errors).toEqual([]);
});

for (const role of ["admin", "staff", "client"]) {
  test(`navigation: ${role} preserves authentication between site and own panel`, async ({
    page,
  }) => {
    await login(page, role);
    const before = await page.evaluate(() =>
      sessionStorage.getItem("bluepulse_token"),
    );
    expect(
      (
        await (
          await page.request.get("/api/auth/me", {
            headers: { Authorization: `Bearer ${before}` },
          })
        ).json()
      ).role,
    ).toBe(role);
    if (role !== "client") {
      if (role === "admin") {
        await page.locator("header button").first().click();
        await page.getByText("Перейти на сайт", { exact: true }).click();
      } else
        await page
          .getByRole("link", { name: "Перейти на сайт", exact: true })
          .click();
      await page.waitForURL("**/");
      await expect(
        page.getByRole("link", {
          name: role === "admin" ? "Кабинет тренера" : "Панель администратора",
          exact: true,
        }),
      ).toHaveCount(0);
      await page
        .getByRole("link", {
          name: role === "admin" ? "Панель администратора" : "Кабинет тренера",
          exact: true,
        })
        .click();
      await page.waitForURL(
        role === "admin" ? "**/admin" : "**/staff/schedule",
      );
      await page.reload();
      await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
    } else {
      await expect(
        page.getByRole("link", { name: "Панель администратора", exact: true }),
      ).toHaveCount(0);
      await expect(
        page.getByRole("link", { name: "Кабинет тренера", exact: true }),
      ).toHaveCount(0);
    }
    expect(
      await page.evaluate(() => sessionStorage.getItem("bluepulse_token")),
    ).toBe(before);
    expect(
      (
        await (
          await page.request.get("/api/auth/me", {
            headers: { Authorization: `Bearer ${before}` },
          })
        ).json()
      ).role,
    ).toBe(role);
    if (role === "staff") {
      const admin = fixtures().accounts.admin;
      const token = (
        await (
          await page.request.post("/api/auth/login", { data: admin })
        ).json()
      ).access_token;
      const uploaded = await page.request.post(
        `/api/admin/staff/${fixtures().staff_id}/photo`,
        {
          headers: { Authorization: `Bearer ${token}` },
          multipart: { photo: uploadFile() },
        },
      );
      expect(uploaded.status()).toBe(200);
      await page.goto("/staff/profile");
      await assertLoaded(page, (await uploaded.json()).display_name);
    }
  });
}

test("guest has no management links; uploader rejects unsupported file and fits mobile/tablet/desktop", async ({
  page,
}) => {
  await page.goto("/");
  await expect(
    page.getByRole("link", { name: "Панель администратора", exact: true }),
  ).toHaveCount(0);
  await expect(
    page.getByRole("link", { name: "Кабинет тренера", exact: true }),
  ).toHaveCount(0);
  await login(page, "admin");
  await page.goto("/admin/services");
  await page.getByRole("button", { name: /Добавить услугу/ }).click();
  const dialog = page.getByRole("dialog");
  await dialog.locator("input[type=file]").setInputFiles({
    name: "bad.svg",
    mimeType: "image/svg+xml",
    buffer: Buffer.from("<svg/>"),
  });
  await expect(dialog.getByRole("alert")).toHaveText(
    "Разрешены только JPG, PNG и WebP",
  );
  await dialog.locator("input[type=file]").setInputFiles(uploadFile());
  for (const width of [390, 768, 1366]) {
    await page.setViewportSize({ width, height: 900 });
    expect(
      await page.evaluate(
        () => document.documentElement.scrollWidth <= innerWidth,
      ),
    ).toBe(true);
    await assertLoaded(page, "Предпросмотр: Изображение новой услуги");
  }
});
