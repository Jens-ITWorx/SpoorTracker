import fs from "node:fs/promises";
import path from "node:path";
import { expect, test, type APIRequestContext, type Locator, type Page, type TestInfo } from "@playwright/test";

type RouteSpec = {
  key: string;
  label: string;
  path: string;
  mobile: boolean;
  access?: "public" | "auth" | "admin";
  interactions?: Array<
    "mobile-menu"
    | "layers-panel"
    | "stations-search"
    | "station-detail"
    | "planner-focus"
    | "planner-preferences"
    | "board-detail"
    | "train-detail"
    | "train-focus"
  >;
};

type MonitorState = {
  consoleErrors: string[];
  consoleWarnings: string[];
  pageErrors: string[];
  apiFailures: string[];
  api500s: string[];
  optional404s: string[];
};

type RouteResult = {
  key: string;
  label: string;
  mode: "desktop" | "mobile";
  path: string;
  status: "PASS" | "FAIL";
  screenshotPath: string;
  consoleErrors: string[];
  consoleWarnings: string[];
  pageErrors: string[];
  apiFailures: string[];
  api500s: string[];
  optional404s: string[];
  overflow: {
    hasOverflow: boolean;
    scrollWidth: number;
    clientWidth: number;
    bodyScrollWidth: number;
  };
  notes: string[];
};

const trainDetailFixture = {
  id: "BE.NMBS.IC1832",
  label: "IC 1832",
  origin: "Gent-Sint-Pieters",
  destination: "Brussel-Centraal",
  delay: 4,
};

const routeSpecs: RouteSpec[] = [
  { key: "dashboard", label: "Dashboard", path: "/", mobile: true, interactions: ["mobile-menu"] },
  { key: "map", label: "LiveMap", path: "/map", mobile: true, interactions: ["layers-panel", "mobile-menu"] },
  { key: "stations", label: "Stations", path: "/stations", mobile: true, interactions: ["stations-search", "station-detail", "mobile-menu"] },
  { key: "board", label: "NationalBoard", path: "/board", mobile: false, interactions: ["board-detail"] },
  { key: "planner", label: "Planner", path: "/planner", mobile: true, interactions: ["planner-focus", "planner-preferences", "mobile-menu"] },
  { key: "disruptions", label: "Disruptions", path: "/disruptions", mobile: false },
  { key: "history", label: "History", path: "/history", mobile: false },
  { key: "reports", label: "Reports", path: "/reports", mobile: false, access: "auth" },
  { key: "personal", label: "Personal", path: "/personal", mobile: false, access: "auth" },
  { key: "trips", label: "Trips", path: "/trips", mobile: false, access: "auth" },
  { key: "datahub", label: "Datahub", path: "/gtfs", mobile: false, access: "admin" },
  { key: "admin", label: "Admin", path: "/admin", mobile: true, access: "admin" },
  { key: "data-quality", label: "DataQuality", path: "/admin#admin-realtime", mobile: true, access: "admin" },
  { key: "users", label: "Users", path: "/admin#admin-users", mobile: true, access: "admin" },
  { key: "audit-log", label: "AuditLog", path: "/admin#admin-logs", mobile: true, access: "admin" },
  { key: "settings", label: "Settings", path: "/settings", mobile: true, interactions: ["mobile-menu"] },
  { key: "search", label: "Search", path: "/search?q=gent", mobile: true },
  { key: "train-detail", label: "TrainDetail", path: `/trains/${trainDetailFixture.id}`, mobile: true, interactions: ["train-detail"] },
];

const e2eAdminUsername = process.env.E2E_ADMIN_USERNAME ?? "spoortracker-e2e-admin";
const e2eAdminPassword = process.env.E2E_ADMIN_PASSWORD ?? "spoortracker-e2e-password";
let authenticatedCookies: Awaited<ReturnType<APIRequestContext["storageState"]>>["cookies"] = [];

test.beforeAll(async ({ request }) => {
  const response = await request.post("/api/auth/login", {
    data: { username: e2eAdminUsername, password: e2eAdminPassword },
  });
  expect(response.ok(), "Create the shared authenticated E2E session").toBeTruthy();
  authenticatedCookies = (await request.storageState()).cookies;
});

const routeAccessibleFrom = async (page: Page, spec: RouteSpec) => {
  const actual = new URL(page.url());
  const expected = new URL(spec.path, "http://spoortracker.local");
  return actual.pathname === expected.pathname && (!expected.hash || actual.hash === expected.hash);
};

