import {defineConfig} from "vite";
import react from "@vitejs/plugin-react";

// The app is served by `rein preview` at /app/. `npm run dev` is only for
// working on the frontend; it proxies the API to a running preview server.
export default defineConfig({
  plugins: [react()],
  base: "/app/",
  server: {
    port: 1420,
    strictPort: true,
    fs: {allow: [".."]},
    proxy: {
      "/api": "http://127.0.0.1:8765",
      "/preview.mp4": "http://127.0.0.1:8765",
      "/poster.jpg": "http://127.0.0.1:8765",
    },
  },
  resolve: {
    dedupe: ["react", "react-dom", "remotion"],
  },
  build: {
    outDir: "../src/rein/app_dist",
    emptyOutDir: true,
  },
});
