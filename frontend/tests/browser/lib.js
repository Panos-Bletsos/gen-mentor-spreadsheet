// Shared Playwright helpers for the browser checks (review player, e2e).
// Needs a running frontend: PARTICIPANT_ID=2 bash ./scripts/start_frontend.sh <port>; set BASE_URL if not 8621.
const fs = require("fs");
const path = require("path");
/**
 * Playwright: a normal install, else PLAYWRIGHT_DIR, else the first npx cache copy (e.g. from @playwright/mcp).
 * If none is found: `npm i -D playwright` somewhere and set PLAYWRIGHT_DIR to its node_modules/playwright.
 */
function loadPlaywright() {
  try { return require("playwright"); } catch (e) {}
  if (process.env.PLAYWRIGHT_DIR) return require(path.resolve(process.env.PLAYWRIGHT_DIR));
  const npx = path.join(process.env.HOME || "", ".npm", "_npx");
  let dirs = [];
  try { dirs = fs.readdirSync(npx).sort(); } catch (e) {}
  for (const d of dirs) {
    const p = path.join(npx, d, "node_modules", "playwright");
    if (fs.existsSync(path.join(p, "package.json"))) return require(p);
  }
  throw new Error("Playwright not found: install it (npm i -D playwright) or set PLAYWRIGHT_DIR");
}
const PW = loadPlaywright();

const BASE = process.env.BASE_URL || "http://localhost:8621/";
const SEEDS = path.join(__dirname, "seeds");
const UD = path.resolve(__dirname, "../../user_data");
const STORE = path.join(UD, "data_store.json");
const BAK = STORE + ".bak-review";
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

let _backedUp = false;
/** Copy seeds/<name> over user_data/data_store.json (backing the original up once) and clear events.jsonl. */
function seed(name) {
  fs.mkdirSync(UD, { recursive: true });
  if (!_backedUp && fs.existsSync(STORE) && !fs.existsSync(BAK)) fs.copyFileSync(STORE, BAK);
  _backedUp = true;
  fs.copyFileSync(path.join(SEEDS, name), STORE);
  try { fs.unlinkSync(path.join(UD, "events.jsonl")); } catch (e) {}
  return JSON.parse(fs.readFileSync(path.join(SEEDS, name), "utf8"));
}

/** Parsed lines of user_data/events.jsonl ([] if none). */
function events() {
  try {
    return fs.readFileSync(path.join(UD, "events.jsonl"), "utf8").split("\n").filter(Boolean).map((l) => JSON.parse(l));
  } catch (e) { return []; }
}

/** The Univer iframe once the workbook and canvas are up. */
async function univerFrame(page) {
  for (let i = 0; i < 90; i++) {
    for (const f of page.frames()) {
      try {
        if (await f.evaluate(() => typeof showHint === "function" && !!univerAPI.getActiveWorkbook() && !!document.querySelector("canvas"))) return f;
      } catch (e) {}
    }
    await sleep(500);
  }
  throw new Error("univer frame not found");
}

/** Open the app and start lesson `id` from the learning path; returns the Univer frame. */
async function openLesson(page, id) {
  await page.goto(BASE);
  await page.getByText("Learning Path").first().waitFor({ timeout: 30000 });
  await sleep(2000);
  await page.locator(`.st-key-start_${id}_False button`).click();
  const frame = await univerFrame(page);
  await sleep(1500);
  return frame;
}

/** {f, v} of one cell; sheet defaults to the active sheet. */
async function cell(frame, a1, sheet) {
  return frame.evaluate(([a1, sheet]) => {
    const wb = univerAPI.getActiveWorkbook();
    const ws = sheet ? wb.getSheets().find((s) => s.getSheetName() === sheet) : wb.getActiveSheet();
    const r = ws.getRange(a1);
    return { f: r.getFormula() || null, v: r.getValue() };
  }, [a1, sheet || null]);
}

/** Pixel centre of a cell in page coordinates (needs window.rangeScreenRect in the frame, defined in univer.js). */
async function cellCentre(page, frame, a1) {
  const box = await (await frame.frameElement()).boundingBox();
  const r = await frame.evaluate((a1) => {
    const ws = univerAPI.getActiveWorkbook().getActiveSheet();
    const g = ws.getRange(a1);
    return window.rangeScreenRect(ws, g.getRow(), g.getColumn(), g.getRow(), g.getColumn());
  }, a1);
  return { x: box.x + r.left + r.width / 2, y: box.y + r.top + r.height / 2 };
}

/** Real mouse + keyboard: click the cell on the active sheet, type text, press Enter. */
async function typeCell(page, frame, a1, text) {
  const p = await cellCentre(page, frame, a1);
  await page.mouse.click(p.x, p.y);
  await sleep(200);
  await page.keyboard.type(text, { delay: 30 });
  await page.keyboard.press("Enter");
  await sleep(500);
}

async function launch() {
  return PW.chromium.launch({ headless: true, channel: "chrome" });
}

module.exports = { PW, BASE, UD, sleep, seed, events, univerFrame, openLesson, cell, cellCentre, typeCell, launch };