async function authenticateForRoute(page: Page, spec: RouteSpec) {
  if (!spec.access) {
    await page.addInitScript(() => window.sessionStorage.setItem("spoortracker-guest-mode", "1"));
    return;
  }
  expect(authenticatedCookies.length, `Shared E2E session for ${spec.label}`).toBeGreaterThan(0);
  await page.context().addCookies(authenticatedCookies);
}

const fatalTextPatterns = [
  /Cannot read properties/i,
  /undefined is not/i,
  /NetworkError/i,
  /Failed to fetch/i,
  /Er is iets misgegaan/i,
  /\[ErrorBoundary\]/i,
];

const desktopViewport = { width: 1366, height: 768 };
const mobileViewport = { width: 390, height: 844 };

function sanitizeFileName(value: string): string {
  return value.replace(/[^a-z0-9_-]+/gi, "-").replace(/-+/g, "-").replace(/^-|-$/g, "").toLowerCase();
}

function monitorPage(page: Page): MonitorState {
  const state: MonitorState = {
    consoleErrors: [],
    consoleWarnings: [],
    pageErrors: [],
    apiFailures: [],
    api500s: [],
    optional404s: [],
  };

  page.on("console", (message) => {
    const text = message.text();
    if (message.type() === "error") {
      state.consoleErrors.push(text);
      return;
    }
    if (message.type() === "warning" || message.type() === "warn") {
      state.consoleWarnings.push(text);
    }
  });

  page.on("pageerror", (error) => {
    state.pageErrors.push(error.message);
  });

  page.on("requestfailed", (request) => {
    if (request.url().includes("/api/")) {
      const errorText = request.failure()?.errorText ?? "requestfailed";
      if (errorText.includes("net::ERR_ABORTED")) {
        return;
      }
      state.apiFailures.push(`${request.method()} ${request.url()} :: ${errorText}`);
    }
  });

  page.on("response", (response) => {
    if (!response.url().includes("/api/")) {
      if (response.status() === 404) {
        state.optional404s.push(`${response.status()} ${response.url()}`);
      }
      return;
    }
    if (response.status() >= 500) {
      state.api500s.push(`${response.status()} ${response.url()}`);
    }
  });

  return state;
}

async function ensureShell(page: Page) {
  await page.locator("#main-content").waitFor({ state: "visible", timeout: 20_000 });
  await expect(page, "E2E target is not SpoorTracker. Check for another app already bound to the configured frontend port.").toHaveTitle(/SpoorTracker$/);
  await expect(page.locator("body"), "E2E target is not SpoorTracker. Check for another app already bound to the configured frontend port.").toContainText("SpoorTracker");
  await page.waitForTimeout(1_200);
}

async function assertHealthyBody(page: Page) {
  const body = page.locator("body");
  await expect(body).toBeVisible();
  const text = await body.innerText();
  expect(text.trim().length).toBeGreaterThan(20);
  for (const pattern of fatalTextPatterns) {
    expect(text).not.toMatch(pattern);
  }
}

async function checkOverflow(page: Page) {
  const metrics = await page.evaluate(() => {
    const doc = document.documentElement;
    const body = document.body;
    return {
      scrollWidth: doc.scrollWidth,
      clientWidth: doc.clientWidth,
      bodyScrollWidth: body ? body.scrollWidth : 0,
    };
  });

  const effectiveWidth = Math.max(metrics.scrollWidth, metrics.bodyScrollWidth);
  return {
    ...metrics,
    hasOverflow: effectiveWidth > metrics.clientWidth + 8,
  };
}

async function maybeClickFirst(locator: Locator, notes: string[], fallbackMessage: string) {
  const count = await locator.count();
  if (count === 0) {
    notes.push(fallbackMessage);
    return false;
  }
  await locator.nth(0).click();
  return true;
}

