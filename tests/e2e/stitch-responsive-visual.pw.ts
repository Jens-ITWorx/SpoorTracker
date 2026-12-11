import { expect, test, type Page } from "@playwright/test";

const viewports = [
  { name: "ultrawide", width: 3440, height: 1271 },
  { name: "desktop", width: 1440, height: 900 },
  { name: "laptop", width: 1280, height: 800 },
  { name: "compact", width: 1024, height: 768 },
  { name: "tablet", width: 768, height: 1024 },
  { name: "mobile", width: 390, height: 844 },
] as const;

async function shellMetrics(page: Page) {
  return page.evaluate(() => {
    const main = document.getElementById("main-content");
    const body = document.body;
    const root = document.documentElement;
    const active = document.querySelector<HTMLElement>('aside a[aria-current="page"], nav a[aria-current="page"]');
    return {
      overflow: Math.max(root.scrollWidth, body.scrollWidth) - root.clientWidth,
      mainVisible: Boolean(main && main.getBoundingClientRect().width > 0 && main.getBoundingClientRect().height > 0),
      activeVisible: Boolean(active && active.getBoundingClientRect().width >= 40 && active.getBoundingClientRect().height >= 32),
    };
  });
}

for (const viewport of viewports) {
  test(`Stitch shell is responsive at ${viewport.width}x${viewport.height}`, async ({ page }, testInfo) => {
    await page.addInitScript(() => window.sessionStorage.setItem("spoortracker-guest-mode", "1"));
    await page.setViewportSize({ width: viewport.width, height: viewport.height });
    await page.goto("/", { waitUntil: "domcontentloaded" });
    await page.locator("#main-content").waitFor({ state: "visible", timeout: 20_000 });
    await expect(page.locator("h1:visible").first()).toBeVisible();

    const light = await shellMetrics(page);
    expect(light.overflow).toBeLessThanOrEqual(2);
    expect(light.mainVisible).toBeTruthy();
    expect(light.activeVisible).toBeTruthy();
    await page.screenshot({ path: testInfo.outputPath(`${viewport.name}-light.png`), fullPage: true });

    await page.evaluate(() => document.documentElement.classList.add("dark"));
    await expect(page.locator("html")).toHaveClass(/dark/);
    const dark = await shellMetrics(page);
    expect(dark.overflow).toBeLessThanOrEqual(2);
    expect(dark.mainVisible).toBeTruthy();
    await page.screenshot({ path: testInfo.outputPath(`${viewport.name}-dark.png`), fullPage: true });
  });
}

test("dark login and planner signals retain their intended contrast", async ({ page }) => {
  await page.addInitScript(() => window.localStorage.setItem("theme", "dark"));
  await page.setViewportSize({ width: 768, height: 1024 });
  await page.goto("/login", { waitUntil: "domcontentloaded" });
  await expect(page.locator(".stitch-login__mobile-intro")).toBeVisible({ timeout: 20_000 });

  const mobileLogin = await page.evaluate(() => ({
    canvas: getComputedStyle(document.querySelector<HTMLElement>(".stitch-login__canvas")!).backgroundColor,
    fallback: getComputedStyle(document.querySelector<HTMLElement>(".stitch-login")!).backgroundColor,
    intro: getComputedStyle(document.querySelector<HTMLElement>(".stitch-login__mobile-intro")!).color,
  }));
  expect(mobileLogin.canvas).toBe("rgba(0, 0, 0, 0)");
  expect(mobileLogin.fallback).toBe("rgb(5, 15, 29)");
  expect(mobileLogin.intro).toBe("rgb(255, 255, 255)");

  await page.evaluate(() => window.sessionStorage.setItem("spoortracker-guest-mode", "1"));
  await page.setViewportSize({ width: 1280, height: 800 });
  await page.goto("/planner", { waitUntil: "domcontentloaded" });
  const promises = page.locator(".spoor-planner-header__promise span");
  await expect(promises).toHaveCount(2);
  const contrastRatios = await promises.evaluateAll((elements) => {
    const luminance = (value: string) => {
      const channels = (value.match(/[\d.]+/g) ?? []).slice(0, 3).map(Number);
      const linear = channels.map((channel) => {
        const normalized = channel / 255;
        return normalized <= 0.04045 ? normalized / 12.92 : ((normalized + 0.055) / 1.055) ** 2.4;
      });
      return (0.2126 * linear[0]) + (0.7152 * linear[1]) + (0.0722 * linear[2]);
    };
    return elements.map((element) => {
      const styles = getComputedStyle(element);
      const lighter = Math.max(luminance(styles.color), luminance(styles.backgroundColor));
      const darker = Math.min(luminance(styles.color), luminance(styles.backgroundColor));
      return (lighter + 0.05) / (darker + 0.05);
    });
  });
  expect(Math.min(...contrastRatios)).toBeGreaterThanOrEqual(4.5);
});

test("mobile drawer leaves the keyboard order when closed and releases desktop navigation on resize", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto("/planner");
  const drawer = page.locator("#mobile-sidebar-drawer");
  await expect(drawer).toBeHidden();
  await page.locator('button[aria-controls="mobile-sidebar-drawer"]').click();
  await expect(drawer).toHaveAttribute("aria-modal", "true");
  await page.setViewportSize({ width: 1440, height: 900 });
  await expect(drawer).toHaveAttribute("role", "navigation");
  await expect(drawer).toBeVisible();
  await page.setViewportSize({ width: 390, height: 844 });
  await expect(drawer).toBeHidden();
});

test("mobile primary routes remain reachable without page overflow", async ({ page }) => {
  await page.addInitScript(() => window.sessionStorage.setItem("spoortracker-guest-mode", "1"));
  await page.setViewportSize({ width: 390, height: 844 });
  for (const route of ["/", "/map", "/planner", "/board", "/disruptions", "/history", "/settings"]) {
    await page.goto(route, { waitUntil: "domcontentloaded" });
    await page.locator("#main-content").waitFor({ state: "visible", timeout: 20_000 });
    const metrics = await shellMetrics(page);
    expect(metrics.overflow, `${route} horizontal overflow`).toBeLessThanOrEqual(2);
    expect(metrics.mainVisible, `${route} main content`).toBeTruthy();
  }
});
