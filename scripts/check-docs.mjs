#!/usr/bin/env node
// Checks that every project fact still has one home (table in CLAUDE.md).
//
//   npm run docs:check                          everything, exit 1 on a problem
//   node scripts/check-docs.mjs --staged        the same, from .githooks/pre-commit
//   node scripts/check-docs.mjs --stop-hook     the same, from .claude/settings.json
//
// It finds copies, dead references and files that grow. It can not tell whether
// a sentence is true. Fix the document, not this check.

import { execFileSync } from "node:child_process";
import { existsSync, readFileSync, readdirSync } from "node:fs";
import { dirname, join, posix } from "node:path";
import { fileURLToPath } from "node:url";

const ROOT = join(dirname(fileURLToPath(import.meta.url)), "..");
const SELF = "scripts/check-docs.mjs";

const SIZE_LIMITS = { ".gsd/STATE.md": 10 * 1024 };
const CHANGELOG_LIMIT = 12;
const GUIDES = [".gsd/WINDOWS_GUIDE.md", ".gsd/LINUX_GUIDE.md"];
const NO_PHASE_STATUS = [
  "CLAUDE.md",
  ".gsd/STATE.md",
  ".gsd/ARCHITECTURE.md",
  ".gsd/SPEC.md",
  ".gsd/REQUIREMENTS.md",
  ".gsd/FOUNDATION.md",
];
const WITH_REFERENCES = [
  "CLAUDE.md",
  "GEMINI.md",
  ".gsd/STATE.md",
  ".gsd/ARCHITECTURE.md",
  ...GUIDES,
];
const MUST_NOT_EXIST = [
  "PROJECT_RULES.md",
  "AGENTS.md",
  ".agent",
  ".agents/rules",
  ".cursor/rules",
  ".github/copilot-instructions.md",
  ".agents/skills/install",
  ".agents/skills/update",
];
// Mentioned on purpose although the repository does not contain them.
const ALLOWED_REFERENCES = new Set([
  "config.yaml", // written by TNS at runtime
  "secrets.yaml",
  "go2rtc.yaml",
  "install.sh", // planned installer
  "preview_start", // a tool of the assistant
  "FragmenterSubProcessWorker", // removed; the guides explain what replaced them
  "CardActionButtonLink",
  "CardActionButton.tsx",
]);

// The one table that may hold phase status, also in templates and skills.
const PROGRESS_HEADER = "| Phase | Status | Started | Completed | Notes |";

const problems = [];
const warnings = [];
const problem = (file, text, line) =>
  problems.push(`${file}${line ? `:${line}` : ""}: ${text}`);

const read = (file) =>
  readFileSync(join(ROOT, file), "utf8").replace(/\r\n/g, "\n");
const has = (file) => existsSync(join(ROOT, file));
const lineOf = (text, index) => text.slice(0, index).split("\n").length;

function git(...args) {
  return execFileSync("git", args, {
    cwd: ROOT,
    encoding: "utf8",
    maxBuffer: 64 * 1024 * 1024,
  })
    .split("\0")
    .filter(Boolean);
}

function checkSizes() {
  for (const [file, limit] of Object.entries(SIZE_LIMITS)) {
    const size = Buffer.byteLength(read(file));
    if (size > limit) {
      problem(
        file,
        `${size} bytes, the limit is ${limit}. Remove what is no longer needed; history goes to .gsd/JOURNAL.md.`,
      );
    }
  }
  const entries = read(".gsd/CHANGELOG.md").match(/^- \*\*20\d\d/gm) ?? [];
  if (entries.length > CHANGELOG_LIMIT) {
    problem(
      ".gsd/CHANGELOG.md",
      `${entries.length} entries, the limit is ${CHANGELOG_LIMIT}. Run: npm run changelog:rotate`,
    );
  }
}

