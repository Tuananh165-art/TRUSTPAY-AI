import path from "node:path";
import { defineConfig } from "vitest/config";
import react from "@vitejs/plugin-react";

export default defineConfig({
  plugins: [react()],
  test: {
    environment: "jsdom",
    globals: true,
    include: [
      "__tests__/**/*.test.{ts,tsx}",
      "tests/**/*.test.{ts,tsx}",
      "src/**/*.test.{ts,tsx}",
    ],
  },
  resolve: {
    alias: {
      "@": path.resolve(__dirname, "./src"),
      "@trustpay/contracts": path.resolve(
        __dirname,
        "../../packages/contracts/ts/index.ts",
      ),
    },
  },
});
