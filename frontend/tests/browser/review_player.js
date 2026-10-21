// Player checks for the tutor review (Tasks 4-5 of docs/superpowers/plans/2026-10-20-interactive-answer-review.md).
// Needs the frontend: PARTICIPANT_ID=2 REVIEW_FORCE_FALLBACK=1 bash ./scripts/start_frontend.sh 8621
//   node frontend/tests/browser/review_player.js [rich|l10|jump|app|all]
// rich: L2 with a hand-made script (every action type) at the real pace; l10: L10 plain script, fast;
// jump: jumpToReviewEnd mid-review; app: the whole flow through the page (Show answer -> Replay review).
const L = require("./lib");
const fs = require("fs");
const path = require("path");
const { execFileSync } = require("child_process");
const OUT = process.env.SHOTS || path.join(__dirname, "review-out");
fs.mkdirSync(OUT, { recursive: true });
const PY = path.resolve(__dirname, "../../.venv/bin/python");
const which = process.argv[2] || "all";
let fails = 0;
const ok = (name, pass, info) => { if (!pass) fails++; console.log((pass ? "PASS " : "FAIL ") + name, info === undefined ? "" : JSON.stringify(info).slice(0, 600)); };

async function newPage(browser, w, h) {
  const ctx = await browser.newContext({ viewport: { width: w || 1440, height: h || 1000 } });
  const page = await ctx.newPage();
  page.__errs = [];
  page.on("pageerror", (e) => page.__errs.push(String(e)));
  return { ctx, page };
}

/** Payload for the sheet as it is now (snapshot from the frame -> make_fixture.py). */
async function fixture(frame, seedFile, rich) {
  const snap = await frame.evaluate(() => getWorkbookSnapshot());
  const sp = path.join(OUT, "snap.json");
  fs.writeFileSync(sp, JSON.stringify(snap));
  const args = [path.join(__dirname, "make_fixture.py"), seedFile, sp].concat(rich ? ["--rich"] : []);
  const out = JSON.parse(execFileSync(PY, args, { env: Object.assign({}, process.env, { VIRTUAL_ENV: "" }) }).toString());
  return JSON.parse(fs.readFileSync(out[0], "utf8"));
}

const state = (frame) => frame.evaluate(() => ({
  slide: _rv.slide, beat: _rv.beat, done: _rv.ready, playing: _rv.playing, locked: _rv.locked,
  next: document.getElementById("rv-next") && !document.getElementById("rv-next").disabled,
  caption: (document.getElementById("rv-caption-text") || {}).textContent,
  pos: (document.getElementById("rv-pos") || {}).textContent,
}));

async function waitFor(frame, fn, arg, ms) {
  const t0 = Date.now();
  while (Date.now() - t0 < (ms || 120000)) {
    if (await frame.evaluate(fn, arg)) return true;
    await L.sleep(50);
  }
  return false;
}

async function clickCtl(page, frame, id) {
  const box = await (await frame.frameElement()).boundingBox();
  const r = await frame.evaluate((id) => document.getElementById(id).getBoundingClientRect().toJSON(), id);
  await page.mouse.click(box.x + r.left + r.width / 2, box.y + r.top + r.height / 2);
}

async function nextWhenReady(page, frame) {
  await waitFor(frame, () => !document.getElementById("rv-next").disabled);
  await clickCtl(page, frame, "rv-next");
  await L.sleep(100);
}

/** Every step cell's formula/content equals the payload's end_state. */
async function endMatches(frame, payload) {
  return frame.evaluate((cells) => cells.map((x) => {
    const ws = univerAPI.getActiveWorkbook().getSheets().find((s) => s.getSheetName() === x.sheet);
    const g = ws.getRange(x.r, x.c);
    const got = g.getFormula() || (g.getValue() === null || g.getValue() === undefined ? null : String(g.getValue()));
    return { cell: columnIndexToLetter(x.c) + (x.r + 1), want: x.content, got, ok: (got || null) === (x.content || null) };
  }).filter((x) => !x.ok), payload.end_state);
}

