import { expect, test } from "@playwright/test";
import * as fs from "fs";

test("Complete end-to-end 8-feed migration UAT workflow: demo -> inspect -> rules/profile -> live run -> virtualized diffs -> diagnostics/totals -> artifact downloads -> history", async ({
  page,
}) => {
  // 1. Open production bundle served by FastAPI
  await page.goto("/");
  await expect(page.getByTestId("local-processing-indicator")).toContainText("LOCAL PROCESSING • 127.0.0.1");
  await expect(page.getByTestId("backend-ready-indicator")).toContainText("Ready");

  // 2 & 3. Generate 8-feed demo and verify interactive pair mapping table
  await page.getByTestId("generate-demo-btn").click();
  const pairTable = page.getByTestId("folder-pairing-table");
  await expect(pairTable).toBeVisible({ timeout: 25_000 });
  await expect(pairTable).toContainText("Proposed Feed Pair Mapping (8 active of 8)");
  await expect(pairTable).toContainText("Legacy_Archive_Audit_2025.csv");

  // 4 & 11a. Open Rule Studio, adjust tolerance, and save a reusable profile
  await page.getByTestId("open-rule-studio-btn").click();
  await expect(page.getByTestId("rule-studio-page")).toBeVisible();
  await page.getByTestId("abs-tol-input").fill("0.0001");

  const profileName = `UAT Cycle Profile ${Date.now()}`;
  await page.getByTestId("quick-profile-name").fill(profileName);
  await page.getByTestId("quick-save-profile-btn").click();
  await expect(page.getByTestId("rule-studio-page").getByText(`Saved profile "${profileName}"`)).toBeVisible();

  // 5 & 6. Start real 8-feed batch run -> opens in its own browser tab (/validation-runs/<run_id>)
  const [runPage] = await Promise.all([
    page.context().waitForEvent("page"),
    page.getByTestId("rule-studio-launch-btn").click(),
  ]);
  await runPage.waitForLoadState("domcontentloaded");
  await expect(runPage).toHaveURL(/\/validation-runs\/run_/);
  await expect(runPage.getByTestId("run-workspace-page")).toBeVisible();
  await expect(runPage.getByTestId("run-summary-section")).toBeVisible();
  await expect(runPage.getByTestId("input-summary-section")).toBeVisible();

  const scorecard = runPage.getByTestId("batch-scorecard-table");
  await expect(scorecard).toBeVisible({ timeout: 45_000 });
  await expect(runPage.getByTestId("scorecard-feed-Orders")).toContainText("PASS");
  await expect(runPage.getByTestId("scorecard-feed-Invoices")).toContainText("FAIL");

  // 7 & 8. Select Invoices feed and exercise Horizontal/Vertical Excel Preview, filters & sheet tabs
  await runPage.getByTestId("scorecard-feed-Invoices").click();
  await expect(runPage.getByTestId("pair-excel-preview")).toBeVisible();
  await expect(runPage.getByTestId("excel-pair-banner")).toContainText("Invoices");
  await expect(runPage.getByTestId("excel-total-count")).toContainText("Showing");
  await expect(runPage.getByTestId("excel-comparison-panes")).toHaveAttribute("data-layout", "horizontal");

  await runPage.getByTestId("excel-failures-only-toggle").click();
  await runPage.getByTestId("excel-status-filter").selectOption("VALUE_MISMATCH");
  await runPage.getByTestId("excel-search-input").fill("INV-50002");
  await runPage.getByTestId("excel-search-btn").click();
  await expect(runPage.getByTestId("excel-total-count")).toContainText("1 / 1 rows");
  await expect(runPage.getByTestId("excel-grid-viewport")).toContainText("INV-50002");
  await expect(runPage.getByTestId("excel-grid-viewport")).toContainText("VALUE_MISMATCH");

  // Toggle Horizontal -> Vertical preserves filter & search without losing run/pair
  await runPage.getByTestId("excel-layout-vertical").click();
  await expect(runPage.getByTestId("excel-comparison-panes")).toHaveAttribute("data-layout", "vertical");
  await expect(runPage.getByTestId("excel-total-count")).toContainText("1 / 1 rows");
  await expect(runPage.getByTestId("excel-grid-viewport")).toContainText("INV-50002");

  await runPage.getByTestId("excel-sheet-tab-Summary").click();
  await expect(runPage.getByTestId("excel-grid-viewport")).toContainText("Invoices");

  // 9. Open Drift Diagnostics and Control Totals
  await runPage.getByTestId("pair-tab-diagnostics").click();
  const diagPanel = runPage.getByTestId("diagnostics-panel");
  await expect(diagPanel).toContainText("CONSTANT_MULTIPLIER");
  await expect(diagPanel).toContainText("GROSS_AMOUNT");

  await runPage.getByTestId("pair-tab-totals").click();
  const totalsPanel = runPage.getByTestId("control-totals-panel");
  await expect(totalsPanel).toContainText("GROSS_AMOUNT");

  // 10. Open Schema & Exports tab and download & verify Master + Pair artifacts
  await runPage.getByTestId("pair-tab-schema_artifacts").click();
  await expect(runPage.getByTestId("schema-exports-panel")).toBeVisible();
  for (const testId of [
    "download-master_excel",
    "pair-download-pair_excel",
    "pair-download-summary_json",
    "pair-download-audit_html",
    "pair-download-full_diffs_parquet",
  ]) {
    const dlPromise = runPage.waitForEvent("download");
    await runPage.getByTestId(testId).click();
    const download = await dlPromise;
    const savedPath = await download.path();
    expect(savedPath).toBeTruthy();
    const stat = fs.statSync(savedPath!);
    expect(stat.size).toBeGreaterThan(100);

    if (testId === "pair-download-audit_html") {
      const htmlText = fs.readFileSync(savedPath!, "utf-8");
      expect(htmlText).toContain("ReconForge Reconciliation Audit Record");
      expect(htmlText).toContain("CONSTANT_MULTIPLIER");
    }
    if (testId === "pair-download-summary_json") {
      const parsed = JSON.parse(fs.readFileSync(savedPath!, "utf-8"));
      expect(parsed.feed_name).toBe("Invoices");
      expect(parsed.metrics.value_mismatch).toBe(50);
    }
  }
  await runPage.close();

  // 11b. Open Saved Profiles page and apply profile
  await page.getByTestId("nav-profiles").click();
  await expect(page.getByTestId("profiles-page")).toBeVisible();
  const profCard = page.getByTestId(`profile-card-${profileName}`);
  await expect(profCard).toBeVisible();
  await profCard.getByRole("button", { name: /Apply to Job/i }).click();
  await expect(page.getByTestId("rule-studio-page")).toBeVisible();

  // 12. Open UAT History & Trends and verify run record + match-rate trend chart
  await page.getByTestId("nav-history").click();
  await expect(page.getByTestId("history-trends-page")).toBeVisible();
  await expect(page.getByTestId("match-rate-trend-chart")).toBeVisible();
  await expect(page.getByTestId("history-runs-table")).toContainText("8-Feed Migration Chaos Demo UAT");
});
