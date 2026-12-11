import { expect, test } from "@playwright/test";

const desktop = { width: 1920, height: 1080 };

async function waitForShell(page) {
  await page.addInitScript(() => window.sessionStorage.setItem("spoortracker-guest-mode", "1"));
  await page.setViewportSize(desktop);
  await page.goto("/", { waitUntil: "domcontentloaded" });
  await page.locator("#main-content").waitFor({ state: "visible", timeout: 20_000 });
  await expect(page.locator("body")).toContainText("SpoorTracker");
}

test("RC shell keeps header and sidebar fixed while main content scrolls", async ({ page }) => {
  await waitForShell(page);
  const before = await page.evaluate(() => ({
    bodyOverflow: window.getComputedStyle(document.body).overflow,
    rootHeight: window.getComputedStyle(document.getElementById("root")!).height,
    mainTop: document.getElementById("main-content")!.getBoundingClientRect().top,
    sidebarBottom: document.querySelector("aside")!.getBoundingClientRect().bottom,
    viewport: window.innerHeight,
  }));
  await page.locator("#main-content").evaluate((node) => { node.scrollTop = node.scrollHeight; });
  await page.waitForTimeout(250);
  const after = await page.evaluate(() => ({
    windowScrollY: window.scrollY,
    mainTop: document.getElementById("main-content")!.getBoundingClientRect().top,
    sidebarBottom: document.querySelector("aside")!.getBoundingClientRect().bottom,
    viewport: window.innerHeight,
  }));
  expect(before.bodyOverflow).toBe("hidden");
  expect(before.rootHeight).not.toBe("0px");
  expect(after.windowScrollY).toBe(0);
  expect(Math.abs(after.mainTop - before.mainTop)).toBeLessThan(2);
  expect(Math.abs(after.sidebarBottom - before.viewport)).toBeLessThanOrEqual(2);
});

test("RC dashboard prioritizes user-facing indicators and a real refresh timestamp", async ({ page }) => {
  await waitForShell(page);
  const summary = page.locator("[data-dashboard-summary]");
  await expect(summary).toBeVisible();
  await expect(summary.locator(".stitch-metric-card")).toHaveCount(4);
  await expect(summary).toContainText("Punctualiteit");
  await expect(page.locator("#main-content")).not.toContainText(/Verouderde liveposities|Diagnostische registry-items|Bronstatus/);
  await expect(page.locator(".stitch-update-pill")).not.toContainText("zojuist");
  await expect(page.locator(".stitch-update-pill strong")).toHaveText(/\d{2}:\d{2}:\d{2}|Laden|Vernieuwen/);
});

test("dashboard distinguishes missing observations and opens the selected disruption", async ({ page }) => {
  await page.addInitScript(() => window.sessionStorage.setItem("spoortracker-guest-mode", "1"));
  await page.route("**/api/map/live?**", route => route.fulfill({ json: { trains: [], visible_train_count: 0 } }));
  await page.route("**/api/disturbances?**", route => route.fulfill({
    json: { disturbances: [], meta: { provenance: { quality: "unavailable" } } },
  }));
  await page.goto("/");
  const disruptionPanel = page.locator(".stitch-disruption-panel");
  await expect(disruptionPanel).toContainText("Storingen niet beschikbaar");
  const summary = page.locator("[data-dashboard-summary]");
  await expect(summary.locator("article").filter({ hasText: "Actuele storingen" }).locator("strong")).toHaveText("—");
  await expect(summary.locator("article").filter({ hasText: "Gem. vertraging" }).locator("strong")).toHaveText("—");
  await expect(disruptionPanel).not.toContainText("Geen actieve storingen");

  await page.route("**/api/disturbances?**", route => route.fulfill({
    json: { disturbances: [{ id: "abc/12", title: "Onderbreking tussen Gent en Brugge", active: true }] },
  }));
  await page.getByRole("button", { name: "Overzicht vernieuwen" }).click();
  await disruptionPanel.getByRole("button", { name: /Onderbreking tussen Gent en Brugge/ }).click();
  await expect(page).toHaveURL(/disruptions\?alert=abc%2F12/);
  await expect(page.locator(".spoor-disruption-detail-wrap")).toContainText("Onderbreking tussen Gent en Brugge");
});