const editQueue = (frame) => frame.evaluate(() => JSON.parse(localStorage.getItem("gm_edit_queue") || "[]"));

/** A free cell inside the visible grid of the active sheet. */
const freeCell = (frame) => frame.evaluate(() => { const v = univerAPI.getActiveWorkbook().getActiveSheet().getVisibleRange();
  return columnIndexToLetter(v.endColumn - 1) + (v.endRow - 1); });

/** Real mouse + keys on a cell while locked: nothing may change. */
async function typingBlocked(page, frame, tag) {
  const a1 = await freeCell(frame);
  const before = await L.cell(frame, a1);
  const box = await (await frame.frameElement()).boundingBox();
  const r = await frame.evaluate((a1) => { const ws = univerAPI.getActiveWorkbook().getActiveSheet(); const g = ws.getRange(a1);
    return rangeScreenRect(ws, g.getRow(), g.getColumn(), g.getRow(), g.getColumn()); }, a1);
  await page.mouse.dblclick(box.x + r.left + r.width / 2, box.y + r.top + r.height / 2);
  await page.keyboard.type("999", { delay: 20 });
  await page.keyboard.press("Enter");
  const sy0 = await frame.evaluate(() => _rvRender().scene.getViewport("viewMain").viewportScrollY);
  await page.mouse.wheel(0, 400);
  await L.sleep(300);
  const after = await L.cell(frame, a1);
  const sy1 = await frame.evaluate(() => _rvRender().scene.getViewport("viewMain").viewportScrollY);
  const q = await editQueue(frame);
  ok(`${tag}: real typing, clicks and wheel are ignored while locked`,
     after.v === before.v && !after.f && !q.length && sy0 === sy1, { a1, before, after, q, sy0, sy1 });
}

/** Circle bbox contains the range rect and is at most 20 px larger on each side. */
async function circleCheck(frame, a1s, tag) {
  const res = await frame.evaluate((a1s) => {
    const ws = univerAPI.getActiveWorkbook().getActiveSheet();
    const gs = Array.from(document.querySelectorAll("#rv-marks .rv-circle"));
    return a1s.map((a1, i) => {
      const g = ws.getRange(a1), r = rangeScreenRect(ws, g.getRow(), g.getColumn(), g.getLastRow(), g.getLastColumn());
      const b = gs[i] && gs[i].querySelector("path").getBBox();
      if (!b) return { a1, missing: true };
      const d = { left: r.left - b.x, top: r.top - b.y, right: b.x + b.width - (r.left + r.width), bottom: b.y + b.height - (r.top + r.height) };
      return { a1, d, ok: Object.values(d).every((v) => v >= 0 && v <= 20) };
    });
  }, a1s);
  ok(`${tag}: circles hug ${a1s.join(", ")}`, res.every((x) => x.ok), res);
}

