import { expect, test } from "@playwright/test";

test("unauthenticated root is the Stitch login landing page", async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto("/", { waitUntil: "domcontentloaded" });

  const login = page.locator(".stitch-login");
  await expect(login).toBeVisible({ timeout: 20_000 });
  await expect(page).toHaveTitle("Welkom terug · SpoorTracker");
  await expect(page.getByRole("heading", { name: "Welkom terug", exact: true })).toBeVisible();
  await expect(page.getByText("Live spoorinformatie, rapportage en persoonlijke ritanalyse.")).toBeVisible();
  await expect(page.getByLabel("Gebruikersnaam", { exact: true })).toBeVisible();
  await expect(page.getByRole("button", { name: "Aanmelden", exact: true })).toBeVisible();
  await expect(page.locator("#mobile-sidebar-drawer")).toHaveCount(0);

  const geometry = await page.evaluate(() => {
    const root = document.documentElement;
    const story = document.querySelector<HTMLElement>(".stitch-login__story");
    const canvas = document.querySelector<HTMLElement>(".stitch-login__canvas");
    return {
      overflow: root.scrollWidth - root.clientWidth,
      storyWidth: story?.getBoundingClientRect().width || 0,
      canvasWidth: canvas?.getBoundingClientRect().width || 0,
    };
  });
  expect(geometry.overflow).toBeLessThanOrEqual(2);
  expect(geometry.storyWidth).toBeGreaterThan(700);
  expect(geometry.canvasWidth).toBeGreaterThan(430);
});

test("mobile landing follows the dedicated Stitch composition", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto("/", { waitUntil: "domcontentloaded" });

  await expect(page.locator(".stitch-login")).toBeVisible({ timeout: 20_000 });
  await expect(page.locator(".stitch-login__story")).toBeHidden();
  await expect(page.locator(".stitch-login__mobile-intro")).toBeVisible();
  await expect(page.getByRole("button", { name: "Gastmodus", exact: true })).toBeVisible();

  const overflow = await page.evaluate(() => Math.max(document.documentElement.scrollWidth, document.body.scrollWidth) - document.documentElement.clientWidth);
  expect(overflow).toBeLessThanOrEqual(2);
});

test("compact mobile login exposes password recovery and the remember choice", async ({ page }) => {
  await page.setViewportSize({ width: 320, height: 844 });
  await page.goto("/login");
  const remember = page.getByRole("checkbox", { name: "Gebruikersnaam onthouden" });
  await remember.check();
  await expect(remember).toBeChecked();
  const guest = page.getByRole("button", { name: "Gastmodus", exact: true });
  await expect(guest).toBeInViewport({ ratio: 1 });
  const recovery = page.getByRole("button", { name: "Wachtwoord vergeten?" });
  await recovery.press("Enter");
  await expect(recovery).toHaveAttribute("aria-expanded", "true");
  await expect(page.getByText(/Vraag de beheerder van deze SpoorTracker-installatie/)).toBeVisible();
  await recovery.press("Space");
  await expect(page.locator("#login-recovery")).toBeHidden();
});

for (const viewport of [{ width: 1280, height: 740 }, { width: 1854, height: 854 }]) {
  test(`desktop splash places the interactive rail below the introduction at ${viewport.width}×${viewport.height}`, async ({ page }) => {
    await page.setViewportSize(viewport);
    await page.goto("/login");

    const heading = page.getByRole("heading", { name: "Live spoorinformatie, rapportage en persoonlijke ritanalyse." });
    const illustration = page.getByRole("region", { name: "Interactieve illustratie van de SpoorTracker-datastroom" });
    await expect(heading).toBeVisible({ timeout: 20_000 });
    await expect(illustration).toBeVisible();
    await page.evaluate(() => document.fonts.ready);
    const [copy, rail] = await Promise.all([heading.boundingBox(), illustration.boundingBox()]);
    expect(copy!.y + copy!.height + 16).toBeLessThanOrEqual(rail!.y);
    expect(rail!.y + rail!.height).toBeLessThanOrEqual(viewport.height);
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(viewport.width);
    const analysis = illustration.getByRole("button", { name: "Slimme analyse" });
    await analysis.focus();
    await analysis.press("Enter");
    await expect(analysis).toHaveAttribute("aria-pressed", "true");
    await expect(illustration.getByRole("button", { pressed: true })).toHaveCount(1);
    await expect(illustration.getByText("Maak patronen en risico's zichtbaar.")).toBeVisible();
    await expect(page.getByRole("button", { name: "Gastmodus", exact: true })).toBeVisible();
  });
}

