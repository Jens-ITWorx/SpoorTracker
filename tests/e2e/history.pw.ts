import { expect, test } from "@playwright/test";

test("history applies the current search and status to results and exports on mobile", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  const searches: string[] = [];
  await page.route(/\/api\/history\?/, async route => {
    const params = new URL(route.request().url()).searchParams;
    if (params.get("section") === "summary") {
      return route.fulfill({ json: { summary: { total: 1, canceled_count: 1 } } });
    }

    const term = params.get("station");
    if (term) searches.push(term);
    await route.fulfill({ json: {
      total: 1,
      rows: [{ shortname: "IC 111", train_type: "IC", train_number: "111", origin_name: "Alfa", dest_name: "Beta", destination_canceled: 1 }],
    } });
  });
  await page.goto("/history");
  await expect(page.getByRole("link", { name: "CSV" })).toBeVisible({ timeout: 20_000 });
  const search = page.getByRole("searchbox", { name: "Zoek station of trein" });
  const typingClock = new Date("2026-12-02T12:00:00Z");
  await page.clock.install({ time: typingClock });
  await page.clock.pauseAt(typingClock.getTime() + 60_000);
  await search.pressSequentially("IC 111", { delay: 30 });
  await page.clock.runFor(351);
  await page.clock.resume();
  await expect(page.getByRole("link", { name: "CSV" })).toHaveAttribute("href", /station=IC(?:\+|%20)111/);
  expect(searches).toEqual(["IC 111"]);

  await page.getByRole("button", { name: "Filters" }).click();
  await expect(page.getByLabel("Begindatum")).toBeVisible();
  const canceledFilter = page.getByRole("button", { name: "Geannuleerd", exact: true });
  await canceledFilter.click();
  await expect(canceledFilter).toHaveAttribute("aria-pressed", "true");
  await expect(page.getByRole("link", { name: "CSV" })).toHaveAttribute("href", /canceled_only=true/);
  await expect(page.getByRole("link", { name: "XLSX" })).toHaveAttribute("href", /canceled_only=true/);
  await expect(page.getByRole("button", { name: /^IC 111/ })).toContainText("Geannuleerd");
  await page.getByRole("button", { name: "Filters wissen" }).click();
  await expect(search).toHaveValue("");
  await expect(page.getByRole("link", { name: "CSV" })).not.toHaveAttribute("href", /canceled_only/);
  expect(await page.evaluate(() => document.documentElement.scrollWidth - innerWidth)).toBeLessThanOrEqual(2);
});

test("historical detail traps and restores focus and counts observed passages", async ({ page }) => {
  await page.route(/\/api\/history\?/, async route => {
    const section = new URL(route.request().url()).searchParams.get("section");
    const row = { trip_id: 41, shortname: "IC 111", train_type: "IC", origin_name: "Alfa", dest_name: "Beta" };
    await route.fulfill({ json: section === "summary" ? { summary: {} } : { total: 1, rows: [row] } });
  });
  await page.route("**/api/trip-stops/41", route => route.fulfill({ json: [
    { standard_name: "Alfa", left_station: true },
    { standard_name: "Tussenhalte", left_station: false },
    { standard_name: "Beta", left_station: true, derived: true },
  ] }));
  await page.goto("/history");
  const opener = page.getByRole("button", { name: /Ritdetails openen IC 111/ });
  await expect(opener).toBeVisible({ timeout: 20_000 });
  await opener.press("Enter");
  const detail = page.getByRole("dialog", { name: "Historische ritdetails" });
  await expect(detail.getByRole("button", { name: "Sluiten" })).toBeFocused();
  const progress = detail.getByRole("progressbar", { name: "Bevestigde passages" });
  await expect(progress).toHaveAttribute("aria-valuenow", "1");
  await expect(progress).toHaveAttribute("aria-valuemax", "2");
  await page.keyboard.press("Tab");
  expect(await detail.evaluate(element => element.contains(document.activeElement))).toBeTruthy();
  await page.keyboard.press("Escape");
  await expect(detail).toBeHidden();
  await expect(opener).toBeFocused();
});
