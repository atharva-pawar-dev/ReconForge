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
  await expect(page.getByText(`Saved profile "${profileName}"`)).toBeVisible();

  // 5 & 6. Start real 8-feed batch run and await completion
  await page.getByTestId("rule-studio-launch-btn").click();
  await expect(page.getByTestId("run-workspace-page")).toBeVisible();

  const scorecard = page.getByTestId("batch-scorecard-table");
  await expect(scorecard).toBeVisible({ timeout: 45_000 });
  await expect(page.getByTestId("scorecard-feed-Orders")).toContainText("PASS");
  await expect(page.getByTestId("scorecard-feed-Invoices")).toContainText("FAIL");

  // 7 & 8. Select Invoices feed with known 1.18x drift and exercise server-side virtualized diff filters
  await page.getByTestId("scorecard-feed-Invoices").click();
  await expect(page.getByTestId("virtualized-diff-explorer")).toBeVisible();
  await expect(page.getByTestId("diff-total-count")).toHaveText("50");

  await page.getByTestId("diff-status-filter").selectOption("VALUE_MISMATCH");
  await page.getByTestId("diff-column-filter").selectOption("GROSS_AMOUNT");
  await page.getByTestId("failing-cols-only-toggle").check();

  await page.getByTestId("diff-pk-search").fill("INV-50002");
  await page.getByTestId("diff-pk-submit").click();
  await expect(page.getByTestId("diff-total-count")).toHaveText("1");
  await expect(page.getByTestId("diff-virtual-viewport")).toContainText("INV-50002");
  await expect(page.getByTestId("diff-virtual-viewport")).toContainText("[MISMATCH]");

  // 9. Open Drift Diagnostics and Control Totals
  await page.getByTestId("pair-tab-diagnostics").click();
  const diagPanel = page.getByTestId("diagnostics-panel");
  await expect(diagPanel).toContainText("CONSTANT_MULTIPLIER");
  await expect(diagPanel).toContainText("GROSS_AMOUNT");

  await page.getByTestId("pair-tab-totals").click();
  const totalsPanel = page.getByTestId("control-totals-panel");
  await expect(totalsPanel).toContainText("GROSS_AMOUNT");

  // 10. Download & verify real Excel workbook, JSON summary, Audit HTML, and full Parquet diffs
  for (const testId of [
    "download-master_excel",
    "pair-download-pair_excel",
    "pair-download-summary_json",
    "pair-download-audit_html",
    "pair-download-full_diffs_parquet",
  ]) {
    const dlPromise = page.waitForEvent("download");
    await page.getByTestId(testId).click();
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
