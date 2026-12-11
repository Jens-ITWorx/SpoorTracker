import { expect, test } from "@playwright/test";

const e2eAdminUsername = process.env.E2E_ADMIN_USERNAME ?? "spoortracker-e2e-admin";
const e2eAdminPassword = process.env.E2E_ADMIN_PASSWORD ?? "spoortracker-e2e-password";

const personalTrip = {
  trip_id: 7001,
  origin_name: "Gent-Sint-Pieters",
  destination_name: "Brussel-Centraal",
  trip_date: "2026-08-30",
  planned_departure: "08:14",
  planned_arrival: "08:52",
  vehicle_id: "BE.NMBS.IC1832",
  train_number: "1832",
  train_type: "IC",
  train_label: "IC 1832",
  status: "completed",
  status_label: "Voltooid",
  completeness: "complete",
  notes: "Deterministische E2E-rit voor het detailpaneel.",
  can_open_train_detail: true,
};

test("Personal opent het ritdetailpaneel en sluit terug naar de rittenlijst", async ({ page, request }) => {
  const loginResponse = await request.post("/api/auth/login", {
    data: { username: e2eAdminUsername, password: e2eAdminPassword },
  });
  expect(loginResponse.ok(), "Create an authenticated Personal-page session").toBeTruthy();
  const { cookies } = await request.storageState();
  await page.context().addCookies(cookies);

  await page.route("**/api/user/trips?**", async (route) => {
    const requestUrl = new URL(route.request().url());
    if (route.request().method() !== "GET" || requestUrl.pathname !== "/api/user/trips") {
      await route.fallback();
      return;
    }
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        data: [
          { ...personalTrip, delay_minutes: 3 },
          { ...personalTrip, trip_id: 7002, origin_name: "Dendermonde", actual_arrival: "08:52", delay_minutes: 0 },
          { ...personalTrip, trip_id: 7003, origin_name: "Aalst", status: "planned", status_label: "Gepland", delay_minutes: 0 },
          { ...personalTrip, trip_id: 7004, origin_name: "Eeklo", status: "cancelled", status_label: "Geannuleerd", delay_minutes: 0 },
          { ...personalTrip, trip_id: 7005, origin_name: "Oostende", delay_minutes: 0 },
        ],
        meta: { count: 93 },
      }),
    });
  });

  await page.route("**/api/train/BE.NMBS.IC1832", async (route) => {
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        train_type: "IC",
        shortname: "1832",
        origin: personalTrip.origin_name,
        destination: personalTrip.destination_name,
        availability: { live: true, route: true },
        train: {
          id: personalTrip.vehicle_id,
          trainNum: personalTrip.train_number,
          type: personalTrip.train_type,
          from: personalTrip.origin_name,
          to: personalTrip.destination_name,
          status: "active",
          delay_minutes: 4,
        },
        live: {
          status: "active",
          progress_pct: 50,
          current_stop: "Brussel-Zuid",
          next_stop: personalTrip.destination_name,
          delay_minutes: 4,
          total_stops: 3,
        },
        stops: [
          { name: personalTrip.origin_name, passed: true, delay_minutes: 1 },
          { name: "Brussel-Zuid", passed: true, delay_minutes: 4 },
          { name: personalTrip.destination_name, passed: false, delay_minutes: 4 },
        ],
      }),
    });
  });

  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto("/personal", { waitUntil: "domcontentloaded" });
  const tripButton = page.getByRole("button", {
    name: `Open treindetails voor ${personalTrip.origin_name} → ${personalTrip.destination_name}`,
    exact: true,
  });
  await expect(tripButton).toBeVisible({ timeout: 25_000 });
  await expect(page.getByText("93", { exact: true })).toBeVisible();
  await expect(page.getByText("50%", { exact: true })).toBeVisible();
  await expect(page.getByText("OP TIJD", { exact: true })).toHaveCount(1);
  await expect(page.getByText("Gepland", { exact: true })).toBeVisible();
  await expect(page.getByText("Geannuleerd", { exact: true })).toBeVisible();
  await tripButton.focus();
  await tripButton.press("Enter");

  const detailPanel = page.getByRole("dialog", { name: "Treindetails IC 1832" });
  await expect(detailPanel).toBeVisible();
  await expect(detailPanel.getByText("IC 1832", { exact: true })).toBeVisible();
  await expect(
    detailPanel.getByRole("heading", {
      name: `${personalTrip.origin_name} -> ${personalTrip.destination_name}`,
    }),
  ).toBeVisible();
  await expect(detailPanel.getByText("Brussel-Zuid", { exact: true }).first()).toBeVisible();
  await expect(detailPanel.getByText("+4m", { exact: true }).first()).toBeVisible();

  await detailPanel.getByRole("button", { name: "Sluit detailpaneel" }).click();
  await expect(detailPanel).toHaveCount(0);
  await expect(tripButton).toBeVisible();
  await page.getByRole("button", { name: "Bekijk alles" }).click();
  await expect(page).toHaveURL(/\/trips$/);
});

test("Personal biedt een herhaling wanneer persoonlijke gegevens tijdelijk ontbreken", async ({ page }) => {
  await page.route("**/api/auth/me", route => route.fulfill({
    json: { authenticated: true, is_admin: false, user: { id: 7001, username: "testreiziger" } },
  }));
  let restored = false;
  for (const endpoint of ["trips*", "favorites*"]) {
    await page.route(`**/api/user/${endpoint}`, route => {
      if (!restored) return route.fulfill({ status: 503, json: { detail: "Tijdelijk niet beschikbaar" } });
      return route.fulfill({ json: { data: [] } });
    });
  }
  await page.goto("/personal", { waitUntil: "domcontentloaded" });
  const alerts = page.locator("#main-content").getByRole("alert");
  await expect(alerts).toHaveCount(2, { timeout: 30_000 });
  await expect(page.getByText("Je persoonlijke werkruimte is klaar")).toHaveCount(0);
  await expect(page.getByRole("button", { name: "Plan je eerste rit" })).toHaveCount(0);
  restored = true;
  for (const name of ["Ritten konden niet worden geladen.", "Je favorieten"]) {
    await alerts.filter({ hasText: name }).getByRole("button", { name: "Opnieuw proberen" }).click();
  }
  await expect(alerts).toHaveCount(0);
  await expect(page.getByText("Je persoonlijke werkruimte is klaar")).toBeVisible();
  await expect(page.getByRole("button", { name: "Plan je eerste rit" })).toBeVisible();
});
