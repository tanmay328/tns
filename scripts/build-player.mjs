// Builds TNS Player for this operating system and puts it where TNS finds it.
//
// The player has its own Python environment (.venv-player, or TNS_PLAYER_PYTHON), so
// Qt never enters the server environment. The result goes to viseron/tns/bin/player,
// one of the folders that find_player_bundle() looks in.
import { spawnSync } from "node:child_process";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const rootDir = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const viseronDir = path.join(rootDir, "viseron");
const playerDir = path.join(viseronDir, "tns_player");
const isWin = process.platform === "win32";
const venvDir = path.join(rootDir, ".venv-player");
const venvPython = path.join(venvDir, isWin ? "Scripts" : "bin", isWin ? "python.exe" : "python");
const target = path.join(viseronDir, "tns", "bin", "player");

function run(bin, args, options = {}) {
  console.log(`> ${bin} ${args.join(" ")}`);
  const result = spawnSync(bin, args, { stdio: "inherit", ...options });
  if (result.status !== 0) {
    console.error(`Failed: ${bin} ${args.join(" ")}`);
    process.exit(result.status ?? 1);
  }
}

function basePython() {
  const candidates = [
    process.env.TNS_PYTHON,
    path.join(rootDir, ".venv", isWin ? "Scripts" : "bin", isWin ? "python.exe" : "python"),
    isWin ? "python" : "python3",
  ].filter(Boolean);
  for (const bin of candidates) {
    if (bin.includes(path.sep) && !fs.existsSync(bin)) continue;
    const probe = spawnSync(bin, ["-c", "import venv"], { stdio: "ignore" });
    if (probe.status === 0) return bin;
  }
  console.error("No Python found to make the player environment. Set TNS_PYTHON.");
  process.exit(1);
}

let python = process.env.TNS_PLAYER_PYTHON;
if (!python) {
  if (!fs.existsSync(venvPython)) {
    run(basePython(), ["-m", "venv", venvDir]);
  }
  python = venvPython;
}
run(python, ["-m", "pip", "install", "--disable-pip-version-check", "-q", "-r",
  path.join(viseronDir, "requirements-player.txt")]);
run(python, [
  "-m", "PyInstaller", "--noconfirm", "--clean",
  "--distpath", path.join(playerDir, "dist"),
  "--workpath", path.join(playerDir, "build"),
  path.join(playerDir, "tns_player.spec"),
], { cwd: viseronDir });

const built = path.join(playerDir, "dist", "TNS Player");
fs.rmSync(target, { recursive: true, force: true });
fs.mkdirSync(path.dirname(target), { recursive: true });
fs.cpSync(built, target, { recursive: true });
console.log(`TNS Player is ready in ${target}`);
