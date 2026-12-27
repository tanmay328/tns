#!/usr/bin/env node
// Keeps .gsd/CHANGELOG.md and .gsd/DEBUG.md short: the newest KEEP entries stay,
// older ones move to their archive. Nothing is ever deleted, and a second run
// changes nothing. Run: `npm run changelog:rotate`.
//
// Why a script and not a rule in prose: a trim that someone has to remember
// silently stops happening.

import { existsSync, readFileSync, writeFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const KEEP = 12;
const GSD = join(dirname(fileURLToPath(import.meta.url)), "..", ".gsd");

const FILES = [
  {
    name: "CHANGELOG.md",
    archive: "CHANGELOG_ARCHIVE.md",
    header: "## Changelog — archived entries",
    // Sub-bullets and wrapped text belong to the entry above them.
    boundary: /^(?=- \*\*20\d\d)/m,
    isEntry: (block) => /^- \*\*20\d\d/.test(block),
    isPinned: () => false,
  },
  {
    name: "DEBUG.md",
    archive: "DEBUG_ARCHIVE.md",
    header: "# Archived debug sessions",
    // Not every "# ": it is also a comment in a shell example.
    boundary: /^(?=# (?:Debug Session:|Master Resolved Debug Index))/m,
    isEntry: (block) => /^# Debug Session:/.test(block),
    // Open points must stay where people look for them.
    isPinned: (block) => /still open|not fixed yet/i.test(block),
  },
];

function read(path) {
  return readFileSync(path, "utf8").replace(/\r\n/g, "\n");
}

function prependToArchive(archiveText, header, entries) {
  const block = entries.map((entry) => entry.trim()).join("\n\n");
  const at = archiveText.indexOf(header);
  if (at === -1) return `${header}\n\n${block}\n\n${archiveText}`.trimEnd() + "\n";
  const end = at + header.length;
  const rest = archiveText.slice(end).replace(/^\n+/, "");
  return `${archiveText.slice(0, end)}\n\n${block}\n\n${rest}`.trimEnd() + "\n";
}

console.log(`[rotate-changelog] keeps the newest ${KEEP}`);
for (const file of FILES) {
  const path = join(GSD, file.name);
  const blocks = read(path).split(file.boundary);
  let seen = 0;
  const moved = [];
  const kept = blocks.filter((block) => {
    if (!file.isEntry(block)) return true;
    seen += 1;
    if (seen <= KEEP || file.isPinned(block)) return true;
    moved.push(block);
    return false;
  });

  if (moved.length > 0) {
    // The archive first: if the second write fails, an entry exists twice, not never.
    const archivePath = join(GSD, file.archive);
    const archive = existsSync(archivePath) ? read(archivePath) : "";
    writeFileSync(archivePath, prependToArchive(archive, file.header, moved), "utf8");
    writeFileSync(path, `${kept.join("").trimEnd()}\n`, "utf8");
  }
  console.log(`  ${file.name}: ${seen - moved.length} kept, ${moved.length} archived`);
}
