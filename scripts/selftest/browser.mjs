// usage: browser.mjs <address of TNS>, with SELFTEST_LOGIN. Prints "ok <check>" or "no <check>".
import fs from "node:fs";
import path from "node:path";

import { openBrowser } from "./edge.mjs";

const url = process.argv[2];
const { username, password } = JSON.parse(process.env.SELFTEST_LOGIN);
const say = (passed, name, detail = "") =>
  console.log(`${passed ? "ok" : "no"} ${name} ${detail}`.trim());

const PAGES = [
  ..."cameras live recordings events timelapse locked-recordings check-file".split(" "),
  ..."profile entities components".split(" "),
  ..."recording stream-encoder users health".split(" ").map((name) => `settings/${name}`),
  ..."system-events logs activity-log storage-cleanup".split(" ").map((name) => `settings/${name}`),
];

const browser = await openBrowser();
const page = await browser.newPage({ viewport: { width: 1600, height: 900 } });
const errors = [];
page.on("pageerror", (error) => errors.push(error.message.slice(0, 120)));
page.on("response", (response) => {
  if (response.status() >= 500) errors.push(`${response.status()} ${new URL(response.url()).pathname}`);
});

await page.goto(url);
await page.getByLabel(/username/i).fill(username);
await page.getByLabel(/password/i).first().fill(password);
await page.locator("button[type=submit]").click();
await page.waitForURL((address) => !address.hash.includes("login"), { timeout: 15000 });
say(true, "signing in in the browser");

errors.length = 0;
const broken = [];
for (const name of PAGES) {
  await page.goto(`${url}/#/${name}`);
  await page.waitForTimeout(900);
  const empty = (await page.locator("body").innerText()).trim().length < 40;
  if (empty || errors.length) broken.push(`${name}: ${errors.splice(0).join(", ") || "empty"}`);
}
say(!broken.length, `${PAGES.length} pages open without errors`, broken.join(" | "));

