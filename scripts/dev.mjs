import { spawn, spawnSync } from "node:child_process";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const rootDir = path.resolve(__dirname, "..");
const viseronDir = path.join(rootDir, "viseron");

const isWin = process.platform === "win32";
const candidates = [
  process.env.TNS_PYTHON,
  ...(isWin
    ? [
        path.join(rootDir, ".venv", "Scripts", "python.exe"),
        path.join(rootDir, "venv", "Scripts", "python.exe"),
        "python",
        "python3",
      ]
    : [
        path.join(rootDir, ".venv", "bin", "python"),
        path.join(rootDir, "venv", "bin", "python"),
        "python3",
        "python",
      ]),
].filter(Boolean);

function canRunTns(bin) {
  if (bin.includes(path.sep) && !fs.existsSync(bin)) {
    return false;
  }
  const probe = spawnSync(bin, ["-c", "import tornado, yaml"], {
    stdio: "ignore",
  });
  return probe.status === 0;
}

function getLanIp() {
  const nets = os.networkInterfaces();
  for (const entries of Object.values(nets)) {
    for (const net of entries || []) {
      if (net.family === "IPv4" && !net.internal) {
        return net.address;
      }
    }
  }
  return null;
}

const pythonBin = candidates.find(canRunTns);
if (!pythonBin) {
  console.error(
    "[tns] Could not find a working Python interpreter with TNS dependencies installed.\n" +
      "      Set TNS_PYTHON or activate your virtual environment.",
  );
  process.exit(1);
}

const port = process.env.TNS_PORT || "8888";
const lanIp = getLanIp();

const printUrls = () => {
  console.log("");
  console.log("  TNS Surveillance");
  console.log(`  ➜  Local:   http://localhost:${port}/`);
  if (lanIp) {
    console.log(`  ➜  Network: http://${lanIp}:${port}/`);
  }
  console.log("");
};

const extraArgs = process.argv.slice(2);
if (extraArgs.includes("--check")) {
  console.log(`[tns] Resolved Python: ${pythonBin}`);
  console.log(`[tns] Working directory: ${viseronDir}`);
  printUrls();
  process.exit(0);
}

console.log(`[tns] Starting TNS Surveillance via ${pythonBin} -m tns ...`);
printUrls();

const child = spawn(pythonBin, ["-m", "tns", ...extraArgs], {
  cwd: viseronDir,
  stdio: "inherit",
  env: process.env,
});

const forwardSignal = (signal) => {
  if (!child.killed) {
    child.kill(signal);
  }
};

process.on("SIGINT", () => forwardSignal("SIGINT"));
process.on("SIGTERM", () => forwardSignal("SIGTERM"));

child.on("exit", (code, signal) => {
  if (signal) {
    process.kill(process.pid, signal);
    return;
  }
  process.exit(code ?? 0);
});
