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

await page.evaluate(() =>
  localStorage.setItem(
    "camera-store",
    JSON.stringify({ state: { selectedCameras: ["site_ch1", "site_ch2"], selectionOrder: ["site_ch1", "site_ch2"] }, version: 0 }),
  ),
);
await page.goto(`${url}/#/live`);
await page.reload();
await page.getByRole("button", { name: /show all/i }).first().click();
await page.waitForFunction(() => document.querySelectorAll("video-stream").length === 2, null, { timeout: 15000 }).catch(() => {});
await page.waitForTimeout(9000);
const frames = await page.evaluate(() =>
  [...document.querySelectorAll("video-stream")].map(
    (tile) => (tile.video ?? tile.querySelector("video"))?.getVideoPlaybackQuality().totalVideoFrames ?? 0,
  ),
);
say(frames.length === 2 && frames.every((count) => count > 50), "live view plays both cameras", `${frames} pictures`);
await browser.close();