await page.goto(`${url}/#/live`);
const menu = await page.locator("nav a[href], .MuiDrawer-root a[href]").evaluateAll((links) => [...new Set(links.map((link) => link.getAttribute("href")))]);
const known = new Set(PAGES.map((name) => (name === "cameras" ? "/" : `/${name}`)));
const lost = menu.map((address) => address.replace(/^.*#/, "")).filter((address) => !known.has(address));
say(menu.length > 10 && !lost.length, `${menu.length} entries of the menu lead to these pages`, lost.join(", "));

const strayed = [];
for (const old of ["configuration", "template-editor"]) {
  await page.goto(`${url}/#/settings/${old}`);
  await page.waitForTimeout(900);
  if (!page.url().endsWith("/#/components")) strayed.push(page.url());
}
say(!strayed.length, "old addresses of removed pages lead to the components", strayed.join(", "));

await page.goto(`${url}/#/components?open=storage`);
const opened = await page.getByRole("dialog").getByText("Storage").first().waitFor({ timeout: 10000 }).then(() => true, () => false);
say(opened, "a link opens the settings of a component");

await page.goto(`${url}/#/settings/health`);
await page.getByRole("button", { name: "Reload Settings" }).click();
const answer = page.getByText(/^The settings (are|were not) loaded/);
await answer.waitFor({ timeout: 60000 }).catch(() => {});
const told = (await answer.count()) ? await answer.innerText() : "no answer";
say(told.startsWith("The settings are loaded"), "the settings are loaded again with the button", told);

await page.goto(`${url}/settings/logs?from=selftest`);
await page.waitForTimeout(1500);
say(page.url().includes("/#/settings/logs"), "a plain address leads to its page", page.url());

// The dead camera has the first place: if it loses that, both others move and start again
const WATCHED = ["dead", "site_ch1", "site_ch2"];
await page.evaluate((ids) => {
  const save = (name, state, version) => localStorage.setItem(name, JSON.stringify({ state, version }));
  save("camera-store", { cameras: Object.fromEntries(ids.map((id) => [id, true])), selectedCameras: ids, selectionOrder: ids }, 0);
}, WATCHED);
const connections = [];
page.on("websocket", (socket) => {
  const source = new URL(socket.url()).searchParams.get("src");
  if (source) connections.push(source);
});
await page.goto(`${url}/#/live`);
await page.reload();
await page.getByRole("button", { name: /show all/i }).first().click();
await page.getByRole("group", { name: /layout presets/i }).getByRole("button", { name: "4", exact: true }).click();
const played = () =>
  page.evaluate(() =>
    [...document.querySelectorAll("[data-camera-player]")].map((tile) => {
      const player = tile.querySelector("video-stream");
      const video = player?.video ?? player?.querySelector("video");
      return [tile.dataset.cameraPlayer, video?.getVideoPlaybackQuality().totalVideoFrames ?? 0];
    }),
  );
await page.waitForTimeout(12000);
const first = await played();
const frames = Object.fromEntries(first);
say(frames.site_ch1 > 50 && frames.site_ch2 > 50, "live view plays both cameras", JSON.stringify(frames));

// By itself it is started again too, so this only makes sure that it happens
const before = connections.filter((name) => name.startsWith("site_")).length;
const places = first.map(([id]) => id).join();
let moved = "";
const buttons = page.locator('[data-camera-player="dead"]').getByRole("button", { name: /retry|reconnect/i });
const pressed = await buttons.count();
if (pressed) await buttons.first().click();
for (let i = 0; i < 40; i += 1) {
  await page.waitForTimeout(500);
  const now = (await played()).map(([id]) => id).join();
  if (now !== places) moved = now;
}
const again = connections.filter((name) => name.startsWith("site_")).length - before;
const last = Object.fromEntries(await played());
say(
  pressed && !moved && !again && last.site_ch1 > frames.site_ch1 + 100 && last.site_ch2 > frames.site_ch2 + 100,
  "a camera that is started again disturbs no other",
  `button ${pressed}, places ${moved || "kept"}, new connections ${again}, ${JSON.stringify(last)}`,
);
// Nobody touches the page from here on, and what is saved has to appear by itself
const showRecordings = async (filter) => {
  await page.evaluate((recordingTypeFilter) => {
    const state = { recordingTypeFilter, trespassFilterMode: "trespass_only", trespassDirectionFilter: "both" };
    localStorage.setItem("recording-type-filter-store", JSON.stringify({ state, version: 4 }));
  }, filter);
  await page.goto(`${url}/#/recordings/site_ch1`);
  await page.reload();
  await page.waitForTimeout(4000);
};
/** Seconds until something is there, null after half of the time after which lists ask anyway. */
const appears = async (there) => {
  const since = Date.now();
  while (Date.now() - since < 12000) {
    if (await there()) return (Date.now() - since) / 1000;
    await page.waitForTimeout(100);
  }
  return null;
};
await showRecordings("trespass");
await page.getByRole("button", { name: /snapshots/i }).first().click();
const folder = fs
  .readdirSync(process.env.SELFTEST_DATA, { recursive: true })
  .map(String)
  .find((name) => /snapshots[\\/]trespass[\\/]site_ch1$/.test(name));
const waits = [];
if (folder) {
  const pictures = () => page.locator('img[src*="tw_"]').count();
  for (const direction of ["in", "out"]) {
    const had = await pictures();
    const name = `tw_${Date.now()}_${waits.length + 1}_${direction}.jpg`;
    fs.writeFileSync(path.join(process.env.SELFTEST_DATA, folder, name), await page.screenshot({ type: "jpeg" }));
    waits.push(await appears(async () => (await pictures()) > had));
  }
}
say(waits.length === 2 && waits.every((wait) => wait !== null && wait < 5), "new tripwire pictures appear by themselves", `after ${waits.join(" and ")} s`);

const record = (action) =>
  fetch(`${url}/api/v1/camera/site_ch1/manual_recording`, {
    method: "POST",
    headers: { Authorization: `Bearer ${process.env.SELFTEST_TOKEN}`, "Content-Type": "application/json" },
    body: JSON.stringify({ action }),
  }).then((answer) => answer.status);
await showRecordings("all");
const recordings = async () => page.getByTestId("recording-type-filter-all").innerText();
const had = await recordings();
const started = await record("start");
const wait = await appears(async () => (await recordings()) !== had);
await page.waitForTimeout(4000);
await record("stop");
say(wait !== null && wait < 5, "a new recording appears by itself", `status ${started}, after ${wait} s`);
await browser.close();
