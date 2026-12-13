import { defineConfig } from '@playwright/test'

export default defineConfig({
  testDir: 'studio',
  testMatch: 'studio.spec.ts',
  outputDir: 'outputs/studio/browser-tests',
  use: { baseURL: 'http://127.0.0.1:18765', channel: 'chrome', viewport: { width: 1280, height: 800 } },
  webServer: {
    command: '"$HOME/.codex/venvs/agent-sprite-forge/bin/forge-python" studio/test_host.py',
    url: 'http://127.0.0.1:18765',
    stderr: 'ignore',
  },
})
