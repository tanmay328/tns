// npm run selftest                 a separate TNS with fake cameras, about 3 minutes
// npm run selftest -- --formats    the same with cameras of every video format
// npm run selftest -- --real       measure the TNS that runs on this PC, read-only
import { spawn } from "node:child_process";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const here = path.dirname(fileURLToPath(import.meta.url));
const root = path.resolve(here, "..", "..");
const args = process.argv.slice(2);
const script = args.includes("--real")
  ? "measure.py"
  : args.includes("--formats")
    ? "formats.py"
    : "selftest.py";
const inside = process.platform === "win32" ? "Scripts/python.exe" : "bin/python";
const python = [
  process.env.TNS_PYTHON,
  path.join(root, ".venv", inside),
  path.join(root, "venv", inside),
].find((file) => file && fs.existsSync(file));

const child = spawn(
  python ?? "python3",
  [
    path.join(here, script),
    ...args.filter((arg) => !["--real", "--formats"].includes(arg)),
  ],
  {
    cwd: path.join(root, "viseron"),
    stdio: "inherit",
    env: { ...process.env, PYTHONPATH: path.join(root, "viseron"), PYTHONUTF8: "1" },
  },
);
child.on("exit", (code) => process.exit(code ?? 1));
