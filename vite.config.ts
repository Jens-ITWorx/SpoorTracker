import { defineConfig, loadEnv, type ProxyOptions } from "vite";
import react from "@vitejs/plugin-react-swc";
import path from "path";
import { resolveMapConfig } from "./src/lib/map-config";

// Transitieve dependencies die uitsluitend via recharts binnenkomen (pnpm why).
const CHART_ONLY_DEPS =
  /[\\/]node_modules[\\/](lodash|decimal\.js-light|react-smooth|victory-vendor|eventemitter3|fast-equals|tiny-invariant)[\\/]/;

export default defineConfig(({ mode }) => {
  const environment = { ...loadEnv(mode, process.cwd(), ""), ...process.env };
  resolveMapConfig(environment);

  // Local dev default. LAN/IP targets belong in local .env.local, not repo defaults.
  const proxyTarget = environment.VITE_PROXY_TARGET || "http://127.0.0.1:8501";
  const wsTarget = proxyTarget.replace(/^http/i, "ws");
  const proxy = {
    "/api": {
      target: proxyTarget,
      changeOrigin: true,
      secure: false,
      configure: (server) => {
        server.on("error", (err) => {
          if ((err as NodeJS.ErrnoException).code === "ECONNREFUSED") {
            console.warn(`[proxy:/api] Backend niet bereikbaar op ${proxyTarget}. Controleer of de backend draait.`);
          } else {
            console.warn("[proxy:/api]", err.message);
          }
        });
      },
    },
    "/health": {
      target: proxyTarget,
      changeOrigin: true,
      secure: false,
      configure: (server) => {
        server.on("error", (err) => {
          if ((err as NodeJS.ErrnoException).code === "ECONNREFUSED") {
            console.warn(`[proxy:/health] Backend niet bereikbaar op ${proxyTarget}`);
          }
        });
      },
    },
    "/ws": {
      target: wsTarget,
      ws: true,
      changeOrigin: true,
      secure: false,
      configure: (server) => {
        server.on("error", (err) => {
          if ((err as NodeJS.ErrnoException).code === "ECONNREFUSED") {
            console.warn(`[proxy:/ws] Backend WS niet bereikbaar op ${wsTarget}`);
          }
        });
      },
    },
  } satisfies Record<string, string | ProxyOptions>;

  return ({
  server: {
    host: "::",
    port: 8080,
    proxy,
  },
  // Playwright uses the production build through Vite preview. Keeping the
  // same proxy contract here avoids source-tree file watchers in CI and makes
  // browser tests exercise the artifact that is actually shipped.
  preview: {
    host: "::",
    port: 8080,
    proxy,
  },
  build: {
    outDir: ".vite-build",
    target: "es2020",
    cssCodeSplit: true,
    sourcemap: false,
    chunkSizeWarningLimit: 850,
    rollupOptions: {
      output: {
        manualChunks(id) {
          if (!id.includes("node_modules")) return undefined;
          if (id.includes("lucide-react")) return "icons";
          if (id.includes("date-fns")) return "date-utils";
          // recharts en de pakketten die enkel recharts gebruikt, zodat ze niet
          // in het bij opstart geladen "vendor"-chunk belanden.
          if (id.includes("recharts") || id.includes("d3-") || CHART_ONLY_DEPS.test(id)) return "charts";
          if (id.includes("leaflet")) return "map-vendor";
          if (id.includes("@radix-ui") || id.includes("cmdk") || id.includes("vaul")) return "ui-vendor";
          if (id.includes("@tanstack/react-query") || id.includes("zustand")) return "state-vendor";
          return "vendor";
        },
      },
    },
  },
  optimizeDeps: {
    include: ["react", "react-dom", "react-router-dom", "@tanstack/react-query", "recharts", "leaflet"],
  },
  plugins: [react()],
  resolve: {
    alias: {
      "@": path.resolve(__dirname, "./src"),
    },
  },
  });
});
