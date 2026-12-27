import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { chromium } from "../node_modules/@playwright/test/index.mjs";

const BASE_URL = process.env.QUOTEAI_BASE_URL || "http://127.0.0.1:8010";
const REPO_ROOT = path.resolve(import.meta.dirname, "../..");
const SHOTS_DIR = path.join(REPO_ROOT, "screenshots");
const DOCS_SHOTS_DIR = path.join(REPO_ROOT, "docs", "screenshots");

fs.mkdirSync(SHOTS_DIR, { recursive: true });
fs.mkdirSync(DOCS_SHOTS_DIR, { recursive: true });

const errors = {
  consoleErrors: [],
  pageErrors: [],
  serverErrors: [],
  overflowFailures: [],
};

async function saveShot(page, name, fullPage = false) {
  const buf = await page.screenshot({ fullPage });
  fs.writeFileSync(path.join(SHOTS_DIR, name), buf);
  fs.writeFileSync(path.join(DOCS_SHOTS_DIR, name), buf);
  console.log(`Captured ${name} (${buf.length} bytes)`);
}

async function checkOverflow(page, label) {
  const metrics = await page.evaluate(() => ({
    scrollWidth: document.documentElement.scrollWidth,
    innerWidth: window.innerWidth,
  }));
  if (metrics.scrollWidth > metrics.innerWidth + 2) {
    const msg = `${label}: horizontal overflow scrollWidth=${metrics.scrollWidth} > innerWidth=${metrics.innerWidth}`;
    errors.overflowFailures.push(msg);
    console.warn("OVERFLOW:", msg);
  }
}

function attachListeners(page) {
  page.on("pageerror", (err) => {
    errors.pageErrors.push(err.message);
    console.error("PAGEERROR:", err.message);
  });
  page.on("console", (msg) => {
    if (msg.type() === "error") {
      const txt = msg.text();
      // Ignore intentional 401/403 negative probe noise if any, capture everything else
      errors.consoleErrors.push(txt);
      console.error("CONSOLE ERROR:", txt);
    }
  });
  page.on("response", (res) => {
    if (res.status() >= 500) {
      const msg = `${res.status()} ${res.url()}`;
      errors.serverErrors.push(msg);
      console.error("5XX RESPONSE:", msg);
    }
  });
}

