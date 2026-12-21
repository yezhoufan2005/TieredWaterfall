import { defineConfig } from '@playwright/test'

export default defineConfig({
  testDir: './e2e',
  use: {
    baseURL: process.env.TW_BASE_URL || 'http://127.0.0.1:8080',
    channel: process.env.CI ? 'chromium' : 'chrome',
    viewport: { width: 1366, height: 768 },
  },
})
