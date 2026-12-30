import { spawn, spawnSync } from "node:child_process";
import fs from "node:fs";
import net from "node:net";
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

/**
 * Resolve to true if something is already accepting TCP connections on
 * host:port. Used to refuse a second launch: two TNS instances collide on the
 * internal multiprocessing-manager socket, which crash-loops with WinError
 * 10048 and leaves the UI half-broken (web server up, storage/cameras dead).
 */
function checkPortInUse(host, port, timeoutMs = 800) {
  return new Promise((resolve) => {
    const socket = new net.Socket();
    let settled = false;
    const done = (inUse) => {
      if (settled) return;
      settled = true;
      socket.destroy();
      resolve(inUse);
    };
    socket.setTimeout(timeoutMs);
    socket.once("connect", () => done(true));
    socket.once("timeout", () => done(false));
    socket.once("error", () => done(false));
    socket.connect(port, host);
  });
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

// Double-launch guard: refuse to start if TNS already owns the port. A second
// `npm run dev` on top of a running instance makes the two fight over the
// internal multiprocessing-manager socket (WinError 10048 crash loop). The
// in-process supervisor restart path relaunches `python -m tns` directly, not
// via this script, so this never blocks a UI-triggered restart.
if (!extraArgs.includes("--force")) {
  const portInUse = await checkPortInUse("127.0.0.1", Number(port));
  if (portInUse) {
    console.error(
      `[tns] Port ${port} is already in use — TNS appears to be running already.\n` +
        `      Starting a second instance collides on the multiprocessing-manager\n` +
        `      socket (WinError 10048 crash loop) and half-breaks the running one.\n` +
        `      Stop the existing instance first (Ctrl+C in its terminal), or pass\n` +
        `      --force to override (e.g. npm run dev -- --force).`,
    );
    process.exit(1);
  }
}

console.log(`[tns] Starting TNS Surveillance via ${pythonBin} -m tns ...`);
printUrls();

const child = spawn(pythonBin, ["-m", "tns", ...extraArgs], {
  cwd: viseronDir,
  stdio: "inherit",
  env: process.env,
});

let sigintCount = 0;
/** @type {ReturnType<typeof setTimeout> | null} */
let forceKillTimer = null;
const FORCE_KILL_GRACE_MS = 180000;

const clearForceKillTimer = () => {
  if (forceKillTimer !== null) {
    clearTimeout(forceKillTimer);
    forceKillTimer = null;
  }
};

const terminateTree = (signal) => {
  if (child.killed || child.exitCode !== null) {
    return;
  }
  if (isWin && child.pid) {
    // /T kills the whole tree (python workers, go2rtc, ffmpeg) so nothing is
    // left orphaned after the terminal or IDE goes away.
    spawnSync("taskkill", ["/PID", String(child.pid), "/T", "/F"], {
      stdio: "ignore",
    });
    return;
  }
  child.kill(signal);
};

process.on("SIGINT", () => {
  sigintCount += 1;
  if (isWin) {
    // On Windows, child.kill("SIGINT") is TerminateProcess (orphans children).
    // Console CTRL_C_EVENT should reach python for a graceful tns.shutdown();
    // always schedule taskkill /T so a single Ctrl+C still fully stops TNS
    // if shutdown hangs or the signal never reached python.
    if (sigintCount === 1) {
      console.log(
        "\n[tns] Stopping TNS Surveillance and closing its database. Please wait. (Ctrl+C again ends it at once and can cut off the database.)",
      );
      clearForceKillTimer();
      forceKillTimer = setTimeout(() => {
        forceKillTimer = null;
        if (child.exitCode === null && !child.killed) {
          console.log(
            "[tns] Grace period elapsed — force-stopping process tree...",
          );
          terminateTree("SIGKILL");
        }
      }, FORCE_KILL_GRACE_MS);
      return;
    }
    clearForceKillTimer();
    console.log("\n[tns] Force-stopping process tree...");
    terminateTree("SIGKILL");
    return;
  }
  terminateTree("SIGINT");
});

process.on("SIGTERM", () => {
  clearForceKillTimer();
  terminateTree("SIGTERM");
});

// Last-chance cleanup if the Node supervisor exits while python is still up
// (e.g. terminal closed without a clean child exit).
process.on("exit", () => {
  clearForceKillTimer();
  terminateTree("SIGKILL");
});

child.on("exit", (code, signal) => {
  clearForceKillTimer();
  if (signal) {
    process.kill(process.pid, signal);
    return;
  }
  process.exit(code ?? 0);
});