async function rich(browser) {
  const seedFile = "seed-L2-v2.json";
  L.seed(seedFile);
  const { ctx, page } = await newPage(browser);
  const frame = await L.openLesson(page, "L2");
  await frame.evaluate(() => { window.__marker = 1; });
  // The student's attempt: E2 wrong, E3 right, E4/E5 empty (real typing, logged as the student's).
  await L.typeCell(page, frame, "E2", "=SUM(C2,C7)");
  await L.typeCell(page, frame, "E3", "=AVERAGE(C2:C7)");
  const studentEdits = await frame.evaluate(() => takeEdits());
  ok("rich: student edits before the lock are logged", studentEdits.length === 2, studentEdits.map((e) => e.cell + " " + e.f));
  const payload = await fixture(frame, seedFile, true);
  // An open edit at the click is committed and counts as the student's.
  const p5 = await L.cellCentre(page, frame, "E5");
  await page.mouse.dblclick(p5.x, p5.y);
  await page.keyboard.type("=1+1", { delay: 30 });
  await frame.evaluate(() => { window.__ended = null; reviewEvents().then((v) => { window.__ended = v; }); });
  await frame.evaluate(() => lockForReview());
  const lockEdits = await frame.evaluate(() => takeEdits());
  const e5 = await L.cell(frame, "E5");
  ok("rich: open edit committed at lock and logged once", lockEdits.length === 1 && lockEdits[0].cell === "E5" && e5.f === "=1+1", { lockEdits, e5 });
  ok("rich: banner says preparing", await frame.evaluate(() => document.getElementById("rv-banner").textContent) === "The tutor is preparing your review...");
  await typingBlocked(page, frame, "rich");
  // The payload was built before E5 got =1+1; that is fine: slide 5 types over it.
  const t0 = Date.now();
  ok("rich: startReview returns true", await frame.evaluate((p) => startReview(p), payload) === true);
  ok("rich: banner says explaining", await waitFor(frame, () => document.getElementById("rv-banner").textContent === "The tutor is explaining on your sheet", null, 5000));

  // Slide 1 (mistake): two red circles.
  await waitFor(frame, () => document.querySelectorAll("#rv-marks .rv-circle").length === 2);
  await L.sleep(600);
  await page.screenshot({ path: `${OUT}/review-circles.png` });
  await circleCheck(frame, ["C2", "C7"], "rich slide 1");
  await frame.evaluate(() => _rvScrollIntoView(25, 2, 25, 2));
  await L.sleep(400);
  const scrolled = await frame.evaluate(() => _rvRender().scene.getViewport("viewMain").viewportScrollY);
  await circleCheck(frame, ["C2", "C7"], `rich slide 1 after a scroll (scrollY ${scrolled})`);
  await frame.evaluate(() => _rvScrollIntoView(0, 0, 0, 0));
  await page.setViewportSize({ width: 1100, height: 900 });
  await L.sleep(1500);
  await circleCheck(frame, ["C2", "C7"], "rich slide 1 at 1100x900");
  await page.setViewportSize({ width: 1440, height: 1000 });
  await L.sleep(1500);
  await typingBlocked(page, frame, "rich during slide 1");
  await nextWhenReady(page, frame);
  ok("rich: next slide clears the circles", await waitFor(frame, () => document.querySelectorAll("#rv-marks .rv-circle").length === 0, null, 3000));

  // Slide 2 (answer): visible typing, sampled from the cell editor and the formula bar.
  const samples = [];
  const ts = Date.now();
  while (Date.now() - ts < 60000 && samples.length < 40) {
    const s = await frame.evaluate(() => {
      const es = univerAPI._injector.get(UniverDocsUi.IEditorService);
      const bar = es.getEditor("__INTERNAL_EDITOR__DOCS_FORMULA_BAR"), ce = es.getEditor(UniverCore.DOCS_NORMAL_EDITOR_UNIT_ID_KEY);
      const txt = (ed) => ed ? ed.getDocumentData().body.dataStream.replace(/\r\n$/, "") : null;
      return { t: Date.now(), editing: univerAPI.getActiveWorkbook().isCellEditing(), bar: txt(bar), cell: txt(ce) };
    });
    if (s.editing && s.bar && s.bar.startsWith("=SUM(")) samples.push(s);
    if (s.editing && s.bar === "=SUM(C2:C") { await page.screenshot({ path: `${OUT}/review-typing.png` }); }
    if (samples.length && !s.editing) break;
    await L.sleep(120);
  }
  const typed = samples.filter((s) => s.bar === s.cell).map((s) => s.bar);
  ok("rich: formula typed visibly (bar = cell, growing)", typed.length >= 5 && typed.some((x) => x.length > 6 && x.length < 11), [...new Set(typed)]);
  await waitFor(frame, () => document.querySelectorAll("#rv-marks .rv-arrow").length === 1);
  await L.sleep(700);
  await page.screenshot({ path: `${OUT}/review-arrow.png` });
  const arrow = await frame.evaluate(() => {
    const ws = univerAPI.getActiveWorkbook().getActiveSheet();
    const rr = (a1) => { const g = ws.getRange(a1); return rangeScreenRect(ws, g.getRow(), g.getColumn(), g.getLastRow(), g.getLastColumn()); };
    const centres = (r) => [[r.left + r.width / 2, r.top], [r.left + r.width / 2, r.top + r.height], [r.left, r.top + r.height / 2], [r.left + r.width, r.top + r.height / 2]];
    const g = document.querySelector("#rv-marks .rv-arrow"), d = (k) => parseFloat(g.getAttribute("data-" + k));
    const near = (x, y, cs) => Math.min.apply(null, cs.map((c) => Math.hypot(c[0] - x, c[1] - y)));
    return { from: near(d("x1"), d("y1"), centres(rr("C2:C7"))), to: near(d("x2"), d("y2"), centres(rr("E2"))),
             box: !!document.querySelector(".rv-tab") && document.querySelector(".rv-tab").textContent };
  });
  ok("rich: arrow ends within 4 px of the edge centres, box tab drawn", arrow.from <= 4 && arrow.to <= 4 && arrow.box === "what to add", arrow);
  await waitFor(frame, () => _rv.ready);
  const e2 = await L.cell(frame, "E2");
  ok("rich: E2 committed as =SUM(C2:C7) = 135", e2.f === "=SUM(C2:C7)" && Number(e2.v) === 135, e2);

  // Back from slide 2: slide 1's start state (the student's =SUM(C2,C7)) comes back at once.
  await clickCtl(page, frame, "rv-back");
  await L.sleep(250);
  const back = await L.cell(frame, "E2");
  const st1 = await state(frame);
  ok("rich: Back restores E2 to the student's formula and replays slide 1", back.f === "=SUM(C2,C7)" && st1.slide === 0, { back, st1 });
  await nextWhenReady(page, frame);
  await waitFor(frame, () => _rv.slide === 1 && _rv.ready);
  await clickCtl(page, frame, "rv-replay");
  await L.sleep(250);
  const rep = await L.cell(frame, "E2");
  ok("rich: Replay restores slide 2's start state", rep.f === "=SUM(C2,C7)" && (await state(frame)).slide === 1, rep);
  await waitFor(frame, () => _rv.ready);
  // Slide 3: tick.
  await nextWhenReady(page, frame);
  await waitFor(frame, () => !!document.querySelector("#rv-marks .rv-tick"));
  const tick = await frame.evaluate(() => {
    const ws = univerAPI.getActiveWorkbook().getActiveSheet(), g = ws.getRange("E3");
    const r = rangeScreenRect(ws, g.getRow(), g.getColumn(), g.getRow(), g.getColumn());
    const b = document.querySelector("#rv-marks .rv-tick path").getBBox();
    return { dx: b.x - (r.left + r.width), dy: b.y - r.top, w: b.width, h: b.height };
  });
  ok("rich: tick just right of E3", tick.dx >= 0 && tick.dx <= 8 && Math.abs(tick.dy) <= 12 && tick.w >= 12 && tick.w <= 20, tick);
  await page.screenshot({ path: `${OUT}/review-tick.png` });
  // Pace on slide 4: "=MAX(C2:C7)" in one piece, sampled every 25 ms.
  await nextWhenReady(page, frame);
  const pace = await frame.evaluate(async () => {
    const es = univerAPI._injector.get(UniverDocsUi.IEditorService);
    const ce = es.getEditor(UniverCore.DOCS_NORMAL_EDITOR_UNIT_ID_KEY);
    const seen = {}, t0 = Date.now();
    while (Date.now() - t0 < 30000) {
      const s = univerAPI.getActiveWorkbook().isCellEditing() ? ce.getDocumentData().body.dataStream.replace(/\r\n$/, "") : "";
      if (s && s.startsWith("=") && "=MAX(C2:C7)".startsWith(s) && !(s.length in seen)) seen[s.length] = Date.now();
      if (seen[11]) break;
      await new Promise((r) => setTimeout(r, 25));
    }
    return seen;
  });
  const cps = pace[11] && pace[1] ? 10 / ((pace[11] - pace[1]) / 1000) : 0;
  ok(`rich: typing pace ${cps.toFixed(1)} chars/s (6-8 wanted)`, cps >= 5.5 && cps <= 8.5, pace);
  while ((await state(frame)).playing) {
    await nextWhenReady(page, frame);
    if ((await state(frame)).pos === "6 of 6") await page.screenshot({ path: `${OUT}/review-last-slide.png` });
    if (Date.now() - t0 > 400000) break;
  }
  ok("rich: reviewEvents() resolved \"ended\"", await waitFor(frame, () => window.__ended === "ended", null, 3000));
  const watch = (Date.now() - t0) / 1000;
  console.log(`  rich review watched in ${watch.toFixed(0)} s`);
  const miss = await endMatches(frame, payload);
  ok("rich: step cells equal end_state", !miss.length, miss);
  ok("rich: no cell_edit queued for tutor writes", !(await editQueue(frame)).length, await editQueue(frame));
  const evs = await frame.evaluate(() => takeReviewEvents());
  const viewed = evs.filter((e) => e.type === "slide_viewed").map((e) => e.slide);
  ok("rich: events in order (viewed with Back/Replay, completed once)",
     JSON.stringify(viewed) === JSON.stringify([0, 1, 0, 1, 1, 2, 3, 4, 5]) &&
     JSON.stringify(evs.filter((e) => e.type === "slide_replayed").map((e) => [e.slide, e.how])) === JSON.stringify([[0, "back"], [1, "replay"]]) &&
     evs.filter((e) => e.type === "review_completed").length === 1 && evs.every((e) => e.replay === false && e.lesson === "L2" && e.t_ms),
     evs.map((e) => e.type + ":" + (e.slide === undefined ? "" : e.slide) + (e.how ? ":" + e.how : "")));
  ok("rich: board gone, unlocked, PLAYBACK off", await frame.evaluate(() => !document.body.classList.contains("review-on") && !reviewActive() && !window.__PLAYBACK__ && !document.querySelector("#rv-marks *")));
  await page.screenshot({ path: `${OUT}/review-after-end.png` });
  const free = await freeCell(frame);
  await L.typeCell(page, frame, free, "77");
  const q = await editQueue(frame);
  ok("rich: real typing works again and is logged", Number((await L.cell(frame, free)).v) === 77 && q.length === 1 && q[0].cell === free, q);
  await frame.evaluate(() => takeEdits());
  // Replay of the whole review on the same sheet: restarts from the attempt, tagged replay.
  await frame.evaluate(() => { window.__REVIEW_SPEED__ = 0.05; window.__ended = null; reviewEvents().then((v) => { window.__ended = v; }); });
  await frame.evaluate(() => lockForReview());
  await frame.evaluate((p) => startReview(Object.assign({}, p, { replay: true })), payload);
  await L.sleep(300);
  ok("rich replay: E2 back to the attempt at the start", (await L.cell(frame, "E2")).f === "=SUM(C2,C7)");
  while ((await state(frame)).playing) await nextWhenReady(page, frame);
  ok("rich replay: ended", await waitFor(frame, () => window.__ended === "ended", null, 3000));
  const evs2 = await frame.evaluate(() => takeReviewEvents());
  ok("rich replay: events tagged replay, 6 slides, completed", evs2.length === 7 && evs2.every((e) => e.replay === true), evs2.map((e) => e.type));
  ok("rich replay: end_state again, no cell_edit", !(await endMatches(frame, payload)).length && !(await editQueue(frame)).length);
  ok("rich: iframe never reloaded", await frame.evaluate(() => window.__marker === 1));
  ok("rich: no page errors", !page.__errs.length, page.__errs);
  await ctx.close();
}

