import react from '@vitejs/plugin-react'
import { defineConfig } from 'vitest/config'

// The built site is served by the C# API, so both live at one address.
export default defineConfig({
  plugins: [react()],
  build: { outDir: '../api/HousePrices.Api/wwwroot', emptyOutDir: true },
  server: { proxy: { '/api': 'http://localhost:5199' } },
  test: { environment: 'jsdom', globals: true, setupFiles: ['./src/setup-tests.ts'] },
})
