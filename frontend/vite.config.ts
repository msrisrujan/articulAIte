/// <reference types="vitest/config" />
import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
import tailwindcss from "@tailwindcss/vite";
import { fileURLToPath, URL } from "node:url";

// Same-origin dev setup: the UI calls /api/* and Vite proxies to the local backend.
// The ports can be moved (the browser tests use their own pair so they never collide
// with a running `make dev`).
const uiPort = Number(process.env.ARTICULAITE_UI_PORT ?? 5173);
const apiPort = Number(process.env.ARTICULAITE_API_PORT ?? 8765);

export default defineConfig({
  plugins: [react(), tailwindcss()],
  resolve: {
    alias: { "@": fileURLToPath(new URL("./src", import.meta.url)) },
  },
  build: {
    // The page policy allows fonts from this app's own address only (no data: URLs).
    assetsInlineLimit: (file: string) => (file.endsWith(".woff2") ? false : undefined),
  },
  server: {
    host: "127.0.0.1",
    port: uiPort,
    strictPort: true,
    proxy: {
      "/api": { target: `http://127.0.0.1:${apiPort}`, changeOrigin: false },
    },
  },
  test: {
    environment: "jsdom",
    setupFiles: ["src/test-setup.ts"],
    globals: false,
    include: ["src/**/*.test.{ts,tsx}"],
  },
});