async function l10(browser) {
  const seedFile = "seed-L10-v2.json";
  L.seed(seedFile);
  const { ctx, page } = await newPage(browser);
  const frame = await L.openLesson(page, "L10");
  await frame.evaluate(() => { window.__marker = 1; window.__REVIEW_SPEED__ = 0.05; });
  const payload = await fixture(frame, seedFile, false);
  await frame.evaluate(() => { window.__ended = null; reviewEvents().then((v) => { window.__ended = v; }); });
  await frame.evaluate(() => lockForReview());
  await frame.evaluate((p) => startReview(p), payload);
  await L.sleep(200);
  await page.screenshot({ path: `${OUT}/review-l10-start.png` });
  let n = 0;
  while ((await state(frame)).playing && n++ < 20) {
    if (n === 2) { await waitFor(frame, () => _rv.ready); await page.screenshot({ path: `${OUT}/review-l10-slide2.png` }); }
    await nextWhenReady(page, frame);
  }
  ok("l10: ended", await waitFor(frame, () => window.__ended === "ended", null, 3000));
  const miss = await endMatches(frame, payload);
  ok("l10: every step cell equals end_state (fill over 8 cells)", !miss.length, miss);
  ok("l10: no cell_edit queued", !(await editQueue(frame)).length, await editQueue(frame));
  const evs = await frame.evaluate(() => takeReviewEvents());
  ok("l10: slide_viewed per slide in order + completed",
     JSON.stringify(evs.filter((e) => e.type === "slide_viewed").map((e) => e.slide)) === JSON.stringify(payload.slides.map((_, i) => i)) &&
     evs.filter((e) => e.type === "review_completed").length === 1, evs.map((e) => e.type + ":" + e.slide));
  ok("l10: values computed", await frame.evaluate(() => {
    const ws = univerAPI.getActiveWorkbook().getSheets().find((s) => s.getSheetName() === "Summary");
    return ws.getRange("D2:F9").getValues().every((row) => row.every((v) => typeof v === "number"));
  }));
  await page.screenshot({ path: `${OUT}/review-l10-after.png` });
  ok("l10: iframe never reloaded", await frame.evaluate(() => window.__marker === 1));
  ok("l10: no page errors", !page.__errs.length, page.__errs);
  await ctx.close();
}