test("dashboard excludes unknown delays and shows the age of an offline snapshot", async ({ page }) => {
  await page.addInitScript(() => window.sessionStorage.setItem("spoortracker-guest-mode", "1"));
  const trains = [
    { id: "BE.NMBS.IC111", lat: 50.85, lon: 4.35 },
    { id: "BE.NMBS.IC222", lat: 50.86, lon: 4.36, delay_seconds: 600 },
  ];
  await page.route("**/api/map/live?**", route => route.fulfill({ json: { trains } }));
  await page.goto("/");
  const report = page.locator("[data-dashboard-summary]");
  await expect(report.locator("article").filter({ hasText: "Treinen nu" }).locator("strong")).toHaveText("2");
  await expect(report.locator("article").filter({ hasText: "Punctualiteit" })).toContainText("1 rit gemeten");
  await expect(report.locator("article").filter({ hasText: "Gem. vertraging" }).locator("strong")).toHaveText("10 min");

  await page.route("**/api/map/live?**", route => route.fulfill({ json: {
    trains, stats: { stale: true, last_updated: "2026-12-01T10:18:00+01:00" },
    meta: { provenance: { freshness: "stale", last_updated: "2026-12-01T10:18:00+01:00" } },
  } }));
  await page.getByRole("button", { name: "Overzicht vernieuwen" }).click();
  await expect(page.locator(".stitch-update-pill")).toContainText("Laatste bekende stand");
  await expect(page.locator(".stitch-update-pill strong")).toHaveText("10:18:00");
  await expect(report.locator("article").filter({ hasText: "Punctualiteit" }).locator("strong")).toHaveText("—");
});

test("RC desktop dashboard fits its operational workspace without vertical scrolling", async ({ page }) => {
  await waitForShell(page);
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto("/", { waitUntil: "domcontentloaded" });
  const metrics = await page.locator("#main-content").evaluate((main) => ({
    clientHeight: main.clientHeight,
    scrollHeight: main.scrollHeight,
  }));
  expect(metrics.scrollHeight - metrics.clientHeight).toBeLessThanOrEqual(2);
});

test("disruption details preserve selection on deep links and restore the trigger after Escape", async ({ page }) => {
  await page.route("**/api/disturbances?**", route => route.fulfill({ json: { disturbances: [
    { id: "active-test", title: "Teststoring nabij Gent", active: true },
    { id: "closed-test", title: "Afgesloten melding Brugge", active: false },
  ] } }));
  await page.goto("/disruptions?alert=closed-test");
  const details = page.getByRole("dialog", { name: "Storingsdetails" });
  await expect(details.getByText("Afgesloten melding Brugge", { exact: true })).toBeVisible({ timeout: 20_000 });
  await expect(details.getByRole("button", { name: "Sluiten" })).toBeFocused();
  await page.keyboard.press("Escape");
  await expect(details).toBeHidden();
  const active = page.getByRole("button", { name: /Teststoring nabij Gent/ });
  await active.press("Enter");
  await expect(details.getByText("Teststoring nabij Gent", { exact: true })).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(details).toBeHidden();
  await expect(active).toBeFocused();
});

test("RC ultrawide workspaces use the available canvas without technical dashboard clutter", async ({ page }) => {
  await waitForShell(page);
  await page.setViewportSize({ width: 3440, height: 1271 });
  await page.goto("/", { waitUntil: "domcontentloaded" });
  await page.locator(".stitch-map-panel").waitFor({ state: "visible", timeout: 20_000 });
  const metrics = await page.evaluate(() => {
    const main = document.getElementById("main-content")!;
    const content = document.querySelector<HTMLElement>(".stitch-dashboard-page .spoor-page-inner")!;
    const mainRect = main.getBoundingClientRect();
    const contentRect = content.getBoundingClientRect();
    return {
      contentRatio: contentRect.width / mainRect.width,
      verticalOverflow: main.scrollHeight - main.clientHeight,
      horizontalOverflow: document.documentElement.scrollWidth - document.documentElement.clientWidth,
    };
  });
  expect(metrics.contentRatio).toBeGreaterThan(0.9);
  expect(metrics.verticalOverflow).toBeLessThanOrEqual(2);
  expect(metrics.horizontalOverflow).toBeLessThanOrEqual(2);
  await expect(page.locator(".spoor-owner-mark").first()).toBeVisible();
});

test("RC ITWorx owner branding keeps the SpoorTracker app identity intact", async ({ page }) => {
  await waitForShell(page);
  await expect(page.locator('.spoor-owner-mark strong').filter({ hasText: 'ITWorx.tech' }).first()).toBeVisible();
  await expect(page.getByRole("link", { name: "SpoorTracker dashboard openen" })).toBeVisible();
});

