// usage: watch.mjs <address of go2rtc> <seconds>. Plays all sub streams at once, like a large live grid,
// and prints what stood still. Only this PC can ask go2rtc, and it changes nothing.
import { bundlePlayer, openBrowser } from "./edge.mjs";

const [go2rtc, seconds] = [process.argv[2], Number(process.argv[3])];
const streams = Object.keys(await (await fetch(`${go2rtc}/api/streams`)).json());
const cameras = streams
  .filter((name) => !name.endsWith("__sub"))
  .map((name) => (streams.includes(`${name}__sub`) ? `${name}__sub` : name));

const browser = await openBrowser();
const page = await browser.newPage({ viewport: { width: 1920, height: 1040 } });
await page.goto(`${go2rtc}/api`);
await page.addScriptTag({ content: await bundlePlayer() });
await page.evaluate((names) => {
  document.body.innerHTML = "";
  const columns = Math.ceil(Math.sqrt(names.length));
  document.body.style.cssText = `margin:0;display:grid;grid-template-columns:repeat(${columns},1fr)`;
  window.tiles = [];
  for (const [index, name] of names.entries()) {
    const player = document.createElement("selftest-player");
    Object.assign(player, { mode: "webrtc,mse", media: "video", visibilityCheck: false });
    player.style.cssText = `display:block;overflow:hidden;height:${Math.floor(1040 / columns)}px`;
    document.body.append(player);
    const tile = { name, player, last: 0, frames: 0, pauses: [] };
    window.tiles.push(tile);
    const note = () => {
      const now = Date.now();
      if (tile.last && now - tile.last > 1000) tile.pauses.push([tile.last, now - tile.last]);
      tile.last = now;
      tile.frames += 1;
      player.video.requestVideoFrameCallback(note);
    };
    const begin = () => (player.video ? player.video.requestVideoFrameCallback(note) : setTimeout(begin, 200));
    // A few at a time, or the recorder has to start all of them at once
    setTimeout(() => {
      player.src = `${location.origin.replace("http", "ws")}/api/ws?src=${encodeURIComponent(name)}`;
      begin();
    }, Math.floor(index / 4) * 400);
  }
}, cameras);
await page.waitForTimeout(12000);
await page.evaluate(() => {
  window.since = Date.now();
  for (const tile of window.tiles) Object.assign(tile, { frames: 0, pauses: [] });
});
await page.waitForTimeout(seconds * 1000);
const result = await page.evaluate(async () => {
  const now = Date.now();
  const all = [];
  for (const { name, player, last, frames, pauses } of window.tiles) {
    if (now - (last || window.since) > 1000) pauses.push([last || window.since, now - (last || window.since)]);
    let lost = null;
    for (const entry of player.pc ? (await player.pc.getStats()).values() : []) {
      if (entry.type === "inbound-rtp" && entry.kind === "video") lost = entry.packetsLost;
    }
    const way = player.pc && player.video?.srcObject ? "WebRTC" : "MSE";
    all.push({ name, way, width: player.video?.videoWidth, fps: (frames * 1000) / (now - window.since), lost, pauses });
  }
  return all;
});
console.log(JSON.stringify(result));
await browser.close();
