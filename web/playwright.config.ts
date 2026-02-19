import { randomBytes } from "node:crypto";
import { mkdtempSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { defineConfig } from "@playwright/test";

// Tanpa E2E_URL, tes menyalakan server sendiri dengan Gemini palsu.
const external = !!process.env.E2E_URL && !process.env.E2E_FOLDER;
process.env.E2E_URL ??= "https://localhost:8543";
process.env.E2E_PASSWORD ??= randomBytes(12).toString("hex");
// Config juga dibaca oleh proses worker Playwright; foldernya cukup dibuat sekali.
process.env.E2E_FOLDER ??= mkdtempSync(join(tmpdir(), "rag-e2e-"));

export default defineConfig({
  testDir: "e2e",
  workers: 2,
  timeout: external ? 15 * 60_000 : 90_000,
  use: {
    baseURL: process.env.E2E_URL,
    ignoreHTTPSErrors: !external,
    screenshot: "on",
    // Pakai browser Chromium yang sudah terpasang, misalnya Brave.
    launchOptions: { executablePath: process.env.E2E_BROWSER },
  },
  projects: [
    { name: "mobile", use: { viewport: { width: 375, height: 740 } } },
    { name: "desktop", use: { viewport: { width: 1280, height: 800 } } },
  ],
  webServer: external
    ? undefined
    : {
        command: `uv run python -W ignore web/e2e/server.py ${process.env.E2E_FOLDER}`,
        cwd: "..",
        url: `${process.env.E2E_URL}/`,
        ignoreHTTPSErrors: true,
        timeout: 60_000,
      },
});
