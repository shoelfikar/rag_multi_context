import { join } from "node:path";
import AxeBuilder from "@axe-core/playwright";
import { expect, test } from "@playwright/test";
import { build } from "vite";
import { states } from "./states";

const GALLERY = "https://galeri.test/";
const FILES = join(import.meta.dirname, "../test-results/gallery");

test.skip(!process.env.E2E_FOLDER, "Galeri hanya diuji dengan server lokal");
test.beforeAll(async ({}, info) => {
  const outDir = `${FILES}-${info.parallelIndex}`;
  await build({
    configFile: join(import.meta.dirname, "gallery/vite.config.ts"),
    logLevel: "error",
    build: { outDir },
  });
});

for (const { id, group, label } of states) {
  test(`${group}: ${label}`, async ({ page, request }, info) => {
    const problems: string[] = [];
    page.on("pageerror", (error) => problems.push(error.message));
    page.on("console", (entry) => entry.type() === "error" && problems.push(entry.text()));

    // Galeri disajikan dengan aturan keamanan yang sama persis dengan backend.
    const csp = (await request.get("/")).headers()["content-security-policy"];
    expect(csp).toContain("default-src 'self'");
    expect(csp).not.toContain("unsafe-inline");
    await page.route(`${GALLERY}**`, (route) => {
      const path = new URL(route.request().url()).pathname.slice(1) || "index.html";
      return route.fulfill({
        path: join(`${FILES}-${info.parallelIndex}`, path),
        headers: { "content-security-policy": csp },
      });
    });

    await page.goto(`${GALLERY}?bare&state=${id}`);
    await expect(page.locator("html")).toHaveAttribute("data-ready", id);
    if (id === "server-putus") await expect(page.getByRole("alert")).toBeVisible();
    // Biarkan transisi buka dialog selesai, supaya kontrasnya diukur dengan benar.
    await page.waitForTimeout(400);

    const { violations } = await new AxeBuilder({ page }).analyze();
    expect(violations.filter((v) => v.impact === "serious" || v.impact === "critical")).toEqual([]);
    expect(await page.evaluate(() => document.documentElement.scrollWidth - innerWidth)).toBeLessThanOrEqual(0);
    expect(problems).toEqual([]);
  });
}
