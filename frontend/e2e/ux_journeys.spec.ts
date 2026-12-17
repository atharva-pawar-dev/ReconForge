import { expect, test } from "@playwright/test";
import * as fs from "fs";
import * as path from "path";
import { fileURLToPath } from "url";

const REPO_ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..", "..");
const ARTIFACT_SHOT_DIR =
  process.env.PLAYWRIGHT_ARTIFACT_DIR || path.join(REPO_ROOT, "frontend", "test-results", "screenshots");

function writeCsv(filePath: string, headers: string[], rows: string[][]): void {
  fs.mkdirSync(path.dirname(filePath), { recursive: true });
  const lines = [headers.join(","), ...rows.map((r) => r.join(","))];
  fs.writeFileSync(filePath, lines.join("\n"), "utf-8");
}

test("UX Journeys A-E: onboarding, Light/Dark/System themes, navigation, single-pair guided workflow, bulk zero-match recovery & error handling", async ({
  page,
}) => {
  const fixtureRoot = path.join(REPO_ROOT, "runs", `_pw_ux_fixtures_${Date.now()}`);
  const singleSrc = path.join(fixtureRoot, "single", "src_orders.csv");
  const singleTgt = path.join(fixtureRoot, "single", "tgt_orders.csv");
  const manualSrcDir = path.join(fixtureRoot, "manual_src");
  const manualTgtDir = path.join(fixtureRoot, "manual_tgt");

  writeCsv(singleSrc, ["ORDER_ID", "AMOUNT", "STATUS"], [
    ["ORD-1", "100.00", "PAID"],
    ["ORD-2", "200.00", "PAID"],
  ]);
  writeCsv(singleTgt, ["ORDER_ID", "AMOUNT", "STATUS"], [
    ["ORD-1", "100.00", "PAID"],
    ["ORD-2", "215.00", "PENDING"],
  ]);

  // Real-world UUID/prefix pattern + completely unrelated zero-auto-match file
  writeCsv(
    path.join(manualSrcDir, "CMP_SLS_YSTD_MTD_aface5e1-d518-4669-b58a-0a349f79ba9b_20261124_090045.csv"),
    ["REC_ID", "VAL"],
    [["R1", "10"], ["R2", "20"]]
  );
  writeCsv(
    path.join(manualSrcDir, "completely_different_source_alpha.csv"),
    ["REC_ID", "VAL"],
    [["A1", "50"]]
  );
  writeCsv(
    path.join(manualTgtDir, "McLiveboard_archives_CMP_SLS_YSTD_MTD_d5afc944-e229-4ead-ac17-2bc1a0ccdee8_20261124_090127.csv"),
    ["REC_ID", "VAL"],
    [["R1", "10"], ["R2", "25"]]
  );
  writeCsv(
    path.join(manualTgtDir, "unrelated_cloud_target_zeta.csv"),
    ["REC_ID", "VAL"],
    [["A1", "50"]]
  );

  try {
    // Journey A1: Initial landing -> Welcome Onboarding visible + dismissible & persisted
    await page.goto("/");
    await expect(page.getByTestId("overview-page")).toBeVisible();
    await expect(page.getByTestId("onboarding-welcome")).toBeVisible();
    await page.getByTestId("dismiss-onboarding-btn").click();
    await expect(page.getByTestId("onboarding-welcome")).toHaveCount(0);

    // Journey D & B: Light / Dark / System theme persistence across reload & navigation
    await page.getByTestId("theme-option-light").click();
    await expect(page.locator("html")).not.toHaveClass(/\bdark\b/);
    await page.getByTestId("theme-option-dark").click();
    await expect(page.locator("html")).toHaveClass(/\bdark\b/);
    await page.reload();
    await expect(page.locator("html")).toHaveClass(/\bdark\b/);
    // Onboarding remains dismissed for returning user
    await expect(page.getByTestId("onboarding-welcome")).toHaveCount(0);

    // Switch through enterprise sidebar sections cleanly (no dead links)
    await page.getByTestId("nav-settings").click();
    await expect(page.getByTestId("settings-page")).toBeVisible();
    await page.getByTestId("settings-theme-system").click();
    await expect(page.locator("html")).toHaveAttribute("data-theme-mode", "system");

    await page.getByTestId("nav-reports").click();
    await expect(page.getByTestId("reports-page")).toBeVisible();
    await page.getByTestId("nav-help").click();
    await expect(page.getByTestId("help-page")).toBeVisible();

    // Journey A2: Navigate via Start Validation CTA -> Single File Pair guided workflow
    await page.getByTestId("nav-setup").click();
    await expect(page.getByTestId("validation-stepper")).toBeVisible();
    await page.getByTestId("mode-single").click();
    await page.getByTestId("run-name-input").fill("UX Journey Single Validation");
    await page.getByTestId("source-path-input").fill(singleSrc);
    await page.getByTestId("target-path-input").fill(singleTgt);

    // Error handling check: inspect nonexistent path reports clear error
    await page.getByTestId("source-path-input").fill(path.join(fixtureRoot, "missing_file.csv"));
    await page.getByTestId("inspect-inputs-btn").click();
    await expect(page.getByTestId("setup-error-banner")).toBeVisible();

    // Restore valid path and inspect -> primary key candidates + execute
    await page.getByTestId("source-path-input").fill(singleSrc);
    await page.getByTestId("inspect-inputs-btn").click();
    await expect(page.getByTestId("single-inspection-panel")).toBeVisible();
    await expect(page.getByTestId("single-inspection-panel")).toContainText("ORDER_ID");
    await expect(page.getByTestId("review-launch-card")).toBeVisible();

    const [singleRunPage] = await Promise.all([
      page.context().waitForEvent("page"),
      page.getByTestId("launch-run-btn").click(),
    ]);
    await singleRunPage.waitForLoadState("domcontentloaded");
    await expect(singleRunPage).toHaveURL(/\/validation-runs\/run_/);
    await singleRunPage.getByTestId("run-workspace-page").waitFor({ state: "visible" });
    await expect(singleRunPage.getByTestId("redo-validation-btn")).toBeVisible({ timeout: 30_000 });

    // Confirm removed panels NEVER appear
    await expect(singleRunPage.getByTestId("kroma-workbench-grid")).toHaveCount(0);
    await expect(singleRunPage.getByTestId("workbench-right-diagnostics")).toHaveCount(0);
    await expect(singleRunPage.getByTestId("results-next-actions")).toHaveCount(0);

    // Prominent Run Summary + Input Summary + Segmented 4-tab bar (Excel Preview default)
    await expect(singleRunPage.getByTestId("run-summary-section")).toBeVisible();
    await expect(singleRunPage.getByTestId("run-summary-match-rate")).toHaveText("50.00%");
    await expect(singleRunPage.getByTestId("input-summary-section")).toContainText("src_orders.csv");
    await expect(singleRunPage.getByTestId("input-summary-section")).toContainText("tgt_orders.csv");
    await expect(singleRunPage.getByTestId("results-segmented-tabs")).toBeVisible();
    await expect(singleRunPage.getByTestId("pair-tab-excel")).toHaveAttribute("aria-selected", "true");
    await expect(singleRunPage.getByTestId("excel-source-pane")).toBeVisible();
    await expect(singleRunPage.getByTestId("excel-target-pane")).toBeVisible();

    // Horizontal positioning check: Source left, Target right
    const srcBoxH = await singleRunPage.getByTestId("excel-source-pane").boundingBox();
    const tgtBoxH = await singleRunPage.getByTestId("excel-target-pane").boundingBox();
    expect(srcBoxH && tgtBoxH && srcBoxH.x < tgtBoxH.x).toBe(true);

    // Screenshot 1: Light Sunlit Ceramic Restructured Workspace
    await singleRunPage.getByTestId("theme-option-light").click();
    await expect(singleRunPage.locator("html")).toHaveAttribute("data-finish", "ceramic");
    await singleRunPage.screenshot({ path: path.join(ARTIFACT_SHOT_DIR, "kroma_workspace_ceramic.png") });

    // Diagnostics relocated to Drift Diagnostics tab -> INSUFFICIENT_EVIDENCE -> Inspect in Excel Preview
    await singleRunPage.getByTestId("pair-tab-diagnostics").click();
    await expect(singleRunPage.getByTestId("diagnostics-panel")).toBeVisible();
    await singleRunPage.getByTestId("diag-filter-warning").click();
    await expect(singleRunPage.getByTestId("diag-card-drift-INSUFFICIENT_EVIDENCE-AMOUNT-0")).toContainText("Insufficient Evidence");
    await singleRunPage.getByTestId("diag-inspect-diff-drift-INSUFFICIENT_EVIDENCE-AMOUNT-0").click();
    await expect(singleRunPage.getByTestId("pair-excel-preview")).toBeVisible();
    await expect(singleRunPage.getByTestId("excel-failures-only-toggle")).toHaveAttribute("aria-pressed", "true");
    await expect(singleRunPage.getByTestId("excel-status-filter")).toHaveValue("VALUE_MISMATCH");
    await expect(singleRunPage.getByTestId("excel-source-pane")).toContainText("AMOUNT");
    await expect(singleRunPage.getByTestId("excel-source-pane")).toContainText("VALUE_MISMATCH");

    // Switching orientation Horizontal -> Vertical preserves filter, search, and positioning (Source above Target)
    await singleRunPage.getByTestId("excel-layout-vertical").click();
    const srcBoxV = await singleRunPage.getByTestId("excel-source-pane").boundingBox();
    const tgtBoxV = await singleRunPage.getByTestId("excel-target-pane").boundingBox();
    expect(srcBoxV && tgtBoxV && srcBoxV.y < tgtBoxV.y).toBe(true);
    await expect(singleRunPage.getByTestId("excel-failures-only-toggle")).toHaveAttribute("aria-pressed", "true");

    // Verify Opal Noir Dark finish cleanly on run tab, then return to main tab
    await singleRunPage.getByTestId("theme-option-dark").click();
    await expect(singleRunPage.locator("html")).toHaveAttribute("data-finish", "noir");
    await singleRunPage.screenshot({ path: path.join(ARTIFACT_SHOT_DIR, "kroma_workspace_noir.png") });
    await singleRunPage.close();

    await page.getByTestId("nav-settings").click();
    await page.getByTestId("settings-theme-light").click();
    await page.getByTestId("finish-option-botanical").click();
    await expect(page.locator("html")).toHaveAttribute("data-finish", "botanical");
    await page.screenshot({ path: path.join(ARTIFACT_SHOT_DIR, "kroma_settings_botanical.png") });

    await page.emulateMedia({ reducedMotion: "reduce" });
    await page.getByTestId("nav-overview").click();
    await expect(page.getByTestId("overview-page")).toBeVisible();
    await expect(page.getByTestId("overview-kpi-total")).toBeVisible();
    await expect(page.getByTestId("validation-analytics-card")).toBeVisible();
    await expect(page.getByTestId("attention-required-card")).toBeVisible();
    await expect(page.getByTestId("validation-outcomes-gauge")).toBeVisible();
    await expect(page.getByTestId("pair-review-queue-card")).toBeVisible();
    await expect(page.getByTestId("recent-runs-card")).toBeVisible();
    await expect(page.getByTestId("active-validation-card")).toBeVisible();
    await page.screenshot({ path: path.join(ARTIFACT_SHOT_DIR, "donezo_overview_light.png") });
    await page.getByTestId("theme-option-dark").click();
    await page.screenshot({ path: path.join(ARTIFACT_SHOT_DIR, "donezo_overview_dark.png") });
    await page.getByTestId("theme-option-light").click();

    // Global live search Ctrl+K finds real executed run cleanly
    await page.getByTestId("global-search-input").fill("UX Journey Single Validation");
    await expect(page.getByTestId("global-search-results")).toContainText("UX Journey Single Validation");
    await page.getByTestId("global-search-clear-btn").click();
    await page.emulateMedia({ reducedMotion: "no-preference" });

    // Journey C: Bulk Folder Validation — zero auto matches + UUID/prefix suggestion + manual 1-to-1 recovery + duplicate prevention
    await page.getByTestId("nav-setup").click();
    await page.getByTestId("mode-folder").click();
    await page.getByTestId("run-name-input").fill("UX Journey Manual Bulk Recovery");
    await page.getByTestId("source-path-input").fill(manualSrcDir);
    await page.getByTestId("target-path-input").fill(manualTgtDir);
    await page.getByTestId("inspect-inputs-btn").click();

    const pairTable = page.getByTestId("folder-pairing-table");
    await expect(pairTable).toBeVisible();
    await expect(page.getByTestId("folder-pairing-diagnostic")).toBeVisible();
    // Both Source files appear in manual pairing table even with 0 AUTO_PAIRED matches!
    await expect(pairTable).toContainText("CMP_SLS_YSTD_MTD");
    await expect(pairTable).toContainText("completely_different_source_alpha.csv");

    // Confirm UUID/prefix suggestion + manually pair unrelated file 1-to-1
    await page.getByTestId("accept-all-suggestions-btn").click();
    const alphaSelect = page.getByLabel("Target file for completely_different_source_alpha");
    await alphaSelect.selectOption(path.join(manualTgtDir, "unrelated_cloud_target_zeta.csv"));
    await expect(pairTable).toContainText("Proposed Feed Pair Mapping (2 active of 2)");

    // Error handling: verify duplicate target assignment triggers 1-to-1 conflict error and blocks launch
    await alphaSelect.selectOption(
      path.join(
        manualTgtDir,
        "McLiveboard_archives_CMP_SLS_YSTD_MTD_d5afc944-e229-4ead-ac17-2bc1a0ccdee8_20261124_090127.csv"
      )
    );
    await expect(page.getByTestId("folder-pairing-errors")).toBeVisible();
    await expect(page.getByTestId("launch-run-btn")).toBeDisabled();

    // Fix duplicate target back to valid 1-to-1 mapping and launch batch run!
    await alphaSelect.selectOption(path.join(manualTgtDir, "unrelated_cloud_target_zeta.csv"));
    await expect(page.getByTestId("launch-run-btn")).toBeEnabled();
    const [bulkRunPage] = await Promise.all([
      page.context().waitForEvent("page"),
      page.getByTestId("launch-run-btn").click(),
    ]);
    await bulkRunPage.waitForLoadState("domcontentloaded");
    await expect(bulkRunPage.getByTestId("batch-scorecard-table")).toBeVisible({ timeout: 30_000 });
    await expect(bulkRunPage.getByTestId("batch-scorecard-table")).toContainText("completely_different_source_alpha");
    await bulkRunPage.close();
  } finally {
    fs.rmSync(fixtureRoot, { recursive: true, force: true });
  }
});