async function run() {
  const browser = await chromium.launch({ headless: true, channel: process.env.QUOTEAI_BROWSER_CHANNEL || undefined });
  try {
    // -----------------------------------------------------------------------
    // Part 1: Responsive Viewport & Zoom Checks on Public Pages + Sample Flow
    // -----------------------------------------------------------------------
    const viewports = [
      { name: "01_home_desktop.png", width: 1440, height: 900, scale: 1, label: "Home 1440x900" },
      { name: "05_home_1366.png", width: 1366, height: 768, scale: 1, label: "Home 1366x768" },
      { name: "06_home_tablet_768.png", width: 768, height: 1024, scale: 1, label: "Home 768x1024" },
      { name: "07_home_mobile_390.png", width: 390, height: 844, scale: 1, label: "Home 390x844" },
      { name: "08_home_mobile_360.png", width: 360, height: 800, scale: 1, label: "Home 360x800" },
      // 200% WCAG zoom on 1440px desktop corresponds to 720px CSS viewport at scale 2
      { name: "09_home_zoom_200.png", width: 720, height: 450, scale: 2, label: "Home 200% Zoom (720 CSS px)" },
    ];

    for (const vp of viewports) {
      const ctx = await browser.newContext({
        viewport: { width: vp.width, height: vp.height },
        deviceScaleFactor: vp.scale,
      });
      const page = await ctx.newPage();
      attachListeners(page);
      await page.goto(`${BASE_URL}/`, { waitUntil: "networkidle" });
      await page.waitForSelector("h1");
      await page.waitForTimeout(300);
      await checkOverflow(page, vp.label);
      await saveShot(page, vp.name, vp.name === "01_home_desktop.png");
      await ctx.close();
    }

    // Interactive 90-second Sample Walkthrough at 1440x900
    {
      const ctx = await browser.newContext({ viewport: { width: 1440, height: 900 } });
      const page = await ctx.newPage();
      attachListeners(page);
      await page.goto(`${BASE_URL}/`, { waitUntil: "networkidle" });
      await page.getByRole("link", { name: /Try sample RFQ/i }).first().click();
      await page.waitForURL(/\/rfqs\/.*\?sample=1/, { timeout: 25000 });
      await page.waitForSelector('[data-testid="workbench-summary-bar"]', { timeout: 15000 });
      await page.waitForTimeout(400);
      await checkOverflow(page, "Sample Workbench 1440x900");
      await saveShot(page, "02_sample_workbench_desktop.png", false);

      // Open Buyer Reply Clarification Modal
      await page.getByRole("button", { name: /Open Buyer Reply Step/i }).click();
      await page.waitForSelector('[aria-labelledby="modal-title"]');
      await page.getByRole("button", { name: /Insert fictional sample buyer reply/i }).click();
      await page.waitForTimeout(250);
      await saveShot(page, "03_clarification_modal.png", false);
      await page.getByRole("button", { name: /Record Buyer Reply & Resume Lines/i }).click();
      await page.waitForTimeout(700);

      // Confirm any bulk exact candidates ready
      const bulkBtn = page.getByRole("button", { name: /Confirm \d+ exact/i });
      if (await bulkBtn.count()) {
        await bulkBtn.click();
        await page.waitForTimeout(500);
      }

      // Click Review quote -> either opens full quote or partial quote reason modal
      await page.getByRole("button", { name: /Review quote/i }).click();
      await page.waitForTimeout(400);
      const reviewPartialBtn = page.getByRole("button", { name: /Create Partial Quote/i });
      if (await reviewPartialBtn.count()) {
        await page.locator('[aria-labelledby="modal-title"] textarea').fill("Sample walkthrough excludes illegible handwritten OCR scan line until verified.");
        await reviewPartialBtn.click();
      }
      await page.waitForURL(/\/quotes\//, { timeout: 20000 });
      await page.waitForSelector(".a4-paper", { timeout: 15000 });
      await page.waitForTimeout(400);
      await checkOverflow(page, "Sample Quote Studio 1440x900");
      await saveShot(page, "04_sample_quote_studio.png", false);

      // Verify Server PDF toggle loads cleanly
      const serverPdfBtn = page.getByRole("button", { name: /Server PDF/i });
      if (await serverPdfBtn.count()) {
        await serverPdfBtn.click();
        await page.waitForTimeout(800);
      }
      await ctx.close();
    }

    // -----------------------------------------------------------------------
    // Part 2: Authenticated Private Account Full Workflow (Desktop + Mobile)
    // -----------------------------------------------------------------------
    const ctx = await browser.newContext({ viewport: { width: 1440, height: 900 } });
    const page = await ctx.newPage();
    attachListeners(page);

    const uniqueSuffix = Date.now().toString(36);
    const email = `e2e-${uniqueSuffix}@fictional-qa.example.com`;
    const pass = "E2EQuoteAI#2026!";

    await page.goto(`${BASE_URL}/register`, { waitUntil: "networkidle" });
    await page.getByPlaceholder("Aarav Mehta").fill("Neha Kulkarni");
    await page.getByPlaceholder("aarav@kestrelfasteners.in").fill(email);
    await page.locator('input[type="password"]').fill(pass);
    await page.getByRole("button", { name: /Create account/i }).click();

    await page.waitForSelector('[data-testid="dev-outbox-notice"]', { timeout: 15000 });
    await page.getByRole("button", { name: /Open verification token/i }).click();
    await page.waitForURL(/\/verify-email/);
    const verifyBtn = page.getByRole("button", { name: /^Verify email$/i });
    if (await verifyBtn.isVisible().catch(() => false)) {
      await verifyBtn.click();
    }
    await page.getByRole("button", { name: /Continue to sign in/i }).waitFor({ timeout: 15000 });
    await page.getByRole("button", { name: /Continue to sign in/i }).click();

    await page.waitForURL(/\/login/);
    await page.getByPlaceholder("sales@company.com").fill(email);
    await page.locator('input[type="password"]').fill(pass);
    await page.getByRole("button", { name: /Sign in/i }).click();

    await page.waitForURL(/\/onboarding/, { timeout: 15000 });
    await page.locator('input[required]').first().fill("Mehta Precision Fasteners Pvt Ltd");
    await page.waitForTimeout(300);
    await saveShot(page, "10_onboarding_preview.png", false);
    await page.getByRole("button", { name: /Create workspace & finish setup/i }).click();
    await page.getByRole("button", { name: /Enter QuoteAI Workspace/i }).waitFor({ timeout: 15000 });
    await page.getByRole("button", { name: /Enter QuoteAI Workspace/i }).click();

    await page.waitForURL(/\/inbox/, { timeout: 15000 });
    await page.waitForTimeout(300);

    // Import Catalog CSV via Import Wizard
    await page.goto(`${BASE_URL}/catalog`, { waitUntil: "networkidle" });
    await page.getByRole("button", { name: /Import CSV \/ XLSX/i }).first().click();
    await page.waitForSelector('[aria-labelledby="modal-title"]');
    const csvPath = path.join(REPO_ROOT, "fixtures", "golden", "golden_200_lines.csv");
    const fileInput = page.locator('[aria-labelledby="modal-title"] input[type="file"]');
    await fileInput.setInputFiles(csvPath);
    const commitBtn = page.getByRole("button", { name: /Commit \d+ changes/i });
    await commitBtn.waitFor({ timeout: 20000 });
    await page.waitForTimeout(300);
    await saveShot(page, "11_catalog_wizard.png", false);
    await commitBtn.click();
    await page.getByRole("button", { name: /^Done$/i }).waitFor({ timeout: 20000 });
    await page.getByRole("button", { name: /^Done$/i }).click();

    // Create Customer
    await page.goto(`${BASE_URL}/customers`, { waitUntil: "networkidle" });
    await page.getByRole("button", { name: /Add Customer/i }).click();
    await page.waitForSelector('[aria-labelledby="modal-title"]');
    const modal = page.locator('[aria-labelledby="modal-title"]');
    await modal.locator("input").nth(0).fill(`CUST-${uniqueSuffix.toUpperCase()}`);
    await modal.locator("input").nth(1).fill("Shree Ganesh Automation Works");
    await modal.getByRole("button", { name: /Create Customer/i }).click();
    await page.waitForTimeout(500);

    // Create New RFQ from Inbox & test both Desktop and Mobile RFQ Workbench
    await page.goto(`${BASE_URL}/inbox`, { waitUntil: "networkidle" });
    await page.getByRole("button", { name: /New RFQ/i }).first().click();
    await page.waitForSelector('[aria-labelledby="modal-title"]');
    const rfqModal = page.locator('[aria-labelledby="modal-title"]');
    const custSelect = rfqModal.locator("select").first();
    const custOptions = await custSelect.locator("option").all();
    if (custOptions.length > 1) {
      const val = await custOptions[1].getAttribute("value");
      if (val) await custSelect.selectOption(val);
    }
    await rfqModal.locator("textarea").first().fill("1. G25-ITEM-001 - 25 pcs\n2. G25-ITEM-002 - 15 pcs");
    await rfqModal.getByRole("button", { name: /Extract & Match RFQ/i }).click();

    await page.waitForURL(/\/rfqs\//, { timeout: 15000 });
    await page.waitForSelector('[data-testid="workbench-summary-bar"]', { timeout: 15000 });
    await page.waitForTimeout(400);
    await checkOverflow(page, "Private RFQ Workbench 1440x900");
    await saveShot(page, "12_rfq_workbench_desktop.png", false);

    // Mobile 390x844 Workbench check before confirming
    await page.setViewportSize({ width: 390, height: 844 });
    await page.waitForTimeout(350);
    await checkOverflow(page, "Private RFQ Workbench Mobile 390x844");
    await saveShot(page, "13_rfq_workbench_mobile.png", false);

    // Switch back to 1440x900, confirm exact, review quote, and issue!
    await page.setViewportSize({ width: 1440, height: 900 });
    await page.waitForTimeout(300);
    const bulkPriv = page.getByRole("button", { name: /Confirm \d+ exact/i });
    if (await bulkPriv.count()) {
      await bulkPriv.click();
      await page.waitForTimeout(600);
    }
    await page.getByRole("button", { name: /Review quote/i }).click();
    await page.waitForURL(/\/quotes\//, { timeout: 15000 });
    await page.waitForSelector(".a4-paper", { timeout: 15000 });
    await page.waitForTimeout(400);

    const submitBtn = page.getByRole("button", { name: /Submit for review/i });
    if (await submitBtn.count()) {
      await submitBtn.click();
      await page.waitForTimeout(600);
    }
    const approveBtn = page.getByRole("button", { name: /^Approve$/i });
    if (await approveBtn.count()) {
      await approveBtn.click();
      await page.waitForTimeout(600);
    }
    const issueBtn = page.getByRole("button", { name: /Issue quote/i });
    if (await issueBtn.count()) {
      await issueBtn.click();
      await page.waitForTimeout(1000);
    }
    await checkOverflow(page, "Issued Quote Studio 1440x900");
    await saveShot(page, "14_quote_studio_issued.png", false);

    // Settings & Audit Log
    await page.goto(`${BASE_URL}/settings`, { waitUntil: "networkidle" });
    await page.getByRole("tab", { name: /Audit Log/i }).click();
    await page.waitForTimeout(600);
    await checkOverflow(page, "Settings Audit Log 1440x900");
    await saveShot(page, "15_settings_audit.png", false);

    await ctx.close();
  } finally {
    await browser.close();
  }

  console.log("E2E Summary:", JSON.stringify(errors, null, 2));
  assert.equal(errors.pageErrors.length, 0, `Page errors: ${errors.pageErrors.join("; ")}`);
  assert.equal(errors.serverErrors.length, 0, `5xx responses: ${errors.serverErrors.join("; ")}`);
  assert.equal(errors.overflowFailures.length, 0, `Overflow failures: ${errors.overflowFailures.join("; ")}`);
  assert.equal(errors.consoleErrors.length, 0, `Console errors: ${errors.consoleErrors.join("; ")}`);
}

run().catch((err) => {
  console.error("E2E FAILED:", err);
  process.exit(1);
});
