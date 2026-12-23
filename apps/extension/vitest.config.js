import { defineConfig } from "vitest/config";

export default defineConfig({
  test: {
    environment: "jsdom",
    include: ["src/**/*.test.ts"],
    coverage: {
      provider: "v8",
      include: ["src/**/*.ts"],
      exclude: ["src/**/*.test.ts", "src/browser.d.ts", "src/popup.ts"],
      reporter: ["text"],
      thresholds: { lines: 90, functions: 90, branches: 80, statements: 90 },
    },
  },
});