test("Sections 5, 17, 18, 19: Application Information, Brand Logo, Native Picker bridge & Tutorial Video playback/seeking", async ({
  page,
}) => {
  await page.addInitScript(() => {
    window.localStorage.setItem("reconforge.onboarding.completed.v1", "1");
    window.localStorage.setItem("reconforge.theme", "light");
  });

  await page.goto("/");
  await expect(page.getByTestId("reconforge-brand-logo").first()).toBeVisible();

  // Application Information page under SYSTEM
  await page.getByTestId("nav-about").click();
  await expect(page.getByTestId("about-page")).toBeVisible();
  await expect(page.getByTestId("about-page")).toContainText("DuckDB");
  await expect(page.getByTestId("about-page")).toContainText("Loopback-only");

  // Help & Learning -> Modules, Hero, Search, 18-chapter offline MP4 playback, seeking & transcript search
  await page.getByTestId("nav-help").click();
  await expect(page.getByTestId("help-page")).toBeVisible();
  await expect(page.getByTestId("help-hero-card")).toBeVisible();

  // Check capability matrix & live search inside Help Centre
  await page.getByTestId("help-nav-module-i").click();
  await expect(page.getByTestId("platform-capability-matrix")).toContainText("Available now");
  await page.getByTestId("help-search-input").fill("UUID");
  await expect(page.getByTestId("help-search-results")).toBeVisible();
  await page.getByTestId("help-search-clear-btn").click();

  // Switch to Video Walkthrough via Hero action
  await page.getByTestId("hero-watch-walkthrough-btn").click();
  await expect(page.getByTestId("tutorial-player-section")).toBeVisible();

  const videoEl = page.getByTestId("tutorial-video-element");
  await expect(videoEl).toBeVisible();

  // Verify bundled chapters.json has all 18 keynote chapters
  const chMeta = await page.evaluate(async () => {
    const resp = await fetch("/tutorials/chapters.json", { cache: "no-store" });
    return await resp.json();
  });
  expect(chMeta.chapters).toHaveLength(18);

  // Wait until Chromium decodes real local MP4 metadata (duration & 1280x720 dimensions)
  await expect
    .poll(async () => {
      return await videoEl.evaluate((v: HTMLVideoElement) => ({
        readyState: v.readyState,
        duration: Number.isFinite(v.duration) ? v.duration : 0,
        width: v.videoWidth,
        height: v.videoHeight,
      }));
    })
    .toMatchObject({
      width: 1280,
      height: 720,
    });
  const meta = await videoEl.evaluate((v: HTMLVideoElement) => ({
    readyState: v.readyState,
    duration: v.duration,
  }));
  expect(meta.readyState).toBeGreaterThanOrEqual(1);
  expect(meta.duration).toBeGreaterThan(360);

  // Seek directly to Chapter 12 (Bulk Folder Batch & Zero-Pair Recovery) and verify seek accuracy
  await page.getByTestId("tutorial-chapter-bulk-pairing").click();
  await expect
    .poll(async () => await videoEl.evaluate((v: HTMLVideoElement) => v.currentTime))
    .toBeGreaterThanOrEqual(235);

  // Open searchable transcript and filter for UUID pairing guidance
  await page.getByTestId("toggle-transcript-btn").click();
  await expect(page.getByTestId("tutorial-transcript-panel")).toBeVisible();
  await page.getByPlaceholder(/Search transcript/i).fill("UUIDs");
  await expect(page.getByTestId("tutorial-transcript-panel")).toContainText("Bulk Folder Batch");

  // Contextual help navigation + guided tour check
  await page.getByTestId("ctx-help-refresh-cache").click();
  await expect(page.getByTestId("help-content-module-e")).toBeVisible();
  await page.getByTestId("help-tab-tours").click();
  await page.getByTestId("start-tour-setup").click();
  await expect(page.getByTestId("guided-tour-overlay")).toBeVisible();
  await page.getByTestId("tour-next-btn").click();
  await page.getByTestId("tour-skip-btn").click();
  await expect(page.getByTestId("guided-tour-overlay")).toHaveCount(0);

  // Contextual tutorial jump from New Validation -> Step 2 chapter (select-inputs starts ~92s)
  await page.getByTestId("nav-setup").click();
  await page.getByRole("button", { name: /Watch: Selecting Source & Target/i }).click();
  await expect(page.getByTestId("help-page")).toBeVisible();
  await expect
    .poll(async () => await videoEl.evaluate((v: HTMLVideoElement) => v.currentTime))
    .toBeGreaterThanOrEqual(90);

  // Mobile responsive check on Help & Learning without horizontal overflow in Light and Dark mode
  await page.getByTestId("theme-option-dark").click();
  await page.setViewportSize({ width: 390, height: 844 });
  await page.getByTestId("help-tab-modules").click();
  await expect(page.getByTestId("help-hero-card")).toBeVisible();
  const hasOverflow = await page.evaluate(
    () => document.documentElement.scrollWidth > window.innerWidth + 4
  );
  expect(hasOverflow).toBe(false);
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.getByTestId("theme-option-light").click();

  // Native Windows picker UI bridge verification (mocked Win32 endpoint response so OS modal doesn't block headless browser)
  await page.route("**/api/health", async (route) => {
    const resp = await route.fetch();
    const json = await resp.json();
    await route.fulfill({
      response: resp,
      json: { ...json, native_picker_available: true },
    });
  });
  await page.reload();
  await page.getByTestId("nav-setup").click();
  await page.getByTestId("mode-single").click();
  let pickCount = 0;
  await page.route("**/api/fs/pick", async (route) => {
    pickCount += 1;
    if (pickCount === 1) {
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          cancelled: false,
          path: "C:\\ReconForge\\selected_source.csv",
          kind: "file",
        }),
      });
    } else {
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          cancelled: true,
          path: null,
          kind: "file",
        }),
      });
    }
  });

  await page.getByTestId("browse-source-btn").click();
  await expect(page.getByTestId("source-path-input")).toHaveValue("C:\\ReconForge\\selected_source.csv");
  // Cancel preserves selected path without error banner
  await page.getByTestId("browse-source-btn").click();
  await expect(page.getByTestId("source-path-input")).toHaveValue("C:\\ReconForge\\selected_source.csv");
  await expect(page.getByTestId("setup-error-banner")).toHaveCount(0);

  // Settings -> Authorised Input Locations UI review & revoke check
  let grantsActive = true;
  await page.route(/\/api\/fs\/grants(\/.*)?$/, async (route) => {
    const req = route.request();
    if (req.method() === "DELETE") {
      grantsActive = false;
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({ revoked: true, grant_id: "grant_demo_dl" }),
      });
    } else {
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          grants: grantsActive
            ? [
                {
                  grant_id: "grant_demo_dl",
                  path: "C:\\Users\\Demo\\Downloads\\q4_export.csv",
                  kind: "file",
                  source: "native_picker",
                  label: "q4_export.csv",
                  created_at: "2026-12-15T12:00:00Z",
                  last_used_at: "2026-12-15T12:05:00Z",
                  exists: true,
                },
              ]
            : [],
          configured_roots: [{ label: "workspace", path: REPO_ROOT, exists: true }],
        }),
      });
    }
  });
  await page.getByTestId("nav-settings").click();
  await expect(page.getByTestId("authorized-locations-section")).toBeVisible();
  await expect(page.getByTestId("grant-row-grant_demo_dl")).toContainText("q4_export.csv");
  await page.getByTestId("revoke-grant-grant_demo_dl").click();
  await expect(page.getByTestId("authorized-locations-empty")).toBeVisible();
});