function checkPhaseStatus() {
  const status =
    /\bphases?\s+\**\d+(?:\.\d+)?\**[^.\n|]{0,60}\b(?:done|completed?|executed|verified|in flight|in progress|not started|pending|planned)\b|[✅⬜🔄]|\|\s*(?:Complete|Pending|In Progress|Not Started)\s*\|/giu;
  for (const file of NO_PHASE_STATUS) {
    const text = read(file);
    for (const match of text.matchAll(status)) {
      problem(
        file,
        `phase status "${match[0].trim()}" belongs only in the Progress table of .gsd/ROADMAP.md`,
        lineOf(text, match.index),
      );
    }
  }
  const roadmap = read(".gsd/ROADMAP.md");
  for (const match of roadmap.matchAll(/^\*\*Status:?\*\*.*$/gm)) {
    problem(
      ".gsd/ROADMAP.md",
      "a second phase status; keep it only in the Progress table",
      lineOf(roadmap, match.index),
    );
  }
  const table = roadmap.split(/^## Progress$/m)[1] ?? "";
  for (const match of roadmap.matchAll(/^### Phase ([\d.]+):/gm)) {
    if (!table.includes(`\n| ${match[1]} |`)) {
      problem(
        ".gsd/ROADMAP.md",
        `phase ${match[1]} has no row in the Progress table`,
        lineOf(roadmap, match.index),
      );
    }
  }
}

function checkState() {
  const file = ".gsd/STATE.md";
  const text = read(file);
  const banned = [
    [/\b(?:uncommitted|not (?:yet )?committed)\b/gi, "git knows what is committed"],
    [/\b(?=[0-9a-f]*\d)(?=[0-9a-f]*[a-f])[0-9a-f]{12}\b/g, "the code knows the migrations"],
    [/^#+ .*\bsession\b.*$/gim, "session summaries belong in .gsd/JOURNAL.md"],
  ];
  for (const [pattern, reason] of banned) {
    for (const match of text.matchAll(pattern)) {
      problem(file, `"${match[0]}": ${reason}`, lineOf(text, match.index));
    }
  }
}

function checkGuides() {
  for (const file of GUIDES) {
    const text = read(file);
    for (const match of text.matchAll(/^#+ .*Change History.*$|^- \*\*20\d\d-/gim)) {
      problem(
        file,
        "changes belong in .gsd/CHANGELOG.md, not in an OS guide",
        lineOf(text, match.index),
      );
    }
  }
}

function checkRemovedFiles() {
  for (const file of MUST_NOT_EXIST) {
    if (has(file)) problem(file, "was removed on purpose (DECISION-018); rules live in CLAUDE.md");
  }
}

function checkGsdFiles() {
  const files = [
    ...readdirSync(join(ROOT, ".agents/skills")).map((name) => `.agents/skills/${name}/SKILL.md`),
    ...readdirSync(join(ROOT, ".agents/agents")).map((name) => `.agents/agents/${name}`),
    ...readdirSync(join(ROOT, ".gsd/templates")).map((name) => `.gsd/templates/${name}`),
    ...readdirSync(join(ROOT, ".gsd/examples")).map((name) => `.gsd/examples/${name}`),
  ].filter(has);
  for (const file of files) {
    const lines = read(file).split("\n");
    lines.forEach((line, index) => {
      if (/\bgit add (?:-A|--all|\.)(?:\s|$)/.test(line)) {
        problem(file, "stages everything; name the files", index + 1);
      }
      if (/^\s*git (?:commit|push|tag)\b/.test(line)) {
        const before = lines.slice(Math.max(0, index - 25), index).join("\n");
        if (!/only if the user asked/i.test(before)) {
          problem(file, 'commits without "Only if the user asked" above it', index + 1);
        }
      }
      if (
        /\b(?:atomic|per-task) commits?\b/i.test(line) &&
        !/\b(?:only|asked|allowed)\b/i.test(line)
      ) {
        problem(file, "promises commits without saying that the user must ask", index + 1);
      }
      if (/^\|\s*Phase\s*\|.*\bStatus\b/i.test(line) && line.trim() !== PROGRESS_HEADER) {
        problem(file, "a second table with phase status; it belongs in .gsd/ROADMAP.md", index + 1);
      }
      if (/\.gsd\/debug\//.test(line)) {
        problem(file, "debug sessions belong in .gsd/DEBUG.md", index + 1);
      }
      for (const [path] of line.matchAll(
        /(?<![\w./-])(?:docs|scripts|adapters|\.agents?)\/[\w./-]+\.(?:md|ps1|sh|mjs)\b/g,
      )) {
        if (!has(path)) problem(file, `${path} does not exist`, index + 1);
      }
    });
  }
}

function repositoryFiles() {
  return git("ls-files", "-z", "--cached", "--others", "--exclude-standard").filter(has);
}

function namesInCode(files) {
  const names = new Set();
  const code = /^(?:viseron\/(?:tns|tests|frontend\/src)|scripts|recorder|\.githooks)\/.*\.(?:py|go|tsx?|m?js|ps1|sh|json)$/;
  for (const file of files) {
    if (file === SELF || !code.test(file)) continue;
    for (const name of read(file).match(/[A-Za-z_]\w*/g) ?? []) names.add(name);
  }
  return names;
}

function checkReferences() {
  const files = repositoryFiles();
  const known = new Set();
  // Documents name files by any ending of their path.
  for (const file of files) {
    const parts = file.split("/");
    for (let i = 0; i < parts.length; i += 1) known.add(parts.slice(i).join("/"));
  }
  const names = namesInCode(files);

  for (const file of WITH_REFERENCES) {
    // Keep the line numbers while leaving out command examples.
    const text = read(file).replace(/```[\s\S]*?```/g, (block) => block.replace(/[^\n]/g, " "));

    for (const match of text.matchAll(/\]\((?!https?:|#|mailto:)([^)#\s]+)[^)]*\)/g)) {
      if (!has(posix.join(posix.dirname(file), match[1]))) {
        problem(file, `link to ${match[1]}, which does not exist`, lineOf(text, match.index));
      }
    }
    for (const match of text.matchAll(/`([^`\n]+)`/g)) {
      const reference = match[1];
      if (ALLOWED_REFERENCES.has(reference)) continue;
      const line = lineOf(text, match.index);
      if (/^[\w./@-]+\.(?:py|tsx?|m?js|md|ps1|sh|ya?ml|json|toml)$/.test(reference)) {
        if (!known.has(reference.replace(/^(?:\.\/)+/, ""))) {
          problem(file, `\`${reference}\` does not exist`, line);
        }
        continue;
      }
      const name = /^[A-Za-z_][\w.]*(?=(?:\(.*\))?$)/.exec(reference)?.[0].split(".").pop();
      if (name && /_|[a-z][A-Z]/.test(name) && !names.has(name)) {
        problem(file, `\`${reference}\` is not in the code any more`, line);
      }
    }
  }
}

function checkStaged() {
  const staged = git("diff", "--cached", "--name-only", "-z");
  const product = staged.some((file) => /^viseron\/(?:tns|frontend\/src)\//.test(file));
  if (product && !staged.includes(".gsd/CHANGELOG.md")) {
    warnings.push("Product code is committed without an entry in .gsd/CHANGELOG.md.");
  }
}

function readHookInput() {
  try {
    return JSON.parse(readFileSync(0, "utf8"));
  } catch {
    return {};
  }
}

const mode = process.argv[2] ?? "";
// Claude is already answering a report of this hook: say it once, never loop.
if (mode === "--stop-hook" && readHookInput().stop_hook_active) process.exit(0);

const checks = [
  checkSizes,
  checkPhaseStatus,
  checkState,
  checkGuides,
  checkRemovedFiles,
  checkGsdFiles,
  checkReferences,
];
if (mode === "--staged") checks.push(checkStaged);
for (const check of checks) {
  try {
    check();
  } catch (error) {
    // A check that can not run is a problem, not a pass.
    problems.push(`${check.name} could not run: ${error.message}`);
  }
}

for (const warning of warnings) console.error(`[docs:check] Warning: ${warning}`);
if (problems.length > 0) {
  console.error(`[docs:check] ${problems.length} problem(s). Each fact has one home, see CLAUDE.md:`);
  for (const text of problems) console.error(`  ${text}`);
  process.exit(mode === "--stop-hook" ? 2 : 1);
}
if (mode !== "--stop-hook") console.log("[docs:check] OK");
