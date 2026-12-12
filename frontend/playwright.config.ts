import { defineConfig } from "@playwright/test";

export default defineConfig({
  testDir: "./e2e",
  timeout: 90_000,
  expect: {
    timeout: 15_000,
  },
  fullyParallel: false,
  workers: 1,
  use: {
    baseURL: "http://127.0.0.1:8015",
    headless: true,
    acceptDownloads: true,
    viewport: { width: 1440, height: 900 },
  },
  webServer: {
    command:
      process.platform === "win32"
        ? ".venv\\Scripts\\python.exe -m uvicorn backend.app.main:app --host 127.0.0.1 --port 8015"
        : ".venv/bin/python -m uvicorn backend.app.main:app --host 127.0.0.1 --port 8015",
    cwd: "..",
    url: "http://127.0.0.1:8015/api/ready",
    reuseExistingServer: false,
    timeout: 30_000,
    env: {
      RECONFORGE_HOST: "127.0.0.1",
      RECONFORGE_PORT: "8015",
    },
  },
});