async function runInteractions(page: Page, spec: RouteSpec, notes: string[]) {
  for (const interaction of spec.interactions ?? []) {
    if (interaction === "train-detail") {
      const { label, origin, destination, delay } = trainDetailFixture;
      const detail = page.getByRole("dialog", { name: `Treindetails ${label}` });
      await expect(detail.getByText(label, { exact: true })).toBeVisible();
      await expect(detail.getByRole("heading", { name: `${origin} -> ${destination}` })).toBeVisible();
      await expect(detail.getByText(`+${delay}m`, { exact: true }).first()).toBeVisible();
    }

    if (interaction === "mobile-menu") {
      const button = page.getByRole("button", { name: "Menu openen" });
      if (await button.count()) {
        await button.click();
        await page.waitForTimeout(300);
        notes.push("Mobile menu opened successfully.");
      } else {
        notes.push("Mobile menu button not available on this viewport.");
      }
    }

    if (interaction === "layers-panel") {
      const button = page.getByRole("button", { name: "Lagen en filters" });
      if (await button.count()) {
        await button.click();
        await page.waitForTimeout(400);
        await expect(page.locator("body")).toContainText("Lagen & filters");
        await button.click();
        await page.waitForTimeout(300);
      } else {
        notes.push("Layers button not visible on the map page.");
      }
    }

    if (interaction === "stations-search") {
      const input = page.getByPlaceholder("Zoek station, stad of halte...");
      if (await input.count()) {
        await input.fill("bru");
        await page.waitForTimeout(900);
      } else {
        notes.push("Stations search input was not found.");
      }
    }

    if (interaction === "station-detail") {
      const stationButtons = page.locator("main button[title]");
      const clicked = await maybeClickFirst(stationButtons, notes, "No clickable station cards were available for detail-sheet smoke.");
      if (clicked) {
        await page.waitForTimeout(600);
        const closeButtons = page.getByRole("button", { name: "Sluit detailpaneel" });
        const closeCount = await closeButtons.count();
        if (closeCount > 0) {
          await closeButtons.nth(0).click();
          await page.waitForTimeout(300);
        } else {
          notes.push("Station card click did not reveal a closable detail sheet.");
        }
      }
    }

    if (interaction === "planner-focus") {
      const from = page.getByPlaceholder("Van waar vertrek je?");
      const to = page.getByPlaceholder("Waar ga je naartoe?");
      if (await from.count()) {
        await from.click();
        await page.waitForTimeout(200);
      } else {
        notes.push("Planner origin input was not found.");
      }
      if (await to.count()) {
        await to.click();
        await page.waitForTimeout(200);
      } else {
        notes.push("Planner destination input was not found.");
      }
    }

    if (interaction === "planner-preferences") {
      const button = page.getByRole("button", { name: /Reisvoorkeuren|Geavanceerd/i });
      if (await button.count()) {
        await button.first().click();
        await page.waitForTimeout(300);
        await expect(page.locator("body")).toContainText("Reisvoorkeuren");
        const close = page.getByRole("button", { name: /Annuleren|Sluiten/i });
        if (await close.count()) {
          await close.first().click();
          await page.waitForTimeout(250);
        }
      } else {
        notes.push("Planner preferences button was not found.");
      }
    }

    if (interaction === "train-focus") {
      const showOnMap = page.getByRole("button", { name: /Toon op kaart/i });
      if (await showOnMap.count()) {
        await showOnMap.first().click();
        await page.waitForTimeout(800);
        await expect(page).toHaveURL(/mode=focus/);
        await expect(page).toHaveURL(/route=1/);
        await expect(page.getByRole("dialog"), "focus mode must close the train detail panel").toHaveCount(0);
        const detailsPill = page.getByRole("button", { name: /Details/i });
        if (await detailsPill.count()) {
          notes.push("Train focus mode closed the panel and exposes a details shortcut.");
        } else {
          notes.push("Train focus mode closed the panel; no details shortcut was visible in this dataset.");
        }
      } else {
        notes.push("Show-on-map button was not available in this scenario.");
      }
    }

    if (interaction === "board-detail") {
      const rows = page.locator("tbody tr");
      const clicked = await maybeClickFirst(rows, notes, "No departure rows were available for board detail-sheet smoke.");
      if (clicked) {
        await page.waitForTimeout(900);
        const closeButtons = page.getByRole("button", { name: "Sluit detailpaneel" });
        const closeCount = await closeButtons.count();
        const showOnMap = page.getByRole("button", { name: /Toon op kaart/i });
        if (await showOnMap.count()) {
          await showOnMap.first().click();
          await page.waitForTimeout(600);
          await expect(page).toHaveURL(/mode=focus/);
          await expect(page).toHaveURL(/route=1/);
          await expect(page.getByRole("dialog"), "focus mode must not reopen or keep the train detail panel").toHaveCount(0);
          notes.push("Show-on-map focus mode closed the train details panel.");
        } else if (closeCount > 0) {
          await closeButtons.nth(0).click();
          await page.waitForTimeout(300);
        } else {
          const emptyState = page.getByText("Geen actieve ritinformatie gevonden");
          if (await emptyState.count()) {
            notes.push("Train detail sheet opened in empty-state mode.");
          } else {
            notes.push("Departure row click did not reveal a closable detail sheet.");
          }
        }
      }
    }
  }
}

