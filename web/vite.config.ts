/// <reference types="vitest/config" />
import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

// Dev: `npm run dev` proxies /api to the API on :8000 (docker compose), so the browser
// sees one origin, exactly as in production where FastAPI serves the built files.
export default defineConfig({
  plugins: [react()],
  server: { proxy: { "/api": "http://localhost:8000" } },
  test: {
    environment: "jsdom",
    globals: true,
    setupFiles: ["src/test-setup.ts"],
    coverage: {
      include: ["src/**/*.{ts,tsx}"],
      exclude: ["src/main.tsx", "src/test-setup.ts", "src/fixtures.ts", "src/**/*.test.{ts,tsx}"],
      // Same bar as the Python gate.
      thresholds: { lines: 85, branches: 85, functions: 85, statements: 85 },
    },
  },
});
