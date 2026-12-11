import { expect, test } from "@playwright/test";

test.beforeEach(async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.addInitScript(() => sessionStorage.setItem("spoortracker-guest-mode", "1"));
  await page.route("**/api/**", async (route) => {
    const path = new URL(route.request().url()).pathname;
    if (path === "/api/auth/me") {
      return route.fulfill({ json: { authenticated: true, username: "reiziger", role: "user" } });
    }
    if (path === "/api/stations-list" || path === "/api/station-search") {
      return route.fulfill({ json: { stations: [{ name: "Leuven" }, { name: "Gent-Sint-Pieters" }] } });
    }
    return route.fulfill({ json: {} });
  });
});

test("stationsbord wisselt met het toetsenbord zonder oude vertrekken onder de nieuwe stationstitel", async ({ page }) => {
  let releaseBoard!: () => void;
  const waiting = new Promise<void>((resolve) => { releaseBoard = resolve; });
  await page.route("**/api/liveboard?*", async (route) => {
    if (new URL(route.request().url()).searchParams.get("station") === "Gent-Sint-Pieters") {
      await waiting;
      return route.fulfill({ json: { departures: [] } });
    }
    return route.fulfill({ json: { departures: [{ id: "IC42", destination: "Hasselt", platform: "4", departure_time: "09:13" }] } });
  });
  await page.goto("/board?station=Leuven", { waitUntil: "domcontentloaded" });
  await expect(page.getByRole("button", { name: /Hasselt/ })).toBeVisible();
  const station = page.getByRole("combobox", { name: "Station kiezen" });
  await station.fill("Gent");
  await station.press("ArrowDown");
  await station.press("Enter");
  try {
    await expect(page).toHaveURL(/station=Gent-Sint-Pieters/);
    await expect(page.getByText("Vertrekbord wordt bijgewerkt...")).toBeVisible();
    await expect(page.getByRole("button", { name: /Hasselt/ })).toHaveCount(0);
  } finally {
    releaseBoard();
  }
  await expect(page.getByText("Geen vertrekken in dit venster")).toBeVisible();
  await page.goBack();
  await expect(station).toHaveValue("Leuven");
  await expect(page.getByRole("button", { name: /Hasselt/ })).toBeVisible();
});

test("planner bewaart de datum en modus van het getoonde resultaat na een formulierwijziging", async ({ page }) => {
  await page.route("**/api/connections?*", async (route) => {
    expect(new URL(route.request().url()).searchParams.get("travel_mode")).toBe("arrive");
    return route.fulfill({ json: { connections: [{
      from: "Leuven", to: "Gent-Sint-Pieters", departure_time: "09:00", arrival_time: "10:00",
      duration_min: 60, segments: [{ from: "Leuven", to: "Gent-Sint-Pieters", train_type: "IC", train_id: "IC42" }],
    }] } });
  });
  await page.goto("/planner?from=Leuven&to=Gent-Sint-Pieters", { waitUntil: "domcontentloaded" });
  await page.getByRole("button", { name: "Aankomst", exact: true }).click();
  const date = page.getByLabel("Reisdatum");
  await date.fill("2026-12-10");
  await page.getByRole("button", { name: "Zoek verbinding" }).click();
  const save = page.getByRole("button", { name: "Opslaan als rit" });
  await expect(save).toBeVisible();
  const firstResult = page.locator(".spoor-planner-result").first();
  await expect(firstResult.getByText("Volgens dienstregeling", { exact: true }).filter({ visible: true })).toHaveCount(1);
  await expect(firstResult.getByText("Op tijd", { exact: true })).toHaveCount(0);
  await expect.poll(async () => {
    const card = await firstResult.boundingBox();
    const nav = await page.locator(".spoor-mobile-bottom-nav").boundingBox();
    return !!card && !!nav && card.y + 100 < nav.y && card.y >= 0;
  }).toBe(true);
  const details = firstResult.locator("summary");
  await expect(details).toBeVisible();
  await expect(firstResult.getByText("Normale betrouwbaarheid")).toBeHidden();
  await details.click();
  await expect(firstResult.getByText("Normale betrouwbaarheid")).toBeVisible();
  await date.fill("2026-12-11");
  await page.getByRole("button", { name: "Vertrek", exact: true }).click();
  const saving = page.waitForRequest((request) => request.method() === "POST" && new URL(request.url()).pathname === "/api/user/trips");
  await save.click();
  expect((await saving).postDataJSON()).toMatchObject({ trip_date: "2026-12-10", planner_context: { travel_mode: "arrive", travel_date: "2026-12-10" } });
});

test("planner onderscheidt geen verbindingen en een onbereikbare bron", async ({ page }) => {
  let unavailable = false;
  await page.route("**/api/connections?*", (route) => route.fulfill({ json: {
    connections: [], meta: unavailable ? { upstream_status: "unavailable", upstream_error: "Bron tijdelijk offline" } : {},
  } }));
  await page.goto("/planner?from=Leuven&to=Gent-Sint-Pieters", { waitUntil: "domcontentloaded" });
  const search = page.getByRole("button", { name: "Zoek verbinding" });
  await search.click();
  await expect(page.getByRole("heading", { name: "Geen verbindingen gevonden" })).toBeVisible();
  unavailable = true;
  await search.click();
  await expect(page.getByRole("alert").filter({ hasText: "Bron tijdelijk offline" })).toBeVisible();
  await expect(page.getByRole("region", { name: "Zoekresultaten" })).toBeFocused();
  const error = await page.getByRole("alert").filter({ hasText: "Bron tijdelijk offline" }).boundingBox();
  const nav = await page.locator(".spoor-mobile-bottom-nav").boundingBox();
  expect(error!.y + error!.height).toBeLessThanOrEqual(nav!.y);
  await expect(page.getByRole("heading", { name: "Geen verbindingen gevonden" })).toHaveCount(0);
});

