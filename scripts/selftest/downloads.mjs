// usage: downloads.mjs <address of TNS> <folder> <day>, with SELFTEST_LOGIN.
// Uses the download menu like a person. Prints "ok <check>" or "no <check>".
import path from "node:path";

import { openBrowser } from "./edge.mjs";

const [url, folder, day] = process.argv.slice(2);
const { username, password } = JSON.parse(process.env.SELFTEST_LOGIN);
const say = (passed, name, detail = "") =>
  console.log(`${passed ? "ok" : "no"} ${name} ${detail}`.trim());

const browser = await openBrowser();
const page = await browser.newPage({ viewport: { width: 1600, height: 900 }, acceptDownloads: true });
page.setDefaultTimeout(20000);
await page.goto(url);
await page.getByLabel(/username/i).fill(username);
await page.getByLabel(/password/i).first().fill(password);
await page.locator("button[type=submit]").click();
await page.waitForURL((address) => !address.hash.includes("login"), { timeout: 15000 });

const button = page.getByTestId("continuous-download-menu-button");
const option = (name) => page.getByTestId(`download-format-option-${name}`);
const type = (name) => page.getByTestId(`download-container-option-${name}`);

const openCamera = async (camera) => {
  await page.goto(`${url}/#/recordings/${camera}/${day}`);
  await page.reload();
  // The hour that is recorded right now can not be opened
  await page.locator('button[data-testid^="play-continuous-"]:enabled').first().click();
  await button.waitFor();
};
let saves = 0;
/** Chooses in the menu, and saves what comes. */
const download = async (container, format) => {
  await button.click();
  await type(container).click();
  const saved = page.waitForEvent("download", { timeout: 60000 });
  await option(format).click();
  const file = await saved;
  saves += 1;
  const target = path.join(folder, `${saves}_${file.suggestedFilename()}`);
  await file.saveAs(target);
  await page.waitForFunction(
    () => document.querySelector('[data-testid="continuous-download-menu-button"]')?.textContent === "Download",
  );
  return target;
};
const settled = async (locator, text) => {
  for (let i = 0; i < 50 && !(await locator.innerText()).includes(text); i += 1) await page.waitForTimeout(100);
  return locator.innerText();
};

await openCamera("h265");
await button.click();
const items = await page.getByTestId("continuous-download-format-menu").getByRole("menuitem").count();
say(items === 2, "two choices, as recorded or H.264", String(items));
const told = await settled(option("copy"), "H.265");
say(told.includes("H.265"), "the menu says what was recorded", told.replaceAll("\n", " "));
await type("avi").click();
const why = await settled(option("copy"), "MKV");
const grey = await option("copy").getAttribute("aria-disabled");
say(grey === "true" && why.includes("Use MKV or MP4"), "AVI can not have the original of H.265", why.replaceAll("\n", " "));
say(await page.getByText("AVI (for old programs)").isVisible(), "AVI says what it is for");
await page.screenshot({ path: path.join(folder, "menu-avi.png") });
await page.keyboard.press("Escape");
for (const [container, format] of [["mkv", "copy"], ["mp4", "copy"], ["mp4", "mp4"], ["avi", "mp4"]]) {
  console.log(`file ${format === "copy" ? "hevc" : "h264"} ${await download(container, format)}`);
}

await openCamera("changer");
await button.click();
await type("mp4").click();
const parts = await settled(option("copy"), "ZIP");
say(/You get \d files in a ZIP/.test(parts), "the menu says that several files come", parts.replaceAll("\n", " "));
await page.screenshot({ path: path.join(folder, "menu-parts.png") });
await page.keyboard.press("Escape");
console.log(`file h264 ${await download("mp4", "mp4")}`);
const plain = await download("mp4", "copy");
say(plain.endsWith(".zip"), "the original of two formats is a ZIP file", path.basename(plain));
await button.click();
await page.getByLabel("Include proof").check();
await page.keyboard.press("Escape");
const proved = await download("mkv", "copy");

const check = async (file) => {
  await page.goto(`${url}/#/check-file`);
  await page.reload();
  await page.getByTestId("check-file-input").setInputFiles(file);
  const answer = page.getByText(/^(Unchanged|Changed|No proof found|The video is missing)/).first();
  await answer.waitFor();
  return answer.innerText();
};
say((await check(proved)).startsWith("Unchanged, and exported by this TNS"), "Check a File accepts all parts with proof");
say(await page.getByText(/files, because the format changed/).isVisible(), "and shows how many there are");
await page.screenshot({ path: path.join(folder, "check.png"), fullPage: true });
say((await check(plain)).startsWith("No proof found"), "and says so without a proof");

await openCamera("changer");
await button.click();
await type("tnsv").click();
const player = page.getByLabel(/include tns player/i);
if ((await player.count()) && (await player.isEnabled())) await player.uncheck();
await page.keyboard.press("Escape");
const signed = await download("tnsv", "copy");
say((await check(signed)).startsWith("Unchanged"), "TNS Video of two formats is accepted too", path.basename(signed));
await browser.close();
