#!/usr/bin/env node
// Changelog rotation: keep only the newest N change-history entries in each OS
// guide and push older ones into .gsd/CHANGELOG_ARCHIVE.md. Entries are added at
// the TOP of each guide's change-history section by agents (mandatory OS-guide
// sync rule); this script enforces the cap so the session-loaded guides stay
// lean without anyone trimming by hand. Idempotent: a run with <= KEEP entries
// changes nothing. Run: `npm run changelog:rotate` (or `node scripts/rotate-changelog.mjs`).
//
// Why a script and not a prose rule: the cap must hold deterministically across
// every agent/IDE/session; a remembered manual trim silently stops happening.

import { readFileSync, writeFileSync, existsSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { dirname, join } from "node:path";

const KEEP = 12; // newest entries retained in each guide; older ones get archived

const ROOT = join(dirname(fileURLToPath(import.meta.url)), "..");
const ARCHIVE = join(ROOT, ".gsd", "CHANGELOG_ARCHIVE.md");

// Each guide: file + the change-history section header + the archive section
// header it feeds. Section bodies run to EOF (change history is the last section).
const GUIDES = [
  {
    file: join(ROOT, ".gsd", "WINDOWS_GUIDE.md"),
    sectionRe: /^## 7\. Windows Change History\b.*$/m,
    archiveHeader: "## Windows (§7) — archived entries",
  },
  {
    file: join(ROOT, ".gsd", "LINUX_GUIDE.md"),
    sectionRe: /^## 8\. Linux Change History\b.*$/m,
    archiveHeader: "## Linux (§8) — archived entries",
  },
];

// A change-history entry starts at a line like "- **2026-...". Sub-bullets
// ("  1." etc.) and wrapped text belong to the entry above them. Pointer lines
// (the DEBUG "> ..." note and the italic "- *Earlier entries archived...*"
// line) are NOT entries and must stay pinned at the bottom of the kept section.
const ENTRY_START = /(?:^|\n)(?=- \*\*20\d\d)/; // split boundary before each entry
const IS_ENTRY = (block) => /^- \*\*20\d\d/.test(block);

function splitSection(text, sectionRe) {
  const m = text.match(sectionRe);
  if (!m) throw new Error("change-history section header not found");
  const headerStart = m.index;
  const headerEnd = headerStart + m[0].length;
  return {
    before: text.slice(0, headerEnd), // everything up to & incl. the "## N. ..." line
    body: text.slice(headerEnd), // the section body (to EOF)
  };
}

// Split a section body into { entries: [block...], trailer: string }.
// The trailer is everything from the first non-entry "pinned" line (a "> " note
// or a "- *" italic pointer) onward — it stays below the kept entries.
function parseBody(body) {
  const trimmed = body.replace(/^\n+/, "");
  const lines = trimmed.split("\n");
  let trailerIdx = -1;
  let seenEntry = false;
  for (let i = 0; i < lines.length; i++) {
    const ln = lines[i];
    if (/^- \*\*20\d\d/.test(ln)) {
      seenEntry = true;
      continue;
    }
    // Pinned trailer markers: DEBUG blockquote or the italic archive pointer.
    if (seenEntry && (/^> /.test(ln) || /^- \*(?!\*)/.test(ln))) {
      trailerIdx = i;
      break;
    }
  }
  let entriesText;
  let trailer = "";
  if (trailerIdx === -1) {
    entriesText = trimmed.trimEnd();
  } else {
    entriesText = lines.slice(0, trailerIdx).join("\n").trimEnd();
    trailer = lines.slice(trailerIdx).join("\n").trim();
  }
  const entries = entriesText
    ? entriesText.split(ENTRY_START).map((b) => b.trim()).filter(IS_ENTRY)
    : [];
  return { entries, trailer };
}

function prependToArchiveSection(archiveText, header, rolledEntries) {
  const block = rolledEntries.join("\n\n");
  const idx = archiveText.indexOf(header);
  if (idx === -1) {
    // Section missing — append a fresh one.
    return `${archiveText.trimEnd()}\n\n${header}\n\n${block}\n`;
  }
  const afterHeader = idx + header.length;
  const rest = archiveText.slice(afterHeader).replace(/^\n+/, "");
  return `${archiveText.slice(0, afterHeader)}\n\n${block}\n\n${rest}`;
}

function run() {
  let archiveText = existsSync(ARCHIVE)
    ? readFileSync(ARCHIVE, "utf8")
    : "# TNS Change-History Archive\n\n";
  let totalRolled = 0;
  const summaries = [];

  for (const g of GUIDES) {
    const text = readFileSync(g.file, "utf8");
    const { before, body } = splitSection(text, g.sectionRe);
    const { entries, trailer } = parseBody(body);

    if (entries.length <= KEEP) {
      summaries.push(`${shorten(g.file)}: ${entries.length} entries (<= ${KEEP}), no change`);
      continue;
    }

    const kept = entries.slice(0, KEEP);
    const rolled = entries.slice(KEEP);

    const newBody = `\n\n${kept.join("\n\n")}${trailer ? `\n\n${trailer}` : ""}\n`;
    writeFileSync(g.file, `${before}${newBody}`, "utf8");

    archiveText = prependToArchiveSection(archiveText, g.archiveHeader, rolled);
    totalRolled += rolled.length;
    summaries.push(
      `${shorten(g.file)}: kept ${kept.length}, archived ${rolled.length}`,
    );
  }

  if (totalRolled > 0) writeFileSync(ARCHIVE, archiveText, "utf8");

  console.log(`[rotate-changelog] KEEP=${KEEP}`);
  for (const s of summaries) console.log(`  ${s}`);
  if (totalRolled === 0) console.log("  nothing to archive — guides already within cap");
}

function shorten(p) {
  return p.slice(ROOT.length + 1).replace(/\\/g, "/");
}

run();
