import { expect, test } from "@playwright/test";

test("station results support independent keyboard navigation to the map", async ({ page }) => {
  await page.route("**/api/station-search?**", route => route.fulfill({ json: { results: ["Gent-Sint-Pieters"] } }));
  await page.goto("/search?q=gent");
  const details = page.getByRole("button", { name: "Open stationdetails voor Gent-Sint-Pieters" });
  await details.focus();
  await page.keyboard.press("Tab");
  await expect(page.getByRole("button", { name: "Toon op kaart · Gent-Sint-Pieters" })).toBeFocused();
  await page.keyboard.press("Enter");
  await expect(page).toHaveURL("/map?station=Gent-Sint-Pieters");
});

test("a station outage leaves matching trains accessible and can be retried", async ({ page }) => {
  let recovered = false;
  await page.route("**/api/station-search?**", route => route.fulfill(recovered
    ? { json: { results: [] } }
    : { status: 400, json: { detail: "station search unavailable" } }));
  await page.route("**/api/map/live?**", route => route.fulfill({ json: { trains: [
    { service_id: "BE.NMBS.IC1234", train_number: "1234", train_type: "IC", destination: "Gent" },
  ] } }));
  await page.goto("/search?q=IC%201234");
  await expect(page.getByRole("button", { name: "Open treindetails voor 1234" })).toBeVisible();
  await expect(page.getByText("Stations konden niet worden opgehaald.")).toBeVisible();
  await expect(page.getByText("Geen stations gevonden.")).toHaveCount(0);
  recovered = true;
  await page.getByRole("button", { name: "Opnieuw proberen" }).click();
  await expect(page.getByText("Geen stations gevonden.")).toBeVisible();
  await page.getByRole("button", { name: "Toon op kaart · 1234" }).press("Enter");
  await expect(page).toHaveURL("/map?train=BE.NMBS.IC1234");
});

test("desktop header keeps suggestions selectable with the keyboard", async ({ page }) => {
  await page.route("**/api/station-search?**", route => route.fulfill({ json: { stations: [
    { name: "Gent-Sint-Pieters" }, { name: "Gent-Dampoort" },
  ] } }));
  await page.goto("/planner");
  const search = page.getByRole("combobox", { name: "Zoeken naar station, trein of route" });
  await search.fill("Gent");
  await expect(page.getByRole("listbox", { name: "" }).getByRole("option")).toHaveCount(2);
  await search.press("ArrowDown");
  await search.press("ArrowDown");
  await expect(search).toBeFocused();
  await expect(page.getByRole("option", { selected: true })).toHaveText("Gent-Dampoort");
  await search.press("Enter");
  await expect(page).toHaveURL(/map\?station=Gent-Dampoort$/);
});