test("ultrawide landing adds an accessible interactive network story", async ({ page }) => {
  await page.setViewportSize({ width: 3440, height: 1271 });
  await page.goto("/", { waitUntil: "domcontentloaded" });

  const illustration = page.getByRole("region", { name: "Interactieve illustratie van de SpoorTracker-datastroom" });
  await expect(illustration).toBeVisible({ timeout: 20_000 });
  const analysisStage = illustration.getByRole("button", { name: "Slimme analyse" });
  await analysisStage.click();
  await expect(analysisStage).toHaveAttribute("aria-pressed", "true");
  await expect(illustration.getByText("Maak patronen en risico's zichtbaar.")).toBeVisible();

  const visualState = await page.evaluate(() => ({
    background: getComputedStyle(document.querySelector<HTMLElement>(".stitch-login__story-image")!).backgroundImage,
    overflow: document.documentElement.scrollWidth - document.documentElement.clientWidth,
  }));
  expect(visualState.background).toContain("gradient");
  expect(visualState.background).not.toContain("url(");
  expect(visualState.overflow).toBeLessThanOrEqual(2);

  await page.emulateMedia({ reducedMotion: "reduce" });
  await expect.poll(() => page.locator(".spoor-network-illustration__pulse").evaluate((element) => getComputedStyle(element).animationName)).toBe("none");
});

test("guest mode deliberately enters the public application shell", async ({ page }) => {
  await page.goto("/login", { waitUntil: "domcontentloaded" });
  const guest = page.getByRole("button", { name: "Gastmodus", exact: true });
  await expect(guest).toBeVisible({ timeout: 20_000 });
  await guest.click();

  await expect(page).toHaveURL("/");
  await expect(page.locator("#main-content")).toBeVisible({ timeout: 20_000 });
  await expect(page.locator("#mobile-sidebar-drawer")).toBeVisible();
  await expect(page).toHaveTitle("Dashboard · SpoorTracker");
  expect(await page.evaluate(() => window.sessionStorage.getItem("spoortracker-guest-mode"))).toBe("1");
});

test("a guest can sign in and return to a personal deep link", async ({ page }) => {
  await page.goto("/login");
  await page.getByRole("button", { name: "Gastmodus", exact: true }).click();
  await expect(page).toHaveURL("/");
  await page.goto("/trips?days=30#overzicht");
  await expect(page).toHaveURL("/login");
  await expect(page.getByText("Meld je aan om deze persoonlijke omgeving te openen.")).toBeVisible();
  const username = process.env.E2E_ADMIN_USERNAME ?? "spoortracker-e2e-admin";
  await page.getByLabel("Gebruikersnaam", { exact: true }).fill(username);
  await page.getByLabel("Wachtwoord", { exact: true }).fill(process.env.E2E_ADMIN_PASSWORD ?? "spoortracker-e2e-password");
  await page.getByRole("checkbox", { name: "Gebruikersnaam onthouden" }).check();
  await page.getByRole("button", { name: "Aanmelden", exact: true }).click();
  await expect(page).toHaveURL("/trips?days=30#overzicht");
  await expect(page.locator("#main-content")).toBeVisible();
  expect(await page.evaluate(() => window.sessionStorage.getItem("spoortracker-guest-mode"))).toBeNull();
  expect(await page.evaluate(() => window.localStorage.getItem("spoortracker-remembered-login"))).toBe(username);
});

test("login reports an unavailable service separately from incorrect credentials", async ({ page }) => {
  await page.route("**/api/auth/login", route => route.fulfill({ status: 503, json: { detail: "unavailable" } }));
  await page.goto("/login");
  await page.getByLabel("Gebruikersnaam", { exact: true }).fill("reiziger");
  await page.getByLabel("Wachtwoord", { exact: true }).fill("test");
  await page.getByRole("button", { name: "Aanmelden", exact: true }).click();
  await expect(page.getByRole("alert")).toHaveText("Aanmelden is tijdelijk niet beschikbaar. Probeer het opnieuw.");
});
