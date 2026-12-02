// Real-data acceptance for the Web console: logs in against the live Edge API
// (proxied by the Vite dev server) and asserts that server data is rendered.
import { chromium } from "@playwright/test";

const siteId = process.argv[2];
const userId = process.argv[3];
const token = process.argv[4];
const base = process.argv[5] ?? "http://127.0.0.1:5173";

const failures = [];
function check(label, condition, detail = "") {
  if (condition) {
    console.log(`  [PASS] ${label}`);
  } else {
    console.log(`  [FAIL] ${label} ${detail}`);
    failures.push(label);
  }
}

const browser = await chromium.launch({ executablePath: process.env.AEGIS_CHROME });
const page = await browser.newPage();
page.on("pageerror", (error) => failures.push(`pageerror: ${error.message}`));

try {
  console.log("Web console real-data acceptance");
  console.log(`  url: ${base}`);

  await page.goto(base, { waitUntil: "networkidle" });
  await page.getByLabel("Site ID").fill(siteId);
  await page.getByLabel("Site User ID").fill(userId);
  await page.getByLabel("Access Token").fill(token);
  await page.getByRole("button", { name: "连接站点" }).click();

  await page.getByRole("heading", { name: "站点运行概况" }).waitFor({ timeout: 20000 });

  // Wait for the asynchronous stats to resolve instead of sampling a loading placeholder.
  const recordingsStat = page.locator("article.stat", { hasText: "录像记录" }).locator("strong");
  await recordingsStat.filter({ hasNotText: "—" }).first().waitFor({ timeout: 20000 });
  const recordings = (await recordingsStat.first().innerText()).trim();
  check("overview renders recording count", /^[0-9,]+$/.test(recordings) && recordings !== "0", `got "${recordings}"`);

  const used = (await page.locator("article.stat", { hasText: "NAS 已用空间" }).locator("strong").first().innerText()).trim();
  check("overview renders NAS usage", used.length > 0 && used !== "—", `got "${used}"`);

  await page.getByRole("button", { name: "事件时间线" }).click();
  await page.getByRole("heading", { name: "事件时间线", level: 2 }).waitFor({ timeout: 20000 });

  const total = page.locator("span.muted", { hasText: "条事件" });
  await total.first().waitFor({ timeout: 20000 });
  // The total renders as an em dash until the fetch resolves; wait for a real count.
  await page.waitForFunction(
    () => /\d+\s*条事件/.test(document.body.innerText),
    undefined,
    { timeout: 20000 }
  );
  const totalText = (await total.first().innerText()).trim();
  check("event timeline reports a total", /共\s*\d+\s*条事件/.test(totalText), `got "${totalText}"`);
  check("event timeline is not empty", !/共\s*0\s*条事件/.test(totalText), `got "${totalText}"`);

  const timelineText = await page.locator("section").first().innerText();
  check("event timeline renders a real event", timelineText.includes("motion_detected"), "motion_detected not rendered");

  const severity = (await page.locator(".severity").first().innerText()).trim().toLowerCase();
  check("event severity is rendered", ["info", "low", "medium", "high", "critical"].includes(severity), `got "${severity}"`);

  // --- PTZ console: issuing a command must reach the executor ---------------------
  await page.getByRole("button", { name: "云台控制" }).click();
  await page.getByRole("heading", { name: "云台控制", level: 2 }).waitFor({ timeout: 20000 });
  await page.getByText("ptz-executor-sim").first().waitFor({ timeout: 20000 });

  await page.getByLabel("Pan 角度").fill("120");
  await page.getByLabel("Tilt 角度").fill("70");
  await page.getByRole("button", { name: "应用角度" }).click();
  await page.getByText("云台命令已下发").first().waitFor({ timeout: 10000 });

  // The executor polls Edge; wait until its reported state reflects the new target.
  await page.waitForFunction(
    () => {
      const row = Array.from(document.querySelectorAll("tr")).find((r) =>
        r.innerText.includes("ptz-executor-sim")
      );
      return !!row && row.innerText.includes("MANUAL") && row.innerText.includes("120.0");
    },
    undefined,
    { timeout: 30000 }
  );
  const executorRow = page.locator("tr", { hasText: "ptz-executor-sim" }).first();
  const executorText = (await executorRow.innerText()).replace(/\s+/g, " ").trim();
  check("console command reached the executor", executorText.includes("MANUAL") && executorText.includes("120.0"), `row "${executorText}"`);

  console.log("");
  if (failures.length === 0) {
    console.log("RESULT: PASS - console renders live Edge data.");
  } else {
    console.log(`RESULT: FAIL (${failures.length})`);
    failures.forEach((f) => console.log(`  - ${f}`));
  }
} catch (error) {
  console.log(`RESULT: FAIL (exception) ${error.message}`);
  failures.push(String(error));
} finally {
  await browser.close();
}

process.exit(failures.length === 0 ? 0 : 1);
