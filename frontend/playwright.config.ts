import { defineConfig, devices } from '@playwright/test'

// E2E against the production build with the API mocked in the browser (e2e/mock.ts), at the 360 px floor
// (NFR-PLT-USE-004) and on desktop. Every test also runs an axe WCAG 2.1 AA scan (NFR-PLT-USE-003).
export default defineConfig({
  testDir: 'e2e',
  testIgnore: 'live/**', // the real-stack journeys have their own config (playwright.live.config.ts)
  fullyParallel: true,
  forbidOnly: !!process.env.CI,
  retries: process.env.CI ? 1 : 0,
  reporter: process.env.CI ? [['github'], ['html', { open: 'never' }]] : 'list',
  use: {
    baseURL: 'http://localhost:4173',
    trace: 'retain-on-failure',
    serviceWorkers: 'block', // the PWA worker would answer navigations from its precache and bypass the mocks
    launchOptions: { args: ['--use-fake-ui-for-media-stream', '--use-fake-device-for-media-stream'] },
  },
  projects: [
    { name: 'mobile-360', use: { ...devices['Pixel 7'], viewport: { width: 360, height: 780 } } },
    { name: 'desktop', use: { ...devices['Desktop Chrome'], viewport: { width: 1280, height: 860 } } },
  ],
  webServer: {
    command: 'npm run build && npx vite preview --port 4173 --strictPort',
    url: 'http://localhost:4173',
    reuseExistingServer: !process.env.CI,
    timeout: 180_000,
  },
})
