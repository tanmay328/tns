import fs from "node:fs";
import { createRequire } from "node:module";
import os from "node:os";
import path from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

const frontend = fileURLToPath(new URL("../../viseron/frontend/", import.meta.url)).replaceAll("\\", "/");
const require = createRequire(`${frontend}package.json`);

/** The browser of the PC, or the one that Playwright brings along. */
export async function openBrowser() {
  const { chromium } = require("@playwright/test");
  const options = { args: ["--ignore-gpu-blocklist", "--autoplay-policy=no-user-gesture-required"] };
  for (const channel of ["msedge", "chrome", undefined]) {
    try {
      return await chromium.launch({ ...options, channel });
    } catch (error) {
      if (channel === undefined) throw error;
    }
  }
}

/** The live player of TNS as one script, which defines <selftest-player>. */
export async function bundlePlayer() {
  const { build } = await import(pathToFileURL(`${frontend}node_modules/vite/dist/node/index.js`).href);
  const folder = fs.mkdtempSync(path.join(os.tmpdir(), "tns-selftest-player-"));
  try {
    const entry = path.join(folder, "entry.js");
    fs.writeFileSync(
      entry,
      `import { VideoRTC } from "${frontend}src/components/player/liveplayer/video-rtc.js";
       customElements.define("selftest-player", class extends VideoRTC {});`,
    );
    await build({
      root: frontend,
      configFile: false,
      logLevel: "error",
      resolve: { alias: ["components", "lib", "hooks"].map((name) => ({ find: new RegExp(`^${name}/`), replacement: `${frontend}src/${name}/` })) },
      build: { outDir: folder, emptyOutDir: false, copyPublicDir: false, lib: { entry, formats: ["iife"], name: "SelftestPlayer", fileName: () => "player.js" } },
    });
    return fs.readFileSync(path.join(folder, "player.js"), "utf8");
  } finally {
    fs.rmSync(folder, { recursive: true, force: true });
  }
}
