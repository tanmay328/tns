// usage: browser.mjs <address of TNS>, with SELFTEST_LOGIN. Prints "ok <check>" or "no <check>".
import { openBrowser } from "./edge.mjs";

const url = process.argv[2];
const { username, password } = JSON.parse(process.env.SELFTEST_LOGIN);
const say = (passed, name, detail = "") =>
  console.log(`${passed ? "ok" : "no"} ${name} ${detail}`.trim());

const PAGES = [
  ..."cameras live recordings events timelapse locked-recordings check-file".split(" "),
  ..."profile entities components".split(" "),
  ..."configuration recording stream-encoder users health".split(" ").map((name) => `settings/${name}`),
  ..."system-events template-editor logs activity-log storage-cleanup".split(" ").map((name) => `settings/${name}`),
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
await browser.close();
