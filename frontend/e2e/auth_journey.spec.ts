import { expect, test } from "@playwright/test";
import { spawn, type ChildProcess } from "child_process";
import * as fs from "fs";
import * as http from "http";
import * as os from "os";
import * as path from "path";
import { fileURLToPath } from "url";

const REPO_ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..", "..");
const PYTHON_EXE =
  process.platform === "win32"
    ? path.join(REPO_ROOT, ".venv", "Scripts", "python.exe")
    : path.join(REPO_ROOT, ".venv", "bin", "python");

const OP_TOKEN = "playwright-operator-token-0123456789abcdef";
const RO_TOKEN = "playwright-readonly-token-0123456789abcdef";

function startTokenServer(port: number, dataDir: string, runsDir: string): ChildProcess {
  const env = {
    ...process.env,
    RECONFORGE_HOST: "127.0.0.1",
    RECONFORGE_PORT: String(port),
    RECONFORGE_AUTH_MODE: "token",
    RECONFORGE_AUTH_TOKEN: OP_TOKEN,
    RECONFORGE_READONLY_TOKEN: RO_TOKEN,
    RECONFORGE_DATA_ROOT: dataDir,
    RECONFORGE_RUNS_ROOT: runsDir,
  };
  return spawn(
    PYTHON_EXE,
    ["-m", "uvicorn", "backend.app.main:app", "--host", "127.0.0.1", "--port", String(port)],
    { cwd: REPO_ROOT, env, stdio: "pipe" }
  );
}

async function waitForReady(port: number): Promise<void> {
  for (let i = 0; i < 80; i++) {
    const ok = await new Promise<boolean>((resolve) => {
      const req = http.get(`http://127.0.0.1:${port}/api/ready`, (res) => {
        res.resume();
        resolve(res.statusCode === 200);
      });
      req.on("error", () => resolve(false));
      req.setTimeout(1000, () => {
        req.destroy();
        resolve(false);
      });
    });
    if (ok) return;
    await new Promise((r) => setTimeout(r, 200));
  }
  throw new Error(`Token server on port ${port} did not become ready in time.`);
}

async function stopServer(proc: ChildProcess | null): Promise<void> {
  if (!proc || proc.killed) return;
  await new Promise<void>((resolve) => {
    const t = setTimeout(() => {
      try {
        proc.kill("SIGKILL");
      } catch {
        // ignore
      }
      resolve();
    }, 5000);
    proc.once("exit", () => {
      clearTimeout(t);
      resolve();
    });
    try {
      proc.kill("SIGTERM");
    } catch {
      clearTimeout(t);
      resolve();
    }
  });
}

test("Authenticated token-mode full journey: login gate, viewer RBAC, run, diffs, export, history & persistence across server restart", async ({
  page,
}) => {
  const port = 8016;
  const tmpRoot = fs.mkdtempSync(path.join(os.tmpdir(), "reconforge_pw_auth_"));
  const dataDir = path.join(tmpRoot, "data");
  const runsDir = path.join(tmpRoot, "runs");

  let proc: ChildProcess | null = startTokenServer(port, dataDir, runsDir);
  try {
    await waitForReady(port);

    // 1. Open app -> must render login gate and deny unauthenticated API calls
    await page.goto(`http://127.0.0.1:${port}/`);
    await expect(page.getByTestId("operator-login-form")).toBeVisible();
    await expect(page.getByTestId("generate-demo-btn")).toHaveCount(0);

    const unauthStatus = await page.evaluate(async () => {
      const r = await fetch("/api/runs");
      return r.status;
    });
    expect(unauthStatus).toBe(401);

    // 2. Reject invalid credentials cleanly
    await page.getByTestId("login-token-input").fill("invalid-wrong-token-123");
    await page.getByTestId("login-submit-btn").click();
    await expect(page.getByTestId("operator-login-form")).toContainText(/Invalid|401/i);

    // 3. Sign in as read-only viewer -> mutations hidden & blocked server-side (403), then log out
    await page.getByTestId("login-token-input").fill(RO_TOKEN);
    await page.getByTestId("login-submit-btn").click();
    await expect(page.getByTestId("logout-btn")).toContainText("Sign Out (viewer)");
    await expect(page.getByTestId("generate-demo-btn")).toHaveCount(0);

    const viewerMutateStatus = await page.evaluate(async () => {
      const r = await fetch("/api/demo/generate", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: "{}",
      });
      return r.status;
    });
    expect(viewerMutateStatus).toBe(403);

    await page.getByTestId("logout-btn").click();
    await expect(page.getByTestId("operator-login-form")).toBeVisible();

    // 4. Sign in as operator
    await page.getByTestId("login-token-input").fill(OP_TOKEN);
    await page.getByTestId("login-submit-btn").click();
    await expect(page.getByTestId("logout-btn")).toContainText("Sign Out (operator)");
    await expect(page.getByTestId("generate-demo-btn")).toBeVisible();

    // 5. Generate demo files, configure rules, execute reconciliation (opens run-specific browser tab)
    await page.getByTestId("generate-demo-btn").click();
    await expect(page.getByTestId("folder-pairing-table")).toBeVisible({ timeout: 25_000 });
    await page.getByTestId("open-rule-studio-btn").click();
    await page.getByTestId("abs-tol-input").fill("0.001");
    const [runPage] = await Promise.all([
      page.context().waitForEvent("page"),
      page.getByTestId("rule-studio-launch-btn").click(),
    ]);
    await runPage.waitForLoadState("domcontentloaded");
    await expect(runPage).toHaveURL(/\/validation-runs\/run_/);

    // 6. Inspect results scorecard and Invoices Excel output workbook inside the run tab
    await expect(runPage.getByTestId("batch-scorecard-table")).toBeVisible({ timeout: 45_000 });
    await runPage.getByTestId("scorecard-feed-Invoices").click();
    await expect(runPage.getByTestId("pair-excel-preview")).toBeVisible();
    await expect(runPage.getByTestId("excel-pair-banner")).toContainText("Invoices");
    await expect(runPage.getByTestId("excel-grid-viewport")).toContainText("VALUE_MISMATCH");

    // 7. Export audit HTML report from Schema & Exports tab
    await runPage.getByTestId("pair-tab-schema_artifacts").click();
    const dlPromise = runPage.waitForEvent("download");
    await runPage.getByTestId("pair-download-audit_html").click();
    const download = await dlPromise;
    const dlPath = await download.path();
    expect(dlPath).toBeTruthy();
    expect(fs.readFileSync(dlPath!, "utf-8")).toContain("ReconForge Reconciliation Audit Record");
    await runPage.close();

    // 8. Navigate to run history
    await page.getByTestId("nav-history").click();
    await expect(page.getByTestId("history-runs-table")).toContainText("8-Feed Migration Chaos Demo UAT");

    // 9. Restart backend process cleanly and verify persisted history & diff data survive restart!
    await stopServer(proc);
    proc = startTokenServer(port, dataDir, runsDir);
    await waitForReady(port);

    await page.reload();
    await expect(page.getByTestId("logout-btn")).toContainText("Sign Out (operator)");
    await page.getByTestId("nav-history").click();
    await expect(page.getByTestId("history-runs-table")).toContainText("8-Feed Migration Chaos Demo UAT");
  } finally {
    await stopServer(proc);
    fs.rmSync(tmpRoot, { recursive: true, force: true });
  }
});