async function jump(browser) {
  const seedFile = "seed-L10-v2.json";
  L.seed(seedFile);
  const { ctx, page } = await newPage(browser);
  const frame = await L.openLesson(page, "L10");
  const payload = await fixture(frame, seedFile, false);
  await frame.evaluate(() => { showHint([{ sheet: "Summary", ranges: ["D2:D9"] }]); lockForReview(); });
  await frame.evaluate((p) => startReview(p), payload);
  ok("jump: startReview removed the hint box", await frame.evaluate(() => _hintMarks.length === 0));
  await L.sleep(3000);
  await frame.evaluate((p) => jumpToReviewEnd(p), payload);
  await L.sleep(2500);
  ok("jump: end_state written", !(await endMatches(frame, payload)).length, await endMatches(frame, payload));
  ok("jump: unlocked, board gone, no cell_edit", await frame.evaluate(() => !reviewActive() && !window.__PLAYBACK__ && !document.body.classList.contains("review-on")) && !(await editQueue(frame)).length);
  ok("jump: no page errors", !page.__errs.length, page.__errs);
  await ctx.close();
}

/** Whole flow through the page: Show answer -> plain script (REVIEW_FORCE_FALLBACK=1) -> Next to the end -> Replay review. */
async function app(browser, lesson) {
  L.seed(`seed-${lesson}-v2.json`);
  const { ctx, page } = await newPage(browser);
  const frame = await L.openLesson(page, lesson);
  await frame.evaluate(() => { window.__marker = 1; });
  const studentCell = lesson === "L2" ? "E3" : "E2";
  await L.typeCell(page, frame, studentCell, lesson === "L2" ? "=AVERAGE(C2:C7)" : "=1");
  await L.sleep(500);
  await page.getByRole("button", { name: "Show answer" }).first().click();
  ok(`app ${lesson}: banner while preparing or playing`, await waitFor(frame, () => document.body.classList.contains("review-on"), null, 30000));
  ok(`app ${lesson}: review starts`, await waitFor(frame, () => _rv.playing && document.getElementById("rv-banner").textContent === "The tutor is explaining on your sheet", null, 60000));
  await frame.evaluate(() => { window.__REVIEW_SPEED__ = 0.1; });
  await page.screenshot({ path: `${OUT}/review-app-${lesson}-playing.png` });
  ok(`app ${lesson}: panel note shown`, await page.getByText("Buttons are paused while the tutor explains.").count() > 0);
  while ((await state(frame)).playing) await nextWhenReady(page, frame);
  ok(`app ${lesson}: Try a new exercise / Replay review appear`, await page.getByRole("button", { name: "Replay review" }).waitFor({ timeout: 30000 }).then(() => true, () => false)
     && await page.getByRole("button", { name: "Try a new exercise" }).count() === 1);
  await L.sleep(1500);
  await page.screenshot({ path: `${OUT}/review-app-${lesson}-done.png` });
  await page.getByRole("button", { name: "Replay review" }).click();
  ok(`app ${lesson}: Replay review plays again`, await waitFor(frame, () => _rv.playing && _rv.replay, null, 30000));
  await frame.evaluate(() => { window.__REVIEW_SPEED__ = 0.1; });
  while ((await state(frame)).playing) await nextWhenReady(page, frame);
  await page.getByRole("button", { name: "Replay review" }).waitFor({ timeout: 30000 }).catch(() => {});
  await L.sleep(2500);
  const ev = L.events();
  const types = ev.map((e) => e.event || e.type);
  const edits = ev.filter((e) => (e.event || e.type) === "cell_edit").map((e) => e.cell);
  ok(`app ${lesson}: only the student's edit is a cell_edit`, JSON.stringify(edits) === JSON.stringify([studentCell]), edits);
  // The click's own check (trigger review) may solve the student's step; no tutor write may solve one.
  ok(`app ${lesson}: no step_solved after the attempt is saved`, types.includes("attempt_snapshot") && !ev.slice(types.indexOf("attempt_snapshot")).some((e) => (e.event || e.type) === "step_solved"));
  const completed = ev.filter((e) => (e.event || e.type) === "review_completed");
  ok(`app ${lesson}: two review_completed (first + replay) with watch_ms`, completed.length === 2 && completed.every((e) => e.watch_ms > 0) && completed[1].replay === true,
     completed.map((e) => ({ replay: e.replay, watch_ms: e.watch_ms })));
  ok(`app ${lesson}: slide_viewed logged for both plays`, ev.filter((e) => (e.event || e.type) === "slide_viewed").length === 2 * ev.find((e) => (e.event || e.type) === "review_ready").n_slides, types.filter((t) => /slide|review/.test(t)));
  ok(`app ${lesson}: iframe never reloaded`, await frame.evaluate(() => window.__marker === 1));
  await ctx.close();
}

(async () => {
  const browser = await L.launch();
  try {
    if (which === "rich" || which === "all") await rich(browser);
    if (which === "l10" || which === "all") await l10(browser);
    if (which === "jump" || which === "all") await jump(browser);
    if (which === "app" || which === "all") { await app(browser, "L2"); await app(browser, "L10"); }
  } catch (e) { fails++; console.log("FAIL exception", e.stack); }
  await browser.close();
  console.log(fails ? `${fails} FAILED` : "ALL PASS");
  process.exit(fails ? 1 : 0);
})();