test("RC ultrawide planner scales its search and results workspace", async ({ page }) => {
  await waitForShell(page);
  await page.setViewportSize({ width: 3440, height: 1271 });
  await page.goto("/planner", { waitUntil: "domcontentloaded" });
  await page.locator(".spoor-planner-search").waitFor({ state: "visible", timeout: 20_000 });
  const metrics = await page.evaluate(() => {
    const main = document.getElementById("main-content")!;
    const inner = document.querySelector<HTMLElement>(".spoor-planner-page .spoor-page-inner")!;
    const search = document.querySelector<HTMLElement>(".spoor-planner-search")!;
    return {
      innerRatio: inner.getBoundingClientRect().width / main.getBoundingClientRect().width,
      searchRatio: search.getBoundingClientRect().width / inner.getBoundingClientRect().width,
      horizontalOverflow: document.documentElement.scrollWidth - document.documentElement.clientWidth,
    };
  });
  expect(metrics.innerRatio).toBeGreaterThan(0.9);
  expect(metrics.searchRatio).toBeGreaterThan(0.98);
  expect(metrics.horizontalOverflow).toBeLessThanOrEqual(2);
});

test("RC settings tabs show one distinct panel and repeated navigation remains active", async ({ page }) => {
  await waitForShell(page);
  await page.goto("/settings", { waitUntil: "domcontentloaded" });
  const nav = page.getByRole("tablist", { name: "Instellingensecties" });
  const links = nav.getByRole("tab");
  await expect(links).toHaveCount(2);
  await expect(links.first()).toHaveAttribute("href", "#settings-appearance");
  await expect(page.locator("#settings-appearance")).toBeVisible();
  await expect(page.locator("#settings-profile")).toHaveCount(0);
  const account = nav.getByRole("tab", { name: "Account en persoonlijke functies" });
  await account.click();
  await expect(page).toHaveURL(/#settings-profile$/);
  await expect(account).toHaveAttribute("aria-selected", "true");
  await expect(page.locator("#settings-profile")).toBeVisible();
  await expect(page.locator("#settings-appearance")).toHaveCount(0);
  await account.click();
  await expect(account).toHaveAttribute("aria-selected", "true");
});

test("RC disruptions map fills the available workspace and remains centered on Belgium", async ({ page }) => {
  await page.setViewportSize(desktop);
  await page.goto("/disruptions", { waitUntil: "domcontentloaded" });
  await page.locator("#main-content").waitFor({ state: "visible", timeout: 20_000 });
  const mapShell = page.locator(".spoor-disruption-shell");
  await expect(mapShell).toBeVisible();
  const metrics = await mapShell.evaluate((node) => {
    const rect = node.getBoundingClientRect();
    return { height: rect.height, top: rect.top, bottom: rect.bottom, viewport: window.innerHeight };
  });
  expect(metrics.height).toBeGreaterThan(480);
  expect(metrics.height).toBeGreaterThanOrEqual(metrics.viewport - 70);
  expect(metrics.bottom).toBeLessThanOrEqual(metrics.viewport + 2);
  await expect(page.locator("body")).toContainText(/Storingen|Netwerkmeldingen/);
  const firstDisruption = page.locator(".spoor-disruption-card").first();
  if (await firstDisruption.count()) {
    await firstDisruption.click();
    const detail = page.locator(".spoor-disruption-detail-wrap");
    await expect(detail).toBeVisible();
    const detailMetrics = await detail.evaluate((node) => {
      const rect = node.getBoundingClientRect();
      return { height: rect.height, top: rect.top, bottom: rect.bottom };
    });
    expect(Math.abs(detailMetrics.top - metrics.top)).toBeLessThanOrEqual(2);
    expect(Math.abs(detailMetrics.height - metrics.height)).toBeLessThanOrEqual(2);
    expect(detailMetrics.bottom).toBeLessThanOrEqual(metrics.viewport + 2);
  }
});

test("RC live map keeps its persistent rail and visible provider attribution in dark mode", async ({ page }) => {
  await waitForShell(page);
  await page.goto("/map", { waitUntil: "domcontentloaded" });
  const map = page.locator(".leaflet-container");
  const rail = page.locator(".spoor-map-filter-rail.is-persistent");
  await expect(map).toBeVisible({ timeout: 20_000 });
  await expect(rail).toBeVisible();
  await page.getByRole("button", { name: "Donker thema activeren" }).click();
  const tile = page.locator('.leaflet-tile').first();
  await expect(tile).toBeVisible({ timeout: 10_000 });
  await expect(tile).toHaveAttribute("src", /tile\.openstreetmap\.org/);
  await expect(tile).toHaveCSS("mix-blend-mode", "normal");
  await expect(page.locator('.leaflet-control-attribution')).toContainText("OpenStreetMap contributors");
});

test("RC mobile disruptions keep list, map and detail in the viewport", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto("/disruptions", { waitUntil: "domcontentloaded" });
  const list = page.locator(".spoor-disruption-list");
  const map = page.locator(".leaflet-container");
  await expect(list).toBeVisible({ timeout: 20_000 });
  await expect(map).toBeVisible({ timeout: 20_000 });
  const [listBounds, mapBounds] = await Promise.all([list.boundingBox(), map.boundingBox()]);
  expect(listBounds).not.toBeNull();
  expect(mapBounds).not.toBeNull();
  expect((mapBounds?.y ?? 0) + (mapBounds?.height ?? 0)).toBeLessThanOrEqual((listBounds?.y ?? 0) + 2);
  const firstDisruption = page.locator(".spoor-disruption-card").first();
  if (await firstDisruption.count()) {
    await firstDisruption.click();
    const detail = page.locator(".spoor-disruption-detail-wrap");
    await expect(detail).toBeVisible();
    const bounds = await detail.evaluate((node) => {
      const rect = node.getBoundingClientRect();
      return { top: rect.top, bottom: rect.bottom, viewport: window.innerHeight };
    });
    expect(bounds.top).toBeGreaterThanOrEqual(0);
    expect(bounds.bottom).toBeLessThan(bounds.viewport);
  }
  expect(await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)).toBe(0);
});

