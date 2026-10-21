// Chained range check (docs/superpowers/plans/2026-10-21-chained-range-fix.md).
// p101, exercise ef20e1c4 (L9): the plan's step 2 formula had $C$2:$C$2:$C$9 and the tutor's review typed it,
// so J2 showed #VALUE!. This builds the payload the way prepare_review does (make_fixture.py --l9: the logged
// script if validate_script accepts it, else the fallback), plays it and reads I2:K9.
// Needs: PARTICIPANT_ID=2 REVIEW_FORCE_FALLBACK=1 bash ./scripts/start_frontend.sh 8621, no backend.
//   node frontend/tests/browser/review_l9_value.js
// startReview is called inside the iframe, so Streamlit does not see the review (the panel looks active).
const L = require("./lib");
const fs = require("fs");
const path = require("path");
const { execFileSync } = require("child_process");
const PY = path.resolve(__dirname, "../../.venv/bin/python");
let fails = 0;
const ok = (name, pass, info) => { if (!pass) fails++; console.log((pass ? "PASS " : "FAIL ") + name, info === undefined ? "" : JSON.stringify(info).slice(0, 700)); };
const WANT_J = [4, 4, 6, 6, 5, 5, 4, 3];

(async () => {
  const out = JSON.parse(execFileSync(PY, [path.join(__dirname, "make_fixture.py"), "seed-L9-p101.json", "--l9"],
    { env: Object.assign({}, process.env, { VIRTUAL_ENV: "" }) }).toString());
  const payload = JSON.parse(fs.readFileSync(out[0], "utf8"));
  console.log("payload source:", out[1]);
  L.seed("seed-L9-p101.json");
  const browser = await L.launch();
  const page = await (await browser.newContext({ viewport: { width: 1440, height: 900 } })).newPage();
  const errs = [];
  page.on("pageerror", (e) => errs.push(String(e)));
  await page.goto(L.BASE + "exercise");
  const frame = await L.univerFrame(page);
  await L.sleep(3000);
  await frame.evaluate(() => { window.__REVIEW_SPEED__ = 0.05; localStorage.removeItem("gm_review_queue");
    window.__ended = null; reviewEvents().then((v) => { window.__ended = v; }); });
  await frame.evaluate(() => lockForReview());
  await frame.evaluate((p) => startReview(p), payload);
  // Next after every beat (docs/superpowers/plans/2026-10-21-teaching-review-click-next.md).
  for (let n = 0; n < 300 && (await frame.evaluate(() => _rv.playing)); n++) {
    const t0 = Date.now();
    while (!(await frame.evaluate(() => _rv.ready && !document.getElementById("rv-next").disabled)) && Date.now() - t0 < 120000) await L.sleep(100);
    await frame.evaluate(() => document.getElementById("rv-next").click());
    await L.sleep(300);
  }
  ok("review ended", await frame.evaluate(() => window.__ended === "ended"));
  const grid = await frame.evaluate(() => {
    const ws = univerAPI.getActiveWorkbook().getSheets().find((s) => s.getSheetName() === "Training Audit");
    return ws.getRange("I2:K9").getValues();
  });
  const formulaJ2 = await L.cell(frame, "J2", "Training Audit");
  const errors = [];
  grid.forEach((row, r) => row.forEach((v, c) => { if (typeof v === "string" && v.startsWith("#")) errors.push("IJK"[c] + (r + 2) + "=" + v); }));
  ok("I2:K9 has no error value", !errors.length, errors);
  ok("J2 == 4", grid[0][1] === 4, formulaJ2);
  ok("J2:J9 = 4,4,6,6,5,5,4,3", JSON.stringify(grid.map((row) => row[1])) === JSON.stringify(WANT_J), grid.map((row) => row[1]));
  ok("J2 formula has no chained range", !/\d:\$?[A-Z]+\$?\d+:/.test(formulaJ2.f || ""), formulaJ2.f);
  const queued = await frame.evaluate(() => JSON.parse(localStorage.getItem("gm_review_queue") || "[]"));
  const cellErrs = queued.filter((e) => e.type === "review_cell_error");
  ok("no review_cell_error logged", !cellErrs.length, cellErrs);
  ok("no page errors", !errs.length, errs);
  await browser.close();
  console.log(fails ? `${fails} FAILED` : "ALL PASS");
  process.exit(fails ? 1 : 0);
})().catch((e) => { console.error(e); process.exit(1); });
