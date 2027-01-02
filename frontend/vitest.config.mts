import { fileURLToPath } from "node:url";
import { defineConfig } from "vitest/config";

/**
 * Housekeeping H8 - test config.
 *
 * `.mts` rather than `.ts`: this package is CommonJS, and Vite loads the config
 * natively, so an ESM config file has to say so in its extension.
 *
 * The test runner compiles JSX for static component render tests.
 */
export default defineConfig({
  oxc: { jsx: { runtime: "automatic" } },
  resolve: { alias: { "@": fileURLToPath(new URL(".", import.meta.url)) } },
  test: {
    include: ["**/*.test.ts", "**/*.test.tsx"],
  },
});
