import { defineConfig, devices } from '@playwright/test'

// TS-05 (AGN-DOC-22 §5): one journey per use-case group against the real stack through the gateway: the
// production build served by `vite preview`, which proxies /api and /ws to Kong (vite.config.ts). Every journey
// runs in English and one other language, at 360 px and on desktop. Start and seed the stack first:
//   docker compose -f infrastructure/compose/docker-compose.yml --profile all up -d
//   .venv/bin/python tools/seed_dev.py
//   cd frontend && npx playwright test -c playwright.live.config.ts
export default defineConfig({
  testDir: 'e2e/live',
  fullyParallel: false, // journeys share seeded accounts (one chat thread, one dealer)
  workers: 1,
  timeout: 180_000,
  expect: { timeout: 30_000 },
  retries: 0,
  reporter: process.env.CI ? [['github'], ['html', { open: 'never' }]] : 'list',
  use: {
    baseURL: 'http://localhost:4174',
    trace: 'retain-on-failure',
    serviceWorkers: 'block',
    permissions: ['microphone', 'geolocation'],
    geolocation: { latitude: 13.137, longitude: 78.129 }, // Kolar, where the seeded dealer and prices are
  },
  projects: [
    { name: 'mobile-360', use: { ...devices['Pixel 7'], viewport: { width: 360, height: 780 } } },
    { name: 'desktop', use: { ...devices['Desktop Chrome'], viewport: { width: 1280, height: 860 } } },
  ],
  webServer: {
    command: 'npm run build && npx vite preview --port 4174 --strictPort',
    url: 'http://localhost:4174',
    reuseExistingServer: !process.env.CI,
    timeout: 180_000,
  },
})