async function writeRouteResult(testInfo: TestInfo, result: RouteResult) {
  const resultDir = path.join(process.cwd(), "test-results", "browser-smoke", "results");
  await fs.mkdir(resultDir, { recursive: true });
  const resultPath = path.join(resultDir, `${result.mode}-${sanitizeFileName(result.key)}.json`);
  await fs.writeFile(resultPath, `${JSON.stringify(result, null, 2)}\n`, "utf8");
  await testInfo.attach(`${result.mode}-${result.key}-result`, {
    body: JSON.stringify(result, null, 2),
    contentType: "application/json",
  });
}

async function exerciseRoute(page: Page, testInfo: TestInfo, spec: RouteSpec, mode: "desktop" | "mobile") {
  const viewport = mode === "desktop" ? desktopViewport : mobileViewport;
  await page.setViewportSize(viewport);

  const monitors = monitorPage(page);
  const notes: string[] = [];
  const screenshotDir = path.join(process.cwd(), "test-results", "browser-smoke", "screenshots", mode);
  const screenshotPath = path.join(screenshotDir, `${sanitizeFileName(spec.key)}.png`);
  let overflow = {
    hasOverflow: false,
    scrollWidth: 0,
    clientWidth: 0,
    bodyScrollWidth: 0,
  };
  let status: "PASS" | "FAIL" = "PASS";

  try {
    await authenticateForRoute(page, spec);
    if (spec.key === "train-detail") {
      const { id, label, origin, destination, delay } = trainDetailFixture;
      await page.route(`**/api/train/${id}`, async (route) => {
        await route.fulfill({
          json: {
            train_type: "IC",
            shortname: label,
            origin,
            destination,
            availability: { live: true, route: true },
            train: { id, type: "IC", status: "active", delay_minutes: delay },
            stops: [{ name: origin }, { name: destination }],
          },
        });
      });
    }
    await page.goto(spec.path, { waitUntil: "domcontentloaded" });
    await ensureShell(page);
    const accessible = await routeAccessibleFrom(page, spec);
    expect(accessible, `${spec.label} (${mode}) route access`).toBeTruthy();
    await assertHealthyBody(page);
    await runInteractions(page, spec, notes);
    overflow = await checkOverflow(page);
    const consoleErrors = spec.key === "admin"
      ? monitors.consoleErrors.filter((entry) => !entry.includes("401 (Unauthorized)"))
      : monitors.consoleErrors;
    expect(overflow.hasOverflow, `${spec.label} (${mode}) has horizontal overflow`).toBeFalsy();
    expect(consoleErrors, `${spec.label} (${mode}) console errors`).toEqual([]);
    expect(monitors.pageErrors, `${spec.label} (${mode}) page errors`).toEqual([]);
    expect(monitors.apiFailures, `${spec.label} (${mode}) request failures`).toEqual([]);
    expect(monitors.api500s, `${spec.label} (${mode}) API 500s`).toEqual([]);
  } catch (error) {
    status = "FAIL";
    throw error;
  } finally {
    await fs.mkdir(screenshotDir, { recursive: true });
    if (!page.isClosed()) {
      await page.screenshot({ path: screenshotPath, fullPage: true });
    }

    await writeRouteResult(testInfo, {
      key: spec.key,
      label: spec.label,
      mode,
      path: spec.path,
      status,
      screenshotPath,
      consoleErrors: monitors.consoleErrors,
      consoleWarnings: monitors.consoleWarnings,
      pageErrors: monitors.pageErrors,
      apiFailures: monitors.apiFailures,
      api500s: monitors.api500s,
      optional404s: monitors.optional404s,
      overflow,
      notes,
    });
  }
}

test.describe("browser smoke desktop", () => {
  for (const spec of routeSpecs) {
    test(`${spec.label} desktop smoke`, async ({ page }, testInfo) => {
      await exerciseRoute(page, testInfo, spec, "desktop");
    });
  }
});

test.describe("browser smoke mobile", () => {
  for (const spec of routeSpecs.filter((entry) => entry.mobile)) {
    test(`${spec.label} mobile smoke`, async ({ page }, testInfo) => {
      await exerciseRoute(page, testInfo, spec, "mobile");
    });
  }
});