test("12-Pair Excel Preview isolation & 5-Step New Validation Wizard flow", async ({ page }) => {
  const batchRoot = path.join(REPO_ROOT, "runs", `_pw_12pair_${Date.now()}`);
  const srcDir = path.join(batchRoot, "src");
  const tgtDir = path.join(batchRoot, "tgt");

  for (let i = 1; i <= 12; i += 1) {
    const pad = String(i).padStart(2, "0");
    const feed = `FEED_${pad}`;
    const srcAmt = `${i * 100}.00`;
    const tgtAmt = i % 2 === 0 ? `${i * 100 + 9.99}.00` : srcAmt;
    writeCsv(path.join(srcDir, `${feed}.csv`), ["RECORD_ID", "AMOUNT"], [
      [`PK-${pad}-01`, srcAmt],
      [`PK-${pad}-02`, "50.00"],
    ]);
    writeCsv(path.join(tgtDir, `${feed}.csv`), ["RECORD_ID", "AMOUNT"], [
      [`PK-${pad}-01`, tgtAmt],
      [`PK-${pad}-02`, "50.00"],
    ]);
  }

  try {
    await page.addInitScript(() => {
      window.localStorage.setItem("reconforge.onboarding.completed.v1", "1");
      window.localStorage.setItem("reconforge.theme", "light");
    });
    await page.goto("/");
    await page.getByTestId("nav-setup").click();

    // Verify 5-step wizard: exactly 5 steps, zero Step 6, forward & backward navigation
    const stepper = page.getByTestId("validation-stepper");
    await expect(stepper).toBeVisible();
    await expect(stepper.locator("li")).toHaveCount(5);
    await expect(page.getByTestId("wizard-step-6")).toHaveCount(0);
    await expect(page.getByText(/Step 6/i)).toHaveCount(0);

    for (let s = 2; s <= 5; s += 1) {
      await page.getByTestId("wizard-next-btn").click();
      await expect(page.getByTestId("wizard-step-indicator")).toHaveText(`Step ${s} of 5`);
    }
    await expect(page.getByTestId("wizard-next-btn")).toBeDisabled();
    for (let s = 4; s >= 1; s -= 1) {
      await page.getByTestId("wizard-prev-btn").click();
      await expect(page.getByTestId("wizard-step-indicator")).toHaveText(`Step ${s} of 5`);
    }

    // Verify all 4 modes remain selectable, then run 12-pair Bulk Folder Batch from Step 5
    await page.getByTestId("mode-manifest").click();
    await page.getByTestId("mode-shards").click();
    await page.getByTestId("mode-single").click();
    await page.getByTestId("mode-folder").click();

    await page.getByTestId("run-name-input").fill("Playwright 12-Pair Excel Isolation");
    await page.getByTestId("source-path-input").fill(srcDir);
    await page.getByTestId("target-path-input").fill(tgtDir);
    await page.getByTestId("inspect-inputs-btn").click();
    await expect(page.getByTestId("folder-pairing-table")).toContainText("12 active of 12");

    await page.getByTestId("wizard-step-5").click();
    await expect(page.getByTestId("step5-launch-run-btn")).toBeEnabled();
    const [batchPage] = await Promise.all([
      page.context().waitForEvent("page"),
      page.getByTestId("step5-launch-run-btn").click(),
    ]);
    await batchPage.waitForLoadState("domcontentloaded");
    await expect(batchPage).toHaveURL(/\/validation-runs\/run_/);

    await expect(batchPage.getByTestId("batch-scorecard-table")).toBeVisible({ timeout: 45_000 });
    for (let i = 1; i <= 12; i += 1) {
      const pad = String(i).padStart(2, "0");
      await expect(batchPage.getByTestId(`scorecard-feed-Feed_${pad}`)).toBeVisible();
    }

    // Select Pair 1 -> verify Pair 1 Excel output appears
    await batchPage.getByTestId("scorecard-feed-Feed_01").click();
    await expect(batchPage.getByTestId("excel-pair-banner")).toContainText("Pair #1 • Feed_01");
    await expect(batchPage.getByTestId("excel-grid-viewport")).toContainText("PK-01-01");
    await expect(batchPage.getByTestId("excel-grid-viewport")).not.toContainText("PK-08-01");

    // Select Pair 8 -> verify Pair 8 replaces Pair 1 cleanly
    await batchPage.getByTestId("scorecard-feed-Feed_08").click();
    await expect(batchPage.getByTestId("excel-pair-banner")).toContainText("Pair #8 • Feed_08");
    await expect(batchPage.getByTestId("excel-grid-viewport")).toContainText("PK-08-01");
    await expect(batchPage.getByTestId("excel-grid-viewport")).not.toContainText("PK-01-01");

    // Rapid switching Pair 12 -> Pair 3 -> Pair 8 + orientation preservation + multi-sheet + download .xlsx
    await batchPage.getByTestId("scorecard-feed-Feed_12").click();
    await batchPage.getByTestId("scorecard-feed-Feed_03").click();
    await batchPage.getByTestId("scorecard-feed-Feed_08").click();
    await expect(batchPage.getByTestId("excel-pair-banner")).toContainText("Pair #8 • Feed_08");
    await expect(batchPage.getByTestId("excel-grid-viewport")).toContainText("PK-08-01");

    await batchPage.getByTestId("excel-layout-vertical").click();
    await expect(batchPage.getByTestId("excel-pair-banner")).toContainText("Pair #8 • Feed_08");
    await expect(batchPage.getByTestId("excel-comparison-panes")).toHaveAttribute("data-layout", "vertical");

    await batchPage.getByTestId("excel-sheet-tab-Summary").click();
    await expect(batchPage.getByTestId("excel-grid-viewport")).toContainText("Feed_08");

    const dlPromise = batchPage.waitForEvent("download");
    await batchPage.getByTestId("excel-preview-download-btn").click();
    const dl = await dlPromise;
    const dlFile = await dl.path();
    expect(dlFile).toBeTruthy();
    const hdrBytes = fs.readFileSync(dlFile!).subarray(0, 2).toString("utf-8");
    expect(hdrBytes).toBe("PK");
    await batchPage.close();
  } finally {
    fs.rmSync(batchRoot, { recursive: true, force: true });
  }
});