test("RC mobile sidebar meets the bottom navigation without a dead gap", async ({ page }) => {
  await page.addInitScript(() => window.sessionStorage.setItem("spoortracker-guest-mode", "1"));
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto("/", { waitUntil: "domcontentloaded" });
  const moreButton = page.locator(".spoor-mobile-bottom-nav button").last();
  await moreButton.click();
  const drawer = page.locator('#mobile-sidebar-drawer[data-mobile-sidebar-drawer="true"]');
  const bottomNav = page.locator(".spoor-mobile-bottom-nav");
  await expect(drawer).toBeVisible();
  const [drawerBounds, navBounds] = await Promise.all([drawer.boundingBox(), bottomNav.boundingBox()]);
  expect(drawerBounds).not.toBeNull();
  expect(navBounds).not.toBeNull();
  expect(Math.abs(((drawerBounds?.y ?? 0) + (drawerBounds?.height ?? 0)) - (navBounds?.y ?? 0))).toBeLessThanOrEqual(2);
});

test("RC train detail opens as compact sheet and focus mode closes it", async ({ page }) => {
  await page.setViewportSize(desktop);
  const id = "BE.NMBS.IC1832";
  const train = { id, service_id: id, shortname: "IC 1832", origin: "Gent-Sint-Pieters", destination: "Brussel-Centraal", train_type: "IC", status: "active" };
  await page.route("**/api/board/national?**", route => route.fulfill({ json: { departures: [train] } }));
  await page.route(`**/api/train/${id}`, route => route.fulfill({
    json: { ...train, train, availability: { route: true }, stops: [{ name: train.origin }, { name: train.destination }] },
  }));
  await page.goto("/board", { waitUntil: "domcontentloaded" });
  await page.locator("#main-content").waitFor({ state: "visible", timeout: 20_000 });
  const firstRow = page.locator("tbody tr").first();
  await expect(firstRow).toContainText("Brussel-Centraal");
  await firstRow.click();
  const dialog = page.getByRole("dialog");
  await expect(dialog).toBeVisible({ timeout: 10_000 });
  const width = await dialog.evaluate((node) => node.getBoundingClientRect().width);
  expect(width).toBeLessThanOrEqual(850);
  const showOnMap = page.getByRole("button", { name: /Toon op kaart/i });
  await showOnMap.first().click();
  await expect(page).toHaveURL(/mode=focus/);
  await expect(page).toHaveURL(/route=1/);
  await expect(page.getByRole("dialog")).toHaveCount(0);
});
