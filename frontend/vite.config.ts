import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// The build goes inside the Python package, where `skf ui` serves it.
// `npm run dev` proxies the API to a running `skf ui --port 8000`: open the
// page `skf ui` prints once to read the session token, then use the dev server
// with ?token=<token> in the address.
export default defineConfig({
  plugins: [react()],
  base: "./",
  build: {
    outDir: "../src/skf/web/static",
    emptyOutDir: true,
    assetsDir: "assets",
    chunkSizeWarningLimit: 1000,
  },
  server: {
    proxy: {
      "/api": {
        target: "http://127.0.0.1:8000",
        changeOrigin: true,
        // skf ui accepts only its own host and origin: the proxy speaks for the page.
        headers: { origin: "http://127.0.0.1:8000" },
      },
    },
  },
});