test("Fresh Draft Isolation, Redo Validation with Input Change & Refresh Cache", async ({ page }) => {
  const workRoot = path.join(REPO_ROOT, "runs", `_pw_redo_${Date.now()}`);
  const srcCsv = path.join(workRoot, "src.csv");
  const tgtCsv = path.join(workRoot, "tgt.csv");
  writeCsv(srcCsv, ["ORDER_ID", "AMOUNT"], [
    ["O-1", "100.00"],
    ["O-2", "200.00"],
  ]);
  writeCsv(tgtCsv, ["ORDER_ID", "AMOUNT"], [
    ["O-1", "100.00"],
    ["O-2", "299.00"],
  ]);

  try {
    await page.addInitScript(() => {
      window.localStorage.setItem("reconforge_onboarding_done", "1");
      window.localStorage.setItem("reconforge_theme_mode", "light");
    });
    await page.goto("/");
    await page.getByTestId("nav-setup").click();

    await page.getByTestId("mode-single").click();
    await page.getByTestId("run-name-input").fill("E2E Redo Baseline Run");
    await page.getByTestId("source-path-input").fill(srcCsv);
    await page.getByTestId("target-path-input").fill(tgtCsv);
    await page.getByTestId("inspect-inputs-btn").click();
    await expect(page.getByTestId("single-inspection-panel")).toContainText("ORDER_ID");

    await page.getByTestId("wizard-step-5").click();
    const [tabA] = await Promise.all([
      page.context().waitForEvent("page"),
      page.getByTestId("launch-run-btn").click(),
    ]);
    await tabA.waitForLoadState("domcontentloaded");
    await expect(tabA).toHaveURL(/\/validation-runs\/run_/);
    const tabAUrl = tabA.url();
    await expect(tabA.getByTestId("redo-validation-btn")).toBeVisible({ timeout: 30_000 });
    await expect(tabA.getByTestId("excel-grid-viewport")).toContainText("VALUE_MISMATCH");

    // 1. Verify clicking New Validation on main tab creates an isolated empty draft
    await page.getByTestId("nav-setup").click();
    await expect(page.getByTestId("run-name-input")).toHaveValue("");
    await expect(page.getByTestId("source-path-input")).toHaveValue("");
    await expect(page.getByTestId("target-path-input")).toHaveValue("");
    await expect(page.getByTestId("wizard-step-indicator")).toHaveText("Step 1 of 5");

    // 2. Fix tgt.csv on disk and redo Run A cleanly via History -> Redo -> opens Run B in its own Tab B
    writeCsv(tgtCsv, ["ORDER_ID", "AMOUNT"], [
      ["O-1", "100.00"],
      ["O-2", "200.00"],
    ]);
    await page.getByTestId("nav-history").click();
    const runARow = page.getByTestId("history-runs-table").locator("tr", { hasText: "E2E Redo Baseline Run" }).first();
    const [tabAReopen] = await Promise.all([
      page.context().waitForEvent("page"),
      runARow.getByRole("button", { name: /^Open/i }).click(),
    ]);
    await tabAReopen.waitForLoadState("domcontentloaded");
    await expect(tabAReopen).toHaveURL(tabAUrl);
    await expect(tabAReopen.getByTestId("redo-validation-btn")).toBeVisible({ timeout: 20_000 });
    await tabAReopen.getByTestId("redo-validation-btn").click();

    await expect(tabAReopen.getByTestId("redo-validation-modal")).toBeVisible();
    await expect(tabAReopen.getByTestId("redo-changes-banner")).toContainText("tgt.csv");
    const [tabB] = await Promise.all([
      page.context().waitForEvent("page"),
      tabAReopen.getByTestId("redo-start-fresh-btn").click(),
    ]);
    await tabB.waitForLoadState("domcontentloaded");
    await expect(tabB).toHaveURL(/\/validation-runs\/run_/);
    expect(tabB.url()).not.toBe(tabAUrl);

    // 3. Concurrent Run Tab isolation: Run B PASS (Vertical layout), while original Tab A remains MISMATCH (Horizontal layout), AND refreshing Tab A reloads Run A!
    await expect(tabB.getByTestId("lineage-parent-link")).toBeVisible({ timeout: 30_000 });
    await expect(tabB.getByTestId("redo-validation-btn")).toBeVisible({ timeout: 30_000 });
    await expect(tabB.getByTestId("run-summary-match-rate")).toHaveText("100.00%");
    await tabB.getByTestId("excel-layout-vertical").click();
    await expect(tabB.getByTestId("excel-comparison-panes")).toHaveAttribute("data-layout", "vertical");

    // Tab A still has Run A's URL, Horizontal layout, and VALUE_MISMATCH even after refreshing!
    await expect(tabA.getByTestId("excel-comparison-panes")).toHaveAttribute("data-layout", "horizontal");
    await tabA.reload();
    await expect(tabA.getByTestId("run-summary-match-rate")).toHaveText("50.00%", { timeout: 20_000 });
    await expect(tabA.getByTestId("excel-grid-viewport")).toContainText("VALUE_MISMATCH");

    // 4. Refresh Cache updates Settings state while preserving all persisted runs
    await page.getByTestId("refresh-cache-btn").click();
    await expect(page.getByTestId("toast-notification")).toContainText("refreshed");
    await page.getByTestId("nav-settings").click();
    await expect(page.getByTestId("settings-cache-status")).toContainText("Stale temp dirs cleaned");
    await page.getByTestId("nav-history").click();
    await expect(page.getByTestId("history-runs-table")).toContainText("E2E Redo Baseline Run");

    // 5. Historical input file removed after run -> Run B preserves recorded metadata and reports "Unavailable now"
    fs.rmSync(workRoot, { recursive: true, force: true });
    await tabB.reload();
    await expect(tabB.getByTestId("input-availability-warning")).toBeVisible({ timeout: 20_000 });
    await expect(tabB.getByTestId("input-summary-table")).toContainText("tgt.csv");
    await expect(tabB.getByTestId("input-summary-table")).toContainText("Unavailable now");

    // 6. Graceful popup-blocker fallback when opening a run
    await page.evaluate(() => {
      (window as unknown as { __origOpen: typeof window.open }).__origOpen = window.open;
      window.open = () => null;
    });
    await runARow.getByRole("button", { name: /^Open/i }).click();
    await expect(page.getByTestId("popup-blocked-run-banner")).toBeVisible();
    await expect(page.getByTestId("open-results-tab-link")).toHaveAttribute("target", "_blank");
    await expect(page.getByTestId("open-results-tab-link")).toHaveAttribute("rel", /noopener/);

    await tabA.close();
    await tabAReopen.close();
    await tabB.close();
  } finally {
    fs.rmSync(workRoot, { recursive: true, force: true });
  }
});
