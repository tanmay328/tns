// usage: restart.mjs <address of TNS>, with SELFTEST_LOGIN. Restarts TNS with the button on the health page.
import { openBrowser } from "./edge.mjs";

const url = process.argv[2];
const { username, password } = JSON.parse(process.env.SELFTEST_LOGIN);
const browser = await openBrowser();
const page = await browser.newPage();
await page.goto(url);
await page.getByLabel(/username/i).fill(username);
await page.getByLabel(/password/i).first().fill(password);
await page.locator("button[type=submit]").click();
await page.waitForURL((address) => !address.hash.includes("login"), { timeout: 15000 });
// Signing in ends on the start page, which would replace an address opened too early
await page.waitForTimeout(3000);
await page.goto(`${url}/#/settings/health`);
await page.getByRole("button", { name: "Restart TNS" }).click();
await page.getByRole("button", { name: "Restart", exact: true }).click();
await page.getByText(/TNS restarts/).waitFor({ timeout: 10000 });
await browser.close();
