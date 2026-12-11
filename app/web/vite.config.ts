import react from "@vitejs/plugin-react";
import { defineConfig, type PluginOption } from "vite";

// `npm run dev` proxies /api to the FastAPI backend on :8000. `npm run dev:mock` (VITE_MOCK=1, dev server only)
// serves a mock API instead (dev-mock.ts), for working on the page without the backend. The build never includes
// the mock: it is imported only here, only when serving with VITE_MOCK=1.
export default defineConfig(async ({ command }) => {
  const mock = command === "serve" && process.env.VITE_MOCK === "1";
  const plugins: PluginOption[] = [react()];
  if (mock) {
    const { mockApi } = await import("./dev-mock.ts");
    plugins.push(mockApi());
  }
  return {
    base: "./", // relative asset paths: the page works wherever it is served from
    plugins,
    build: { outDir: "dist", emptyOutDir: true },
    server: {
      port: 5173,
      proxy: mock ? undefined : { "/api": "http://localhost:8000" },
    },
  };
});
