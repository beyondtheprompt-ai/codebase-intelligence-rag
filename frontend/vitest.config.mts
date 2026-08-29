import { defineConfig } from "vitest/config";

/**
 * Housekeeping H8 - test config.
 *
 * `.mts` rather than `.ts`: this package is CommonJS, and Vite loads the config
 * natively, so an ESM config file has to say so in its extension.
 *
 * Only pure-logic modules are tested, so no JSX transform is configured. If a
 * component ever needs rendering, tsconfig.json sets `jsx: "preserve"` for the
 * Next build and the transform must be overridden here, not there.
 */
export default defineConfig({
  test: {
    include: ["**/*.test.ts", "**/*.test.tsx"],
  },
});
