import { expect, test } from "@playwright/test";

test("a restricted settings link always opens an available tab", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto("/settings#settings-security");
  const profile = page.locator("#settings-tab-profile");
  await expect(profile).toHaveAttribute("aria-selected", "true", { timeout: 20_000 });
  await expect(page.getByRole("tabpanel")).toHaveAttribute("id", "settings-panel-profile");
  await profile.press("ArrowLeft");
  await expect(page).toHaveURL("/settings#settings-appearance");
  await expect(page.locator("#settings-tab-appearance")).toBeFocused();
  await expect(page.getByRole("tabpanel")).toHaveAttribute("id", "settings-panel-appearance");

  await page.route("**/api/auth/me", route => route.fulfill({
    json: { authenticated: true, username: "reiziger", role: "user" },
  }));
  await page.goto("/settings#settings-system");
  await page.reload();
  await expect(profile).toHaveAttribute("aria-selected", "true", { timeout: 20_000 });
  await expect(page.getByRole("tab")).toHaveCount(3);
});

test("account filters have accessible labels and timetable lookup accepts Enter", async ({ page }) => {
  const response = await page.request.post("/api/auth/login", {
    data: {
      username: process.env.E2E_ADMIN_USERNAME ?? "spoortracker-e2e-admin",
      password: process.env.E2E_ADMIN_PASSWORD ?? "spoortracker-e2e-password",
    },
  });
  expect(response.ok()).toBeTruthy();
  await page.goto("/trips", { waitUntil: "domcontentloaded" });
  await expect(page.locator("#main-content h1")).toHaveText("Mijn Ritten", { timeout: 20_000 });
  await expect(page.getByRole("textbox", { name: "Zoek rit..." })).toBeVisible();
  await expect(page.getByRole("combobox", { name: "Ritstatus" })).toBeVisible();
  await page.locator('nav a[href="/reports"]:visible').first().click();
  await expect(page.locator("#main-content h1")).toHaveText("Rapporten & Analytics", { timeout: 20_000 });
  await expect(page.getByLabel("Begindatum", { exact: true })).toBeVisible();
  await expect(page.getByLabel("Einddatum", { exact: true })).toBeVisible();
  await expect(page.getByRole("spinbutton", { name: "Aantal resultaten" })).toBeVisible();
  await page.goto("/gtfs", { waitUntil: "domcontentloaded" });
  await expect(page.locator("#main-content h1")).toHaveText("GTFS & Dienstregeling", { timeout: 20_000 });
  await page.route("**/api/gtfs/schedule/IC1234", route => route.fulfill({
    json: { stops: [{ stop_name: "Gent-Sint-Pieters", departure_time: "08:15" }] },
  }));
  const lookup = page.getByRole("textbox", { name: "Treinnummer", exact: true });
  await lookup.fill("IC1234");
  await lookup.press("Enter");
  await expect(page.getByText("Gent-Sint-Pieters", { exact: true })).toBeVisible();
  await page.locator('nav a[href="/admin"]:visible').first().click();
  const usersTab = page.getByRole("button", { name: "Gebruikers", exact: true });
  await expect(usersTab).toBeVisible({ timeout: 20_000 });
  await usersTab.click();
  await expect(page.getByLabel("Gebruikersnaam", { exact: true })).toBeVisible();
  await expect(page.getByLabel("Tijdelijk wachtwoord", { exact: true })).toBeVisible();
  await expect(page.getByRole("combobox", { name: "Rol", exact: true })).toBeVisible();
  await expect(page.getByLabel(/^Nieuw wachtwoord ·/).first()).toBeVisible({ timeout: 20_000 });
});