test("mobiele kaart houdt attributie zichtbaar en biedt afzonderlijke aanraakdoelen", async ({ page }) => {
  await page.goto("/map", { waitUntil: "domcontentloaded" });
  const attribution = page.locator(".leaflet-control-attribution");
  await expect(attribution).toBeVisible();
  const bounds = await attribution.boundingBox();
  const nav = await page.locator(".spoor-mobile-bottom-nav").boundingBox();
  expect(bounds!.y + bounds!.height).toBeLessThanOrEqual(nav!.y + 1);
  for (const name of ["Lagen en filters", "Zoom in", "Zoom uit", "Centreer Belgie"]) {
    const target = await page.getByRole("button", { name, exact: true }).boundingBox();
    expect(target!.width).toBeGreaterThanOrEqual(44);
    expect(target!.height).toBeGreaterThanOrEqual(44);
  }
});

test("ontbrekend stationsbord geeft een herlaadbare bronfout", async ({ page }) => {
  await page.route("**/api/liveboard?*", (route) => route.fulfill({ contentType: "application/json", body: "null" }));
  await page.goto("/board?station=Leuven", { waitUntil: "domcontentloaded" });
  await expect(page.getByText("Vertrekbord kon niet worden geladen.")).toBeVisible();
  await expect(page.getByText("Geen vertrekken in dit venster")).toHaveCount(0);
});

test("stationszoeker kan het lokale register gebruiken wanneer de zoekbron faalt", async ({ page }) => {
  await page.route("**/api/station-search?*", (route) => route.fulfill({ status: 400, json: { detail: "Geen zoekbron" } }));
  await page.goto("/stations", { waitUntil: "domcontentloaded" });
  await page.getByLabel("Zoek station, stad of halte").fill("Gent");
  await expect(page.getByRole("button", { name: "Gent-Sint-Pieters" })).toBeVisible();
  await expect(page.getByText("Uit de stationslijst")).toBeVisible();
  await expect(page.getByText("Live bijgewerkt", { exact: true })).toHaveCount(0);
});

test("station opent met het vertrekbord en laadt stationsinformatie pas op verzoek", async ({ page }) => {
  const tabs: string[] = [];
  await page.route("**/api/station-page?*", (route) => {
    const tab = new URL(route.request().url()).searchParams.get("tab")!;
    tabs.push(tab);
    return route.fulfill({ json: {
      station: { name: "Leuven" },
      boards: { departures: [{ id: "IC42", destination: "Hasselt", departure_time: "09:00" }] },
      meta: { history_status: "deferred" },
      facilities: tab === "info" ? { address: { city: "Leuven", street: "Martelarenplein" } } : {},
    } });
  });
  await page.goto("/stations", { waitUntil: "domcontentloaded" });
  await page.getByRole("button", { name: "Leuven", exact: true }).click();
  const dialog = page.getByRole("dialog");
  await expect(dialog.getByText("Hasselt", { exact: true })).toBeVisible();
  await dialog.getByRole("button", { name: /Live treinen/ }).click();
  expect(tabs).toEqual(["board"]);
  await dialog.getByRole("button", { name: "Info", exact: true }).click();
  await expect(dialog.getByText(/Martelarenplein/)).toBeVisible();
  expect(tabs).toEqual(["board", "info"]);
  await dialog.getByRole("button", { name: "Toon stationhistoriek" }).click();
  await expect.poll(() => tabs).toEqual(["board", "info", "overview"]);
  await dialog.getByRole("button", { name: /Vertrek & passages/ }).click();
  await expect(dialog.getByText("Hasselt", { exact: true })).toBeVisible();
});

test("minimale overstaptijd sluit krappe verbindingen uit en laat rechtstreekse ritten staan", async ({ page }) => {
  await page.route("**/api/connections?*", (route) => route.fulfill({ json: { connections: [
    { id: "direct", departure_time: "10:00", arrival_time: "11:00", changes: 0 },
    { id: "tight", departure_time: "10:10", arrival_time: "11:10", changes: 1,
      segments: [{ train_type: "IC", transfer_score: { wait_min: 4 } }, { train_type: "L" }] },
    { id: "roomy", departure_time: "10:20", arrival_time: "11:20", changes: 1,
      segments: [{ train_type: "IC", transfer_score: { wait_min: 12 } }, { train_type: "L" }] },
  ] } }));
  await page.goto("/planner?from=Leuven&to=Gent-Sint-Pieters", { waitUntil: "domcontentloaded" });
  await page.getByRole("button", { name: "Reisvoorkeuren" }).click();
  await page.getByRole("spinbutton", { name: "Minimale overstaptijd" }).fill("10");
  await page.getByRole("button", { name: "Toepassen" }).click();
  await page.getByRole("button", { name: "Zoek verbinding" }).click();
  const results = page.locator(".spoor-planner-result");
  await expect(results).toHaveCount(2);
  await expect(results.filter({ hasText: "10:00" })).toBeVisible();
  await expect(results.filter({ hasText: "10:20" })).toBeVisible();
});
