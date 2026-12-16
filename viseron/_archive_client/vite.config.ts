/// <reference types="vitest" />
/// <reference types="vite/client" />
/// <reference types="vite-plugin-svgr/client" />
import react from "@vitejs/plugin-react";
import { resolve } from "path";
import { defineConfig, loadEnv } from "vite";
import svgr from "vite-plugin-svgr";

import { mockServiceWorkerPlugin } from "./vite-plugins/mockServiceWorker.ts";

const proxyOptions = {
  changeOrigin: true,
};

export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, process.cwd(), "");

  return {
    appType: "mpa",
    base: "./", // Use relative paths for assets to support any subpath
    plugins: [
      react(),
      svgr(),
      // Only the mocked demo build ships the MSW service worker.
      mockServiceWorkerPlugin(
        env.VITE_MOCK_API === "true",
        import.meta.dirname,
      ),
    ],
    resolve: {
      tsconfigPaths: true,
      alias: {
        // monaco-editor 0.56 remapped its `exports` so the legacy
        // `monaco-editor/esm/vs/*` paths no longer resolve. monaco-worker-manager
        // (a transitive dependency of monaco-yaml) is unmaintained and still
        // imports the old path, so map it to the current one.
        "monaco-editor/esm/vs/editor/editor.worker.js":
          "monaco-editor/editor/editor.worker.js",
      },
    },
    optimizeDeps: {
      entries: ["index.html", "src/**/*.{ts,tsx}"],
      // Pre-bundle core packages without forcing full @carbon/icons-react barrel
      include: [
        "react",
        "react-dom",
        "react-router-dom",
        "@mui/material",
        "@tanstack/react-query",
        "axios",
        "zustand",
        "dayjs",
        "monaco-yaml/yaml.worker.js",
        "monaco-editor/editor/editor.worker.js",
      ],
    },
    legacy: {
      // Vite 8 switched to Node-style CJS interop, so a default import of a
      // CommonJS package now yields `module.exports` instead of its `default`
      // property. `@jy95/material-ui-image` and `react-lazyload` are CJS-only
      // and export via `exports.default`, so they render as objects without
      // the pre-Vite 8 interop.
      inconsistentCjsInterop: true,
    },
    build: {
      rollupOptions: {
        input: {
          main: resolve(import.meta.dirname, "index.html"),
          404: resolve(import.meta.dirname, "404.html"),
        },
      },
    },
    server: {
      watch: {
        ignored: [
          "**/dist/**",
        ],
      },
      proxy: {
        "/api/ws": {
          ws: true,
          target: `ws://${
            env.VITE_PROXY_HOST ? env.VITE_PROXY_HOST : "127.0.0.1:8888"
          }`,
          changeOrigin: true,
        },
        "/api": {
          target: `http://${
            env.VITE_PROXY_HOST ? env.VITE_PROXY_HOST : "127.0.0.1:8888"
          }`,
          ...proxyOptions,
        },
        "/websocket": {
          target: `ws://${
            env.VITE_PROXY_HOST ? env.VITE_PROXY_HOST : "127.0.0.1:8888"
          }`,
          ws: true,
          ...proxyOptions,
        },
        "/files": {
          target: `http://${
            env.VITE_PROXY_HOST ? env.VITE_PROXY_HOST : "127.0.0.1:8888"
          }`,
          ...proxyOptions,
        },
        "/file/": {
          target: `http://${
            env.VITE_PROXY_HOST ? env.VITE_PROXY_HOST : "127.0.0.1:8888"
          }`,
          ...proxyOptions,
        },
        "/live": {
          ws: true,
          target: `ws://${
            env.VITE_PROXY_HOST ? env.VITE_PROXY_HOST : "127.0.0.1:8888"
          }`,
          changeOrigin: true,
        },
        "^/[^/]+/mjpeg-stream": {
          target: `http://${
            env.VITE_PROXY_HOST ? env.VITE_PROXY_HOST : "127.0.0.1:8888"
          }`,
          changeOrigin: true,
        },
      },
    },
    test: {
      globals: true,
      environment: "jsdom",
      setupFiles: "tests/setupTests.ts",
      include: ["tests/**/*.test.ts", "tests/**/*.test.tsx"],
      testTimeout: 30000,
      // Disable Node's own Web Storage so jsdom owns localStorage again
      execArgv: ["--no-experimental-webstorage"],
    },
  };
});
