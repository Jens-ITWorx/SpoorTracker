import { expect, test } from "@playwright/test";

function rgbChannels(value: string) {
  const match = value.match(/\d+/g) ?? ["0", "0", "0"];
  return match.slice(0, 3).map((part) => Number(part));
}

function averageLightness(value: string) {
  const [r, g, b] = rgbChannels(value);
  return (r + g + b) / 3;
}

test("loads light content with the railway-navy command rail by default", async ({ page }) => {
  await page.addInitScript(() => window.sessionStorage.setItem("spoortracker-guest-mode", "1"));
  await page.setViewportSize({ width: 1440, height: 960 });
  await page.goto("/");
  await page.locator("#main-content").waitFor({ state: "visible", timeout: 20_000 });
  await expect(page, "E2E target is not SpoorTracker. Check for another app already bound to the configured frontend port.").toHaveTitle(/SpoorTracker$/);

  const header = page.locator('[role="banner"]');
  const sidebar = page.locator("#mobile-sidebar-drawer");

  const shell = {
    isDarkClass: await page.locator("html").evaluate((element) => element.classList.contains("dark")),
    bodyBg: await page.locator("body").evaluate((element) => window.getComputedStyle(element).backgroundColor),
    headerBg: await header.evaluate((element) => window.getComputedStyle(element).backgroundColor),
    sidebarBackground: await sidebar.evaluate((element) => window.getComputedStyle(element).backgroundColor),
    sidebarText: await sidebar.evaluate((element) => window.getComputedStyle(element).color),
  };

  expect(shell.isDarkClass).toBe(false);
  expect(averageLightness(shell.bodyBg)).toBeGreaterThan(235);
  expect(averageLightness(shell.headerBg)).toBeGreaterThan(235);
  expect(averageLightness(shell.sidebarBackground)).toBeLessThan(60);
  expect(averageLightness(shell.sidebarText)).toBeGreaterThan(120);
});

test("header and sidebar keep a visible active navigation treatment", async ({ page }) => {
  await page.addInitScript(() => window.sessionStorage.setItem("spoortracker-guest-mode", "1"));
  await page.setViewportSize({ width: 1440, height: 960 });
  await page.goto("/");
  await page.locator("#main-content").waitFor({ state: "visible", timeout: 20_000 });
  await expect(page, "E2E target is not SpoorTracker. Check for another app already bound to the configured frontend port.").toHaveTitle(/SpoorTracker$/);

  const header = page.locator('[role="banner"]');
  const activeNav = page.locator(".spoor-sidebar-nav-item.is-active");

  const chrome = {
    headerBorder: await header.evaluate((element) => window.getComputedStyle(element).borderBottomColor),
    activeBg: await activeNav.evaluate((element) => window.getComputedStyle(element).backgroundColor),
    activeRail: await activeNav.evaluate((element) => window.getComputedStyle(element).borderLeftColor),
    activeColor: await activeNav.evaluate((element) => window.getComputedStyle(element).color),
  };

  expect(chrome.headerBorder).not.toBe("rgba(0, 0, 0, 0)");
  expect(chrome.activeBg).not.toBe("rgba(0, 0, 0, 0)");
  expect(chrome.activeRail).not.toBe("rgba(0, 0, 0, 0)");
  expect(averageLightness(chrome.activeColor)).toBeGreaterThan(180);
});
