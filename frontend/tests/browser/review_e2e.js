// End-to-end checks for the tutor review (Task 11 of docs/superpowers/plans/2026-10-20-interactive-answer-review.md).
// E1-E4, E6, E7: PARTICIPANT_ID=2 REVIEW_FORCE_FALLBACK=1 bash ./scripts/start_frontend.sh 8621, no backend.
// E5: the same without REVIEW_FORCE_FALLBACK (no backend). E8: backend up, no REVIEW_FORCE_FALLBACK (one paid call).
//   node frontend/tests/browser/review_e2e.js E1|E2|E3|E4|E5|E7|E8|H1|H2|W1|B1|N1|X1     (E1 runs E6 after it)
// H1, H2: the visual hint (Show hint for step N in the step card), same server as E1.
// W1, B1 (docs/superpowers/plans/2026-10-21-review-pace-scroll-bubble.md), same server as E1:
//   W1 scrolling on a sheet wider than the grid + wheel while waiting for Next,
//   B1 the caption bubble at 1280x720 and 1512x982.
// N1 (docs/superpowers/plans/2026-10-21-teaching-review-click-next.md): click Next after every beat,
//   no auto-advance, Back to the previous beat, Replay of the current beat. Same server as E1.
// X1: Show answer on L10, back to Lessons (mid-review, then after the review ended), open L8: the old
//   review must not replay on the new sheet. The case serves a mock /start-exercise on 8622 itself, so start the
//   frontend with PARTICIPANT_ID=2 REVIEW_FORCE_FALLBACK=1 BACKEND_URL=http://127.0.0.1:8622/ (the other cases
//   run on that server too: nothing listens on 8622 outside X1).
// SHOTS=<dir> sets the screenshot folder.
const L = require("./lib");
const fs = require("fs");
const path = require("path");
const OUT = process.env.SHOTS || path.join(__dirname, "review-out");
fs.mkdirSync(OUT, { recursive: true });
const STORE = path.join(L.UD, "data_store.json");
const which = process.argv[2] || "E1";
let fails = 0;
const ok = (name, pass, info) => { if (!pass) fails++; console.log((pass ? "PASS " : "FAIL ") + name, info === undefined ? "" : JSON.stringify(info).slice(0, 700)); };
const store = () => JSON.parse(fs.readFileSync(STORE, "utf8"));
const ev = () => L.events();
const ofType = (t) => ev().filter((e) => e.type === t);
const norm = (f) => (f || "").toUpperCase().replace(/[\s$]/g, "");

async function newPage(browser, w, h) {
  const ctx = await browser.newContext({ viewport: { width: w || 1440, height: h || 1000 } });
  const page = await ctx.newPage();
  page.__errs = [];
  page.on("pageerror", (e) => page.__errs.push(String(e)));
  return { ctx, page };
}

async function waitFor(frame, fn, arg, ms) {
  const t0 = Date.now();
  while (Date.now() - t0 < (ms || 120000)) {
    try { if (await frame.evaluate(fn, arg)) return true; } catch (e) {}
    await L.sleep(50);
  }
  return false;
}
async function waitUntil(fn, ms) {
  const t0 = Date.now();
  while (Date.now() - t0 < (ms || 30000)) { if (await fn()) return true; await L.sleep(200); }
  return false;
}

const state = (frame) => frame.evaluate(() => ({ slide: _rv.slide, beat: _rv.beat, ready: _rv.ready, playing: _rv.playing, locked: _rv.locked, replay: _rv.replay,
  pos: (document.getElementById("rv-pos") || {}).textContent, caption: (document.getElementById("rv-caption-text") || {}).textContent }));

async function clickCtl(page, frame, id) {
  const box = await (await frame.frameElement()).boundingBox();
  const r = await frame.evaluate((id) => document.getElementById(id).getBoundingClientRect().toJSON(), id);
  await page.mouse.click(box.x + r.left + r.width / 2, box.y + r.top + r.height / 2);
  // A clicked control keeps the focus, and keys on the controls pass the lock: Enter typed later would press it again.
  await frame.evaluate(() => document.activeElement && document.activeElement.blur());
}
const readyNow = () => _rv.ready && !document.getElementById("rv-next").disabled && document.getElementById("rv-next").classList.contains("rv-ready");
async function nextWhenReady(page, frame, shot) {
  await waitFor(frame, readyNow, null, 300000);
  if (shot) await shot();
  await clickCtl(page, frame, "rv-next");
  await L.sleep(150);
}
async function playToEnd(page, frame, shot) {
  let n = 0;
  while ((await state(frame)).playing && n++ < 300) await nextWhenReady(page, frame, shot && (() => shot(n)));
}

const freeCell = (frame) => frame.evaluate(() => { const v = univerAPI.getActiveWorkbook().getActiveSheet().getVisibleRange();
  return columnIndexToLetter(v.endColumn - 1) + (v.endRow - 1); });

/** Real double-click + keys + wheel on a free cell while locked: nothing may change. */
async function typingBlocked(page, frame, tag) {
  const a1 = await freeCell(frame);
  const before = await L.cell(frame, a1);
  const p = await L.cellCentre(page, frame, a1);
  await page.mouse.dblclick(p.x, p.y);
  await page.keyboard.type("999", { delay: 20 });
  await page.keyboard.press("Enter");
  await L.sleep(300);
  const after = await L.cell(frame, a1);
  const q = await frame.evaluate(() => JSON.parse(localStorage.getItem("gm_edit_queue") || "[]"));
  ok(`${tag}: real typing ignored while locked (${a1})`, after.v === before.v && !after.f && !q.length, { before, after, q });
}

// Panel redesign: "Get a hint" became the step card's hint row ("Show hint for step N"); it may be absent
// (step hinted already, or every step done), so a missing hint button counts as off.
const PANEL_BTNS = ["Check my work", "Show answer", "Finish Exercise"];
async function panelDisabled(page) {
  const dis = {};
  for (const n of PANEL_BTNS) {
    const b = page.getByRole("button", { name: n }).first();
    dis[n] = (await b.count()) ? await b.isDisabled() : "missing";
  }
  const h = page.getByRole("button", { name: /^Show hint for step/ }).first();
  dis["Show hint"] = (await h.count()) ? await h.isDisabled() : true;
  return dis;
}
/** During playback: Check/Hint/Show answer/Finish all disabled. */
async function pausedPanel(page, tag) {
  const dis = await panelDisabled(page);
  ok(`${tag}: panel buttons disabled during playback`, Object.values(dis).every((d) => d === true), dis);
}

/** Panel buttons: Check/Hint/Show answer/Finish disabled, chat on, Try a new exercise + Replay review shown. */
async function afterPanel(page, tag) {
  const shown = await page.getByRole("button", { name: "Replay review" }).waitFor({ timeout: 30000 }).then(() => true, () => false);
  await L.sleep(800);
  const dis = await panelDisabled(page);
  const chat = page.locator('[data-testid="stChatInputTextArea"]');
  const chatOn = (await chat.count()) ? await chat.isEnabled() : false;
  ok(`${tag}: after-review panel (Try a new exercise + Replay review, buttons off, chat on)`,
     shown && (await page.getByRole("button", { name: "Try a new exercise" }).count()) === 1 &&
     Object.values(dis).every((d) => d === true) && chatOn, { shown, dis, chatOn });
}

async function stepFormulas(frame, cells) {
  return frame.evaluate((cells) => cells.map(([sheet, a1]) => {
    const ws = univerAPI.getActiveWorkbook().getSheets().find((s) => s.getSheetName() === sheet);
    const g = ws.getRange(a1);
    return { a1, f: g.getFormula() || null, v: g.getValue() };
  }), cells);
}

/** Step cells -> [[sheet, a1, want formula, expected value]] from the seed. */
function stepCells(seedData) {
  const r = seedData.exercise_plan, ev = r.expected_values || {}, first = Object.keys(ev)[0];
  const out = [];
  for (const s of r.exercise_plan.steps) {
    const sheet = s.sheet || first;
    for (const a1 of s.cells) {
      const row = a1.replace(/^[A-Z]+/, "");
      out.push([sheet, a1, s.formula.replace(/\{row\}/g, row), (ev[sheet] || {})[a1]]);
    }
  }
  return out;
}
async function cellsCorrect(frame, seedData, tag) {
  const want = stepCells(seedData);
  const got = await stepFormulas(frame, want.map((w) => [w[0], w[1]]));
  const bad = want.map((w, i) => ({ a1: w[1], want: w[2], f: got[i].f, v: got[i].v, exp: w[3] }))
    .filter((x) => norm(x.f) !== norm(x.want) || (x.exp !== undefined && x.exp !== null && Math.abs(Number(x.v) - Number(x.exp)) > 1e-9));
  ok(`${tag}: all ${want.length} step cells hold the correct formula and value`, !bad.length, bad);
}

async function open(browser, seedFile, lesson, w, h) {
  const seedData = L.seed(seedFile);
  const { ctx, page } = await newPage(browser, w, h);
  const frame = await L.openLesson(page, lesson);
  await frame.evaluate(() => { window.__marker = 1; window.__REVIEW_SPEED__ = 0.05; });
  return { ctx, page, frame, seedData };
}
async function markerKept(frame, tag) {
  ok(`${tag}: iframe never reloaded (__marker === 1)`, await frame.evaluate(() => window.__marker === 1).catch(() => false));
}

/* ---------------- E1 Show answer (L2), then E6 Replay and retry ---------------- */
async function E1(browser) {
  const { ctx, page, frame, seedData } = await open(browser, "seed-L2-v2.json", "L2");
  await L.typeCell(page, frame, "E2", "=SUM(C2,C7)");
  const p3 = await L.cellCentre(page, frame, "E3");
  await page.mouse.dblclick(p3.x, p3.y);
  await page.keyboard.type("=AVER", { delay: 30 });
  // Counts visible Univer formula help / function lists while the review is on (must stay 0).
  await frame.evaluate(() => { window.__POP__ = 0; (function t() { if (document.body.classList.contains("review-on"))
    window.__POP__ = Math.max(window.__POP__, [...document.querySelectorAll('[class~="univer-w-[250px]"]')].filter((e) => e.getClientRects().length).length);
    requestAnimationFrame(t); })(); });
  const t0 = Date.now();
  await page.getByRole("button", { name: "Show answer" }).first().click();
  const bannerOn = await waitFor(frame, () => document.body.classList.contains("review-on") && !!document.getElementById("rv-banner").textContent, null, 2000);
  ok(`E1: banner within 2 s (${Date.now() - t0} ms)`, bannerOn, await frame.evaluate(() => document.getElementById("rv-banner") && document.getElementById("rv-banner").textContent));
  await page.screenshot({ path: `${OUT}/E1-wait.png` });
  await typingBlocked(page, frame, "E1 during wait/playback");
  ok("E1: review plays", await waitFor(frame, () => _rv.playing && document.getElementById("rv-banner").textContent === "The tutor is explaining on your sheet", null, 60000));
  ok("E1: panel note", (await page.getByText("Buttons are paused while the tutor explains.").count()) > 0);
  await pausedPanel(page, "E1");
  await frame.evaluate(() => { window.__REVIEW_SPEED__ = 0.05; });
  await playToEnd(page, frame);
  ok("E1: no formula popup during playback", (await frame.evaluate(() => window.__POP__)) === 0, await frame.evaluate(() => window.__POP__));
  await afterPanel(page, "E1");
  await L.sleep(2000);
  const e = ev(), types = e.map((x) => x.type);
  const iReq = types.indexOf("review_requested"), iDone = types.indexOf("review_completed");
  ok("E1: review_requested{show_answer}", e[iReq] && e[iReq].trigger === "show_answer", e[iReq]);
  ok("E1: step_checked{trigger review}", e.some((x) => x.type === "step_checked" && x.trigger === "review"), e.filter((x) => x.type === "step_checked"));
  const snap = e.find((x) => x.type === "attempt_snapshot");
  const e3 = snap && snap.steps && snap.steps[1] && snap.steps[1].cells && snap.steps[1].cells.E3;
  ok("E1: attempt_snapshot holds E3's committed =AVER", !!e3 && /^=AVER/i.test(e3.formula || ""), e3);
  const ready = e.find((x) => x.type === "review_ready");
  ok("E1: review_ready{fallback, forced}", ready && ready.source === "fallback" && ready.fallback_reason === "forced", ready && { source: ready.source, reason: ready.fallback_reason, n: ready.n_slides, wait_ms: ready.wait_ms });
  const viewed = e.filter((x) => x.type === "slide_viewed" && !x.replay).map((x) => x.slide);
  ok("E1: one slide_viewed per slide", ready && JSON.stringify(viewed) === JSON.stringify([...Array(ready.n_slides).keys()]), viewed);
  const beats = e.filter((x) => x.type === "beat_shown" && !x.replay), nexts = e.filter((x) => x.type === "next_clicked" && !x.replay);
  const nBeats = ready ? (ready.script.slides || []).reduce((t, sl) => {
    const caps = sl.actions.map((a, i) => a.type === "caption" ? i : -1).filter((i) => i >= 0);
    return t + Math.max(caps.length, 1); }, 0) : -1;
  ok(`E1: one beat_shown per beat (${beats.length} of ${nBeats}), each with n_beats`, beats.length === nBeats && beats.every((x) => x.n_beats >= 1 && x.beat < x.n_beats),
     beats.map((x) => [x.slide, x.beat, x.n_beats]));
  ok("E1: one next_clicked per beat, with wait_ms", nexts.length === beats.length && nexts.every((x) => x.wait_ms >= 0 && x.ready_ms >= 0), nexts.length);
  ok("E1: at least one concept slide viewed", e.some((x) => x.type === "slide_viewed" && x.kind === "concept"));
  ok("E1: one review_completed", e.filter((x) => x.type === "review_completed").length === 1 && iDone > iReq);
  const ld = e.filter((x) => x.type === "lesson_done");
  ok("E1: lesson_done{via review} once", ld.length === 1 && ld[0].via === "review", ld);
  // Edits are drained (and written) at the lock snapshot, so judge by their client t_ms.
  const edits = e.filter((x) => x.type === "cell_edit");
  const between = edits.filter((x) => x.t_ms > e[iReq].t_ms && x.t_ms < e[iDone].t_ms).map((x) => x.cell);
  ok("E1: cell_edit only for E2 + E3; after the click only E3 (the open edit committed at the lock)", JSON.stringify(edits.map((x) => x.cell)) === JSON.stringify(["E2", "E3"]) &&
     JSON.stringify(between) === JSON.stringify(["E3"]) && between.length === 1, edits.map((x) => [x.t_ms - e[iReq].t_ms, x.cell, x.content]));
  ok("E1: no step_solved after review_requested", !e.slice(iReq).some((x) => x.type === "step_solved"));
  await cellsCorrect(frame, seedData, "E1");
  await page.screenshot({ path: `${OUT}/E1-after.png` });
  // Typing after the review: works; logged at the next drain (Replay review below), with try 1.
  const free = await freeCell(frame);
  await L.typeCell(page, frame, free, "55");
  ok(`E1: typing after the review works (${free})`, Number((await L.cell(frame, free)).v) === 55);
  // The formula help still shows for the student after the review (a single click, so typing replaces the 55).
  const pf = await L.cellCentre(page, frame, free);
  await page.mouse.click(pf.x, pf.y);
  await page.keyboard.type("=SUMIF(", { delay: 30 });
  await L.sleep(500);
  const popAfter = await frame.evaluate(() => [...document.querySelectorAll('[class~="univer-w-[250px]"]')].filter((e) => e.getClientRects().length).length);
  ok("E1: formula popup shows for the student after the review", popAfter >= 1, popAfter);
  await page.keyboard.press("Escape");
  await L.sleep(300);
  await markerKept(frame, "E1");
  ok("E1: no page errors", !page.__errs.length, page.__errs);

  /* E6 */
  const doneBefore = await page.locator('.st-key-step_strip button:text-is("✓")').count();
  await page.getByRole("button", { name: "Replay review" }).click();
  ok("E6: Replay review plays again", await waitFor(frame, () => _rv.playing && _rv.replay, null, 30000));
  await L.sleep(1500);  // let the rerun that sets state "playing" land
  ok("E6: panel note", (await page.getByText("Buttons are paused while the tutor explains.").count()) > 0);
  await pausedPanel(page, "E6");
  const doneDuring = await page.locator('.st-key-step_strip button:text-is("✓")').count();
  ok("E6: struck steps kept during replay", doneDuring === doneBefore, { doneBefore, doneDuring });
  await frame.evaluate(() => { window.__REVIEW_SPEED__ = 0.05; });
  await playToEnd(page, frame);
  await afterPanel(page, "E6");
  await L.sleep(2000);
  const e2 = ev();
  const fe = e2.find((x) => x.type === "cell_edit" && x.cell === free);
  ok("E1: the after-review edit is a cell_edit with try 1", fe && fe.try === 1, fe);
  ok("E6: review_replay_requested", e2.some((x) => x.type === "review_replay_requested"));
  const rep = e2.slice(e2.findIndex((x) => x.type === "review_replay_requested")).filter((x) => /^slide_|^review_completed/.test(x.type));
  ok("E6: replay events tagged replay: true, ends with review_completed", rep.length > 1 && rep.every((x) => x.replay === true) && rep[rep.length - 1].type === "review_completed", rep.map((x) => [x.type, x.slide, x.replay]));
  await cellsCorrect(frame, seedData, "E6");
  await markerKept(frame, "E6");
  await page.getByRole("button", { name: "Try a new exercise" }).click();
  const err = await page.getByText("Could not generate exercise").waitFor({ timeout: 90000 }).then(() => true, () => false);
  ok("E6: Try a new exercise -> generation fails with the existing error (backend down)", err);
  await page.screenshot({ path: `${OUT}/E6-retry-error.png` });
  const e3b = ev();
  const ne = e3b.find((x) => x.type === "new_exercise_requested");
  const after = e3b.slice(e3b.indexOf(ne) + 1);
  ok("E6: new_exercise_requested{retry}", ne && ne.reason === "retry", ne);
  ok("E6: exercise_try is 2 in the store; later events carry try 2", store().exercise_try === 2 && after.every((x) => x.try === 2),
     { store_try: store().exercise_try, after: after.map((x) => [x.type, x.try]) });
  await ctx.close();
}

/* ---------------- E2 Finish (L10) ---------------- */
async function E2(browser) {
  const { ctx, page, frame, seedData } = await open(browser, "seed-L10-v2.json", "L10");
  await page.getByRole("button", { name: "Finish Exercise" }).click();
  ok("E2: review plays", await waitFor(frame, () => _rv.playing && _rv.payload, null, 60000));
  await frame.evaluate(() => { window.__REVIEW_SPEED__ = 0.05; });
  const payload = await frame.evaluate(() => _rv.payload);
  ok("E2: at least 2 slides", payload.slides.length >= 2, payload.slides.length);
  while ((await state(frame)).slide < 1) await nextWhenReady(page, frame);  // -> slide 2 (index 1)
  await waitFor(frame, () => _rv.slide === 1 && _rv.beat === 0 && _rv.ready);
  await page.screenshot({ path: `${OUT}/E2-slide2.png` });
  // Back at real speed, so slide 1's writes do not land before we look.
  await frame.evaluate(() => { window.__REVIEW_SPEED__ = 1; });
  await clickCtl(page, frame, "rv-back");
  await L.sleep(400);
  const st0 = payload.start_states[0];
  const got0 = await stepFormulas(frame, st0.map((x) => [x.sheet, String.fromCharCode(65 + x.c) + (x.r + 1)]));
  const bad0 = st0.map((x, i) => ({ a1: got0[i].a1, want: x.content, got: got0[i].f || (got0[i].v === null ? null : String(got0[i].v)) }))
    .filter((x) => (x.want || null) !== (x.got || null));
  const s = await state(frame);
  const lastBeat0 = payload.slides[0].actions.filter((a) => a.type === "caption").length - 1;
  const writes0 = payload.slides[0].actions.some((a) => ["type_formula", "commit", "fill", "set_value"].includes(a.type));
  ok("E2: Back from slide 2 goes to slide 1's last beat and restores its start content",
     s.slide === 0 && s.beat === Math.max(lastBeat0, 0) && (writes0 || !bad0.length), { slide: s.slide, beat: s.beat, bad0 });
  await frame.evaluate(() => { window.__REVIEW_SPEED__ = 0.05; });
  while ((await state(frame)).slide < 1) await nextWhenReady(page, frame);
  await waitFor(frame, () => _rv.slide === 1 && _rv.ready);
  await clickCtl(page, frame, "rv-replay");
  await L.sleep(300);
  ok("E2: Replay stays on slide 2", (await state(frame)).slide === 1);
  await playToEnd(page, frame);
  await afterPanel(page, "E2");
  await L.sleep(2000);
  const e = ev();
  const rq = e.find((x) => x.type === "review_requested");
  ok("E2: review_requested{finish}", rq && rq.trigger === "finish", rq);
  const rp = e.filter((x) => x.type === "slide_replayed").map((x) => [x.slide, x.how]);
  ok("E2: slide_replayed back then replay", JSON.stringify(rp) === JSON.stringify([[0, "back"], [1, "replay"]]), rp);
  const ready = e.find((x) => x.type === "review_ready");
  const fills = (ready.script.slides || []).flatMap((sl) => sl.actions.filter((a) => a.type === "fill").map((a) => a.range));
  console.log("  E2 statuses:", JSON.stringify((e.find((x) => x.type === "attempt_snapshot").steps || []).map((x) => x.status)), "fills:", JSON.stringify(fills));
  await frame.evaluate(() => univerAPI.getActiveWorkbook().setActiveSheet(univerAPI.getActiveWorkbook().getSheets().find((s) => s.getSheetName() === "Summary")));
  await cellsCorrect(frame, seedData, "E2 (fill over 8 cells x 3 steps)");
  await page.screenshot({ path: `${OUT}/E2-after.png` });
  ok("E2: no cell_edit at all", !e.some((x) => x.type === "cell_edit"), e.filter((x) => x.type === "cell_edit"));
  await markerKept(frame, "E2");
  ok("E2: no page errors", !page.__errs.length, page.__errs);
  await ctx.close();
}

/* ---------------- E3 Leave prompt ---------------- */
async function E3(browser) {
  let { ctx, page, frame } = await open(browser, "seed-L2-v2.json", "L2");
  await page.getByRole("button", { name: "← Lessons" }).click();
  const dlg = page.getByText("before you leave?");
  ok("E3: leave dialog shown", await dlg.waitFor({ timeout: 15000 }).then(() => true, () => false), await dlg.first().textContent().catch(() => null));
  await page.screenshot({ path: `${OUT}/E3-dialog.png` });
  await page.getByRole("button", { name: "No", exact: true }).click();
  const done = await page.locator(".st-key-start_L2_True button").waitFor({ timeout: 30000 }).then(() => true, () => false);
  ok("E3 No: learning path shows L2 Completed", done && (await page.locator(".st-key-start_L2_True button").textContent()).includes("Completed"));
  await page.screenshot({ path: `${OUT}/E3-no-path.png` });
  await L.sleep(1000);
  let e = ev();
  ok("E3 No: leave_prompt_shown, leave_prompt_answered{no}, lesson_done{leave}",
     e.some((x) => x.type === "leave_prompt_shown") && e.some((x) => x.type === "leave_prompt_answered" && x.answer === "no") &&
     e.filter((x) => x.type === "lesson_done").length === 1 && e.find((x) => x.type === "lesson_done").via === "leave",
     e.map((x) => [x.type, x.answer || x.via || ""]));
  ok("E3 No: no review", !e.some((x) => /^review_/.test(x.type)));
  await ctx.close();

  ({ ctx, page, frame } = await open(browser, "seed-L2-v2.json", "L2"));
  await page.getByRole("button", { name: "← Lessons" }).click();
  await page.getByText("before you leave?").waitFor({ timeout: 15000 });
  await page.getByRole("button", { name: "Yes", exact: true }).click();
  ok("E3 Yes: review starts", await waitFor(frame, () => _rv.playing, null, 60000));
  await frame.evaluate(() => { window.__REVIEW_SPEED__ = 0.05; });
  await playToEnd(page, frame);
  await afterPanel(page, "E3 Yes");
  await L.sleep(1500);
  e = ev();
  const rq = e.find((x) => x.type === "review_requested");
  ok("E3 Yes: review_requested{leave_prompt}, leave_prompt_answered{yes}, lesson_done{review}",
     rq && rq.trigger === "leave_prompt" && e.some((x) => x.type === "leave_prompt_answered" && x.answer === "yes") &&
     (e.find((x) => x.type === "lesson_done") || {}).via === "review", e.map((x) => [x.type, x.answer || x.via || x.trigger || ""]));
  await markerKept(frame, "E3 Yes");
  await ctx.close();
}

/* ---------------- E4 Reload mid-review (L2) ---------------- */
async function E4(browser) {
  const { ctx, page, frame, seedData } = await open(browser, "seed-L2-v2.json", "L2");
  await page.getByRole("button", { name: "Show answer" }).first().click();
  await waitFor(frame, () => _rv.playing, null, 60000);
  await frame.evaluate(() => { window.__REVIEW_SPEED__ = 0.05; });
  for (let n = 0; n < 20 && (await state(frame)).slide < 1; n++) await nextWhenReady(page, frame);
  ok("E4: on slide 2", await waitFor(frame, () => _rv.slide === 1, null, 10000));
  await page.reload();
  const f2 = await L.univerFrame(page);
  await L.sleep(1000);
  await afterPanel(page, "E4");
  await L.sleep(3000);
  const st = await f2.evaluate(() => ({ on: document.body.classList.contains("review-on"), playing: _rv.playing, locked: _rv.locked }));
  ok("E4: no banner or controls after the reload", !st.on && !st.playing && !st.locked, st);
  await cellsCorrect(f2, seedData, "E4");
  const ab = ofType("review_abandoned");
  ok("E4: review_abandoned{reload, last_slide >= 1}", ab.length === 1 && ab[0].reason === "reload" && ab[0].last_slide >= 1, ab);
  await page.screenshot({ path: `${OUT}/E4-after-reload.png` });
  ok("E4: no page errors", !page.__errs.length, page.__errs);
  await ctx.close();
}

/* ---------------- E5 LLM failure (no REVIEW_FORCE_FALLBACK, no backend) ---------------- */
async function E5(browser) {
  const { ctx, page, frame, seedData } = await open(browser, "seed-L2-v2.json", "L2");
  const t0 = Date.now();
  await page.getByRole("button", { name: "Show answer" }).first().click();
  ok("E5: review plays", await waitFor(frame, () => _rv.playing, null, 70000));
  const secs = (Date.now() - t0) / 1000;
  await frame.evaluate(() => { window.__REVIEW_SPEED__ = 0.05; });
  const ready = ofType("review_ready")[0];
  ok(`E5: review_ready{fallback, error} (${secs.toFixed(1)} s to play)`, ready && ready.source === "fallback" && ready.fallback_reason === "error" && secs < 10, ready && { source: ready.source, reason: ready.fallback_reason, wait_ms: ready.wait_ms });
  await playToEnd(page, frame);
  await afterPanel(page, "E5");
  ok("E5: no 'Could not reach the server' text", (await page.getByText("Could not reach the server").count()) === 0);
  await cellsCorrect(frame, seedData, "E5");
  await markerKept(frame, "E5");
  await ctx.close();
}

/* ---------------- E7 Marks with the rich fixture ---------------- */
async function E7(browser, w, h) {
  const tag = `E7 ${w}x${h}`;
  const { ctx, page, frame } = await open(browser, "seed-L2-v2.json", "L2", w, h);
  // The fixture's attempt: E2 =SUM(C2,C7), E3 right (typed for real so the sheet matches).
  await L.typeCell(page, frame, "E2", "=SUM(C2,C7)");
  await L.typeCell(page, frame, "E3", "=AVERAGE(C2:C7)");
  // Frame fills the window height (FRAME_VIEWPORT_GAP 135): iframe tall, no page scroll, panel as tall as the iframe.
  const lay = await page.evaluate(() => {
    const f = document.querySelector('.st-key-ex_frame iframe[data-testid="stIFrame"]').getBoundingClientRect();
    const ex = document.querySelector(".st-key-ex_frame").getBoundingClientRect();
    const p = document.querySelector('[class*="st-key-tutor_panel"]').getBoundingClientRect();
    const sc = document.querySelector('[data-testid="stMain"]') || document.scrollingElement;
    return { ih: innerHeight, iframe: f.height, exBottom: ex.bottom, panel: p.height, scroll: sc.scrollHeight - sc.clientHeight };
  });
  ok(`${tag}: frame fills the window`, lay.iframe >= lay.ih - 145 && lay.exBottom <= lay.ih && Math.abs(lay.panel - lay.iframe) <= 2 && lay.scroll <= 0, lay);
  ok(`${tag}: canvas fills the iframe`, await frame.evaluate(() => { const c = [...document.querySelectorAll("canvas")].reduce((a, b) => (b.height > a.height ? b : a));
    return c.getBoundingClientRect().bottom >= innerHeight - 60; }), await frame.evaluate(() => [innerHeight, ...[...document.querySelectorAll("canvas")].map((c) => Math.round(c.getBoundingClientRect().bottom))]));
  await page.screenshot({ path: `${OUT}/E7-${w}x${h}-before.png` });
  // Calling startReview directly skips Streamlit, so the panel buttons look active here; that is expected.
  const payload = JSON.parse(fs.readFileSync(path.join(__dirname, "fixtures", "l2-rich.json"), "utf8"));
  await frame.evaluate(() => { window.__REVIEW_SPEED__ = 0.3; });
  await frame.evaluate(() => lockForReview());
  ok(`${tag}: startReview`, await frame.evaluate((p) => startReview(p), payload));
  await playToEnd(page, frame, async (n) => {
    await L.sleep(300);
    const marks = await frame.evaluate(() => Array.from(document.querySelectorAll("#rv-marks > *")).map((g) => g.getAttribute("class")).concat(
      Array.from(document.querySelectorAll(".rv-tab")).map((t) => "tab:" + t.textContent)));
    console.log(`  ${tag} slide ${n}: marks ${JSON.stringify(marks)}`);
    await page.screenshot({ path: `${OUT}/E7-${w}x${h}-slide${n}.png` });
  });
  await markerKept(frame, tag);
  ok(`${tag}: no page errors`, !page.__errs.length, page.__errs);
  await ctx.close();
}

/* ---------------- E8 One real LLM run (L10) ---------------- */
async function E8(browser) {
  const { ctx, page, frame, seedData } = await open(browser, "seed-L10-v2.json", "L10");
  await frame.evaluate(() => { window.__REVIEW_SPEED__ = undefined; });
  await frame.evaluate(() => univerAPI.getActiveWorkbook().setActiveSheet(univerAPI.getActiveWorkbook().getSheets().find((s) => s.getSheetName() === "Summary")));
  await L.sleep(800);
  // The seed has step 1 right (D2:D9) and step 3 empty. E2 (step 2) gets a wrong range: the visit-type
  // condition looks in Department (C:C) instead of Visit Type (D:D). So: one good, one mistake, one empty step.
  const wcell = process.env.E8_CELL || "E2";
  const wrong = process.env.E8_WRONG || "=COUNTIFS('Appointment Log'!C:C,A2,'Appointment Log'!E:E,B2,'Appointment Log'!C:C,C2)";
  await L.typeCell(page, frame, wcell, wrong);
  console.log(`  E8 ${wcell} after typing:`, JSON.stringify(await L.cell(frame, wcell, "Summary")));
  await page.screenshot({ path: `${OUT}/E8-before.png` });
  // Probe: every change of (active sheet, number of marks drawn), to time how long marks stay on a sheet.
  await frame.evaluate(() => {
    window.__VIS__ = []; let last = "";
    (function tick() {
      const sh = univerAPI.getActiveWorkbook().getActiveSheet().getSheetName();
      const n = document.querySelectorAll("#rv-marks > g").length + document.querySelectorAll(".rv-tab").length;
      const k = sh + "|" + n;
      if (k !== last) { last = k; window.__VIS__.push({ t: Date.now(), sheet: sh, marks: n }); }
      requestAnimationFrame(tick);
    })();
  });
  const t0 = Date.now();
  await page.getByRole("button", { name: "Show answer" }).first().click();
  ok("E8: review plays", await waitFor(frame, () => _rv.playing, null, 90000));
  console.log(`  E8 click to playing: ${((Date.now() - t0) / 1000).toFixed(1)} s`);
  const ready = ofType("review_ready")[0];
  ok("E8: review_ready{source llm}", ready && ready.source === "llm", ready && { source: ready.source, reason: ready.fallback_reason, wait_ms: ready.wait_ms, n: ready.n_slides });
  fs.writeFileSync(path.join(OUT, "E8-review_ready.json"), JSON.stringify(ready, null, 2));
  fs.writeFileSync(path.join(OUT, "E8-attempt.json"), JSON.stringify(ofType("attempt_snapshot")[0], null, 2));
  const captions = [];
  const tw = Date.now();
  // Normal speed. Sample captions while each slide plays; screenshot once it is done.
  let n = 0;
  while ((await state(frame)).playing && n < 300) {
    n++;
    const seen = new Set();
    while (!(await state(frame)).ready) {
      const s = await state(frame);
      if (s.caption && !seen.has(s.caption)) { seen.add(s.caption); captions.push([n, s.caption]); await page.screenshot({ path: `${OUT}/E8-slide${n}-c${seen.size}.png` }); }
      const away = await frame.evaluate(() => { const sh = univerAPI.getActiveWorkbook().getActiveSheet().getSheetName();
        return sh !== "Summary" && document.querySelectorAll("#rv-marks > g").length ? sh : ""; });
      if (away && !seen.has("away:" + away)) { seen.add("away:" + away); await page.screenshot({ path: `${OUT}/E8-slide${n}-on-${away.replace(/\W+/g, "_")}.png` }); }
      await L.sleep(250);
    }
    const s = await state(frame);
    if (s.caption && !seen.has(s.caption)) captions.push([n, s.caption]);
    await page.screenshot({ path: `${OUT}/E8-slide${n}-end.png` });
    const sl = await frame.evaluate(() => ({ kind: _rv.payload.slides[_rv.slide].kind, sheet: univerAPI.getActiveWorkbook().getActiveSheet().getSheetName() }));
    console.log(`  E8 slide ${n} (${sl.kind}) ends on sheet ${sl.sheet}`);
    if (sl.kind === "tip") ok("E8: tip slide ends on Summary", sl.sheet === "Summary", sl);
    await nextWhenReady(page, frame);
  }
  console.log(`  E8 watched ${n} slides in ${((Date.now() - tw) / 1000).toFixed(0)} s`);
  // Mark dwell off Summary: each span where marks show on another sheet, until the sheet or the marks change away.
  const vis = await frame.evaluate(() => window.__VIS__);
  const spans = [];
  for (let i = 0; i < vis.length; i++) {
    if (vis[i].sheet === "Summary" || !vis[i].marks || (i && vis[i - 1].sheet === vis[i].sheet && vis[i - 1].marks)) continue;
    let j = i + 1;
    while (j < vis.length && vis[j].sheet === vis[i].sheet && vis[j].marks) j++;
    spans.push({ sheet: vis[i].sheet, ms: (j < vis.length ? vis[j].t : Date.now()) - vis[i].t });
  }
  console.log("  E8 off-Summary mark spans:", JSON.stringify(spans));
  console.log("  E8 holds:", JSON.stringify(await frame.evaluate(() => window.__RV_HOLDS__ || [])));
  fs.writeFileSync(path.join(OUT, "E8-script.json"), JSON.stringify(await frame.evaluate(() => _rv.payload), null, 2));
  if (spans.length) ok("E8: off-Summary marks show >= 2.5 s", spans.every((x) => x.ms >= 2500), spans);
  fs.writeFileSync(path.join(OUT, "E8-captions.json"), JSON.stringify(captions, null, 2));
  await afterPanel(page, "E8");
  await L.sleep(1500);
  await frame.evaluate(() => univerAPI.getActiveWorkbook().setActiveSheet(univerAPI.getActiveWorkbook().getSheets().find((s) => s.getSheetName() === "Summary")));
  await cellsCorrect(frame, seedData, "E8");
  if (process.env.E8_NO_CHAT === "1") { ok("E8: no page errors", !page.__errs.length, page.__errs); await ctx.close(); return; }
  // One short chat message: the formula guard must be off after the review.
  const chat = page.locator('[data-testid="stChatInputTextArea"]');
  await chat.fill("What formula goes in D2?");
  await chat.press("Enter");
  const tc = Date.now();
  await waitUntil(async () => ofType("chat_message").some((x) => x.role === "assistant"), 90000);
  const reply = ofType("chat_message").find((x) => x.role === "assistant");
  console.log(`  E8 chat reply in ${((Date.now() - tc) / 1000).toFixed(1)} s:`, JSON.stringify(reply && reply.text));
  ok("E8: chat reply may name the formula (guard off)", !!reply && /COUNTIFS/i.test(reply.text), reply && reply.text);
  await page.screenshot({ path: `${OUT}/E8-chat.png` });
  await markerKept(frame, "E8");
  ok("E8: no page errors", !page.__errs.length, page.__errs);
  await ctx.close();
}

/* ---------------- H1, H2 Visual hint (no lock, no LLM) ---------------- */
const hintState = (frame) => frame.evaluate(() => ({
  on: document.body.classList.contains("hint-on"), hintOn: _hint.on, marks: _rv.marks.length,
  boxes: document.querySelectorAll("#rv-marks .rv-box").length, circles: document.querySelectorAll("#rv-marks .rv-circle").length,
  arrows: document.querySelectorAll("#rv-marks .rv-arrow").length, tabs: [...document.querySelectorAll(".rv-tab")].map((t) => t.textContent),
  caption: (document.getElementById("rv-caption-text") || {}).textContent || "", cleared: window.__HINT_CLEARED__ || null,
  bubble: (() => { const b = document.getElementById("rv-bubble"); return !!b && getComputedStyle(b).display !== "none"; })(),
  locked: _rv.locked, reviewOn: document.body.classList.contains("review-on"),
  shield: (() => { const el = document.getElementById("rv-shield"); return !!el && getComputedStyle(el).display !== "none"; })(),
  sheet: univerAPI.getActiveWorkbook().getActiveSheet().getSheetName() }));

async function H1(browser) {
  const { ctx, page, frame } = await open(browser, "seed-L2-v2.json", "L2");
  const t0 = Date.now();
  await page.getByRole("button", { name: /^Show hint for step/ }).first().click();
  // Marks draw 600-900 ms apart (x __REVIEW_SPEED__ 0.05 here).
  const drawn = await waitFor(frame, () => _rv.marks.length === 3 && document.querySelectorAll("#rv-marks .rv-arrow").length === 1, null, 3000);
  const ms = Date.now() - t0;
  const s = await hintState(frame);
  ok("H1: caption shows in the bubble", s.bubble, s);
  ok(`H1: hint drawn within 3 s (${ms} ms after the click)`, drawn && s.on && s.marks === 3 && s.boxes === 2 && s.arrows === 1, s);
  ok("H1: caption is the hint text", s.caption.startsWith("Hint for step 1"), s.caption);
  ok("H1: target tab reads step 1", s.tabs.includes("step 1"), s.tabs);
  ok("H1: chat shows the same text", (await page.getByText(s.caption, { exact: false }).count()) > 0);
  ok("H1: sheet not locked", !s.locked && !s.reviewOn && !s.shield, s);
  ok("H1: hint row shows the used hint for step 1 (no hint button)", (await page.locator(".st-key-hint_0 button").count()) === 0 &&
     (await page.locator(".st-key-hint_row").textContent()).includes("Hint for step 1:"));
  await L.sleep(600);
  await page.screenshot({ path: `${OUT}/H1-hint.png` });
  // Scroll the grid: the marks stay and follow the cells.
  const c2 = await L.cellCentre(page, frame, "C4");
  await page.mouse.move(c2.x, c2.y);
  await page.mouse.wheel(0, 40);   // a small scroll keeps the marks on screen for the screenshot
  await L.sleep(800);
  const sc = await frame.evaluate(() => {
    const ws = univerAPI.getActiveWorkbook().getActiveSheet();
    const box = document.querySelector("#rv-marks .rv-box");
    return { scrollY: _rvRender().scene.getViewport("viewMain").viewportScrollY, y: box ? Number(box.getAttribute("y")) : null,
             want: rangeScreenRect(ws, 1, 4, 1, 4).top + 1, on: _hint.on, marks: _rv.marks.length };
  });
  ok("H1: scrolled, marks still there and aligned to E2", sc.scrollY > 0 && sc.on && sc.marks === 3 && sc.y !== null && Math.abs(sc.y - sc.want) < 1.5, sc);
  await page.screenshot({ path: `${OUT}/H1-scrolled.png` });
  await page.mouse.wheel(0, -40);
  await L.sleep(500);
  await L.typeCell(page, frame, "E2", "=SUM(C2:C7)");
  const s2 = await hintState(frame);
  ok("H1: selecting a cell clears the hint", s2.cleared === "select" && s2.marks === 0 && !s2.on && !s2.hintOn && s2.caption === "" && !s2.bubble, s2);
  const e2 = await L.cell(frame, "E2");
  const q = await frame.evaluate(() => JSON.parse(localStorage.getItem("gm_edit_queue") || "[]"));
  ok("H1: the student's edit landed and is logged", norm(e2.f) === "=SUM(C2:C7)" && q.some((x) => x.cell === "E2" && norm(x.formula || x.f || x.text) === "=SUM(C2:C7)") ||
     (norm(e2.f) === "=SUM(C2:C7)" && ev().some((x) => x.type === "cell_edit" && x.cell === "E2")), { e2, q: q.slice(-3) });
  await page.screenshot({ path: `${OUT}/H1-cleared.png` });
  await L.sleep(2500);
  const hr = ofType("hint_requested");
  ok("H1: one hint_requested with ranges and marks", hr.length === 1 && hr[0].marks === 3 && JSON.stringify(hr[0].ranges) === JSON.stringify([{ sheet: "Training Attendance", ranges: ["E2"] }]), hr);
  await markerKept(frame, "H1");
  ok("H1: no page errors", !page.__errs.length, page.__errs);
  await ctx.close();
}

async function H2(browser) {
  const { ctx, page, frame } = await open(browser, "seed-L10-v2.json", "L10");
  await frame.evaluate(() => { const wb = univerAPI.getActiveWorkbook(); wb.setActiveSheet(wb.getSheets().find((s) => s.getSheetName() === "Appointment Log")); });
  await L.sleep(1500);
  await frame.evaluate(() => { window.__HINT_MS__ = 3000; window.__HINT_CLEARED__ = null; });
  await page.getByRole("button", { name: /^Show hint for step/ }).first().click();
  const drawn = await waitFor(frame, () => _hint.on && document.querySelectorAll("#rv-marks .rv-arrow").length === 1, null, 6000);
  const s = await hintState(frame);
  console.log("  H2 hint:", JSON.stringify(s));
  ok("H2: switched to Summary, circles + arrow, tab names Appointment Log", drawn && s.sheet === "Summary" && s.circles >= 2 && s.arrows === 1 &&
     s.tabs.some((t) => t.includes("Appointment Log")), s);
  ok("H2: sheet not locked", !s.locked && !s.reviewOn && !s.shield, s);
  await page.screenshot({ path: `${OUT}/H2-hint.png` });
  const payload = await frame.evaluate(() => JSON.parse(_hint.sig));
  ok("H2: cleared by the timeout when untouched", await waitFor(frame, () => window.__HINT_CLEARED__ === "timeout" && !_rv.marks.length && !document.body.classList.contains("hint-on"), null, 5000),
     await hintState(frame));
  await markerKept(frame, "H2");
  // The same hint drawn again (as after a reload), then Show answer: the review clears it.
  await frame.evaluate((p) => { window.__HINT_MS__ = 60000; showHintMarks(p); }, payload);
  await waitFor(frame, () => _hint.on && _rv.marks.length >= 2, null, 3000);
  await page.getByRole("button", { name: "Show answer" }).first().click();
  ok("H2: review starts with the hint off", await waitFor(frame, () => _rv.playing && !_hint.on, null, 60000) &&
     (await frame.evaluate(() => window.__HINT_CLEARED__)) === "review" &&
     !(await frame.evaluate(() => document.body.classList.contains("hint-on"))), await hintState(frame));
  ok("H2: no page errors", !page.__errs.length, page.__errs);
  await ctx.close();
}

/* ---------------- W1, P1, B1, T1: pace, scrolling, Pause/Play, caption bubble ---------------- */
const fixture = (name) => JSON.parse(fs.readFileSync(path.join(__dirname, "fixtures", name), "utf8"));
const toSheet = (frame, name) => frame.evaluate((n) => { const wb = univerAPI.getActiveWorkbook(); wb.setActiveSheet(wb.getSheets().find((s) => s.getSheetName() === n)); }, name);
const scrollXY = (frame) => frame.evaluate(() => { const v = _rvRender().scene.getViewport("viewMain"); return [Math.round(v.viewportScrollX), Math.round(v.viewportScrollY)]; });

/** Each mark as drawn (an arrow's start only when its ends do not fit together), and after every action the typing
 *  cell (right after typing, or with the newest mark / caption anchor when both fit), must be inside the grid. */
async function watchVisibility(frame) {
  await frame.evaluate(() => {
    window.__VIS_LOG__ = [];
    const area = () => { const a = _rvBubbleArea(); return { l: a.left - 4, t: a.top - 4, r: a.right + 4, b: a.bottom + 4 }; };
    const full = (g) => {   // frozen rows / columns sit above / left of the scrolling area and never scroll
      const p = _rvPart(g), r = _rvLTRB(_rvRect(p)), B = area(), fr = univerAPI.getActiveWorkbook().getActiveSheet().getFreeze();
      return (p.c1 < Math.max(fr.startColumn, 0) || r.left >= B.l - 1) && (p.r1 < Math.max(fr.startRow, 0) || r.top >= B.t - 1) &&
             r.right <= B.r + 1 && r.bottom <= B.b + 1; };
    const fits = (gs) => { const r = _rvRect(_rvUnion(gs)), B = area(); return r.width <= B.r - B.l && r.height <= B.b - B.t; };
    const here = (g) => g && g.sheet === _rvActiveName();
    const scrollX = () => _rvRender().scene.getViewport("viewMain").viewportScrollX;
    const mark = _rvMark;   // a mark is checked as it is drawn (the student may scroll it away while waiting for Next)
    window._rvMark = function (a) {
      mark(a);
      const e = { slide: _rv.slide, type: a.type, scroll: [scrollX()], bad: [] };
      const gs = a.type === "arrow" ? [a.from, a.to] : [a.range];
      if (here(gs[0])) (fits(gs) ? gs : gs.slice(0, 1)).forEach((g) => { if (!full(g)) e.bad.push("mark " + JSON.stringify(g)); });
      window.__VIS_LOG__.push(e);
    };
    const orig = _rvAct;
    window._rvAct = async function (a, token, ed) {
      const t0 = Date.now();
      await orig(a, token, ed);
      if (token !== _rv.token || _rv.fast) return;   // fast-forward (Back, Replay) is not shown to the student
      const e = { slide: _rv.slide, type: a.type, scroll: [scrollX()], bad: [] };
      const tc = _rvTypingCell();
      if (tc) {
        const other = a.type === "caption" ? (here(_rv.anchor) ? [_rv.anchor] : []) : _rvNewestMark();
        if ((a.type === "type_formula" || fits([tc].concat(other))) && !full(tc)) e.bad.push("typing " + JSON.stringify(tc));
      }
      window.__VIS_LOG__.push(e);
    };
  });
}

async function W1(browser) {
  const tag = "W1 1280x720";
  const { ctx, page, frame } = await open(browser, "seed-L10-v2.json", "L10", 1280, 720);
  await toSheet(frame, "Summary");
  await L.sleep(800);
  const wide = await frame.evaluate(() => { const m = _rvMainBox(), ws = univerAPI.getActiveWorkbook().getActiveSheet();
    return { cols: rangeScreenRect(ws, 0, 0, 0, 5).width, grid: m.right - m.left }; });
  ok(`${tag}: Summary A..F is wider than the grid`, wide.cols > wide.grid, wide);
  await watchVisibility(frame);
  await frame.evaluate(() => { window.__REVIEW_SPEED__ = 0.05; });
  await frame.evaluate(() => lockForReview());
  ok(`${tag}: startReview`, await frame.evaluate((p) => startReview(p), fixture("l10-wide.json")));
  // Wait for Next on the wide slide (step 3), look around with the wheel, then Next.
  while ((await state(frame)).slide < 3) await nextWhenReady(page, frame);
  await waitFor(frame, () => _rv.slide === 3 && _rv.marks.length > 0 && _rv.ready, null, 20000);
  const st0 = await state(frame);
  const fb = await (await frame.frameElement()).boundingBox();
  const mid = await frame.evaluate(() => { const m = _rvMainBox(); return { x: (m.left + m.right) / 2, y: (m.top + m.bottom) / 2 }; });
  const s0 = await scrollXY(frame);
  await page.mouse.move(fb.x + mid.x, fb.y + mid.y);
  await page.mouse.wheel(300, 0);
  await L.sleep(500);
  await page.mouse.wheel(0, 200);
  await L.sleep(500);
  const s1 = await scrollXY(frame);
  ok(`${tag}: the wheel scrolls the grid while waiting for Next`, s1[0] !== s0[0] && s1[1] !== s0[1], { s0, s1 });
  await page.screenshot({ path: `${OUT}/W1-waiting-scrolled.png` });
  await typingBlocked(page, frame, `${tag} waiting for Next`);
  await page.keyboard.down("Control");
  await page.mouse.move(fb.x + mid.x, fb.y + mid.y);
  await page.mouse.wheel(0, -200);
  await page.keyboard.up("Control");
  await L.sleep(400);
  const zoom = await frame.evaluate(() => univerAPI.getActiveWorkbook().getActiveSheet().getZoom());
  ok(`${tag}: ctrl + wheel does not zoom`, zoom === 1, zoom);
  const st1 = await state(frame);
  ok(`${tag}: still waiting on the same beat, still locked`, st1.ready && st1.locked && st1.slide === st0.slide && st1.beat === st0.beat, { st0, st1 });
  await playToEnd(page, frame);
  const log = await frame.evaluate(() => window.__VIS_LOG__);
  const bad = log.filter((e) => e.bad.length);
  ok(`${tag}: after every action (${log.length}) the newest mark and the typing cell are on screen`, log.length > 20 && !bad.length, bad);
  ok(`${tag}: the grid scrolled sideways during the review`, new Set(log.map((e) => Math.round(e.scroll[0]))).size > 1, [...new Set(log.map((e) => Math.round(e.scroll[0])))]);
  await markerKept(frame, tag);
  ok(`${tag}: no page errors`, !page.__errs.length, page.__errs);
  await ctx.close();
}

async function B1(browser, w, h) {
  const tag = `B1 ${w}x${h}`;
  const { ctx, page, frame } = await open(browser, "seed-L10-v2.json", "L10", w, h);
  await toSheet(frame, "Summary");
  await frame.evaluate(() => { window.__REVIEW_SPEED__ = 0.3; });
  await frame.evaluate(() => lockForReview());
  const payload = fixture("l10-wide.json");
  await frame.evaluate((p) => startReview(p), payload);
  await waitFor(frame, () => _rv.playing && !document.body.classList.contains("review-preparing"), null, 10000);
  const probs = [];
  let seen = 0, animated = 0, last = "", n = 0;
  while ((await state(frame)).playing && n < 300) {
    const k = await frame.evaluate(() => _rv.slide);
    while (!(await state(frame)).ready) {
      const cap = await frame.evaluate(() => document.getElementById("rv-caption-text").textContent);
      if (cap && cap !== last) {
        last = cap; seen++;
        if (await frame.evaluate(() => document.getElementById("rv-bubble").getAnimations().length > 0)) animated++;
        await L.sleep(400);
        const c = await frame.evaluate(() => {
          const b = document.getElementById("rv-bubble"), me = _rvLTRB(b.getBoundingClientRect()), a = _rvBubbleArea();
          const out = { text: document.getElementById("rv-caption-text").textContent, side: b.getAttribute("data-side"),
                        inside: me.left >= a.left - 1 && me.top >= a.top - 1 && me.right <= a.right + 1 && me.bottom <= a.bottom + 1, covers: [] };
          const t = _rvTypingCell();
          if (t && _rvOverlap(me, _rvLTRB(_rvRect(t))) > 0) out.covers.push("typing cell");
          const g = _rv.anchor;
          if (g && g.sheet === _rvActiveName() && _rvOverlap(me, _rvLTRB(_rvRect(_rvPart(g)))) > 0) out.covers.push("anchor");
          return out;
        });
        const want = payload.slides[k].actions.filter((x) => x.type === "caption").map((x) => x.text);
        if (!c.inside || c.covers.length || !want.includes(c.text)) probs.push(Object.assign({ slide: k }, c));
      }
      await L.sleep(60);
    }
    const bt = await frame.evaluate(() => _rv.beat);
    await page.screenshot({ path: `${OUT}/B1-${w}x${h}-slide${k + 1}-beat${bt}.png` });
    await nextWhenReady(page, frame);
    n++;
  }
  const total = payload.slides.reduce((t, s) => t + s.actions.filter((x) => x.type === "caption").length, 0);
  ok(`${tag}: every caption (${seen} of ${total}) in the bubble, inside the grid, off the typing cell and its anchor`, seen === total && !probs.length, probs);
  ok(`${tag}: the bubble animates on each caption change`, animated === seen, { animated, seen });
  ok(`${tag}: no page errors`, !page.__errs.length, page.__errs);
  await ctx.close();
}

/* ---------------- N1 Click Next after every beat; Back = previous beat; Replay = this beat (L9 fallback) ---------------- */
const SHOTS_TEACH = process.env.TEACH_SHOTS || OUT;
const edState = (frame) => frame.evaluate(() => {
  const es = univerAPI._injector.get(UniverDocsUi.IEditorService), ce = es.getEditor(UniverCore.DOCS_NORMAL_EDITOR_UNIT_ID_KEY);
  const editing = univerAPI.getActiveWorkbook().isCellEditing();
  return { slide: _rv.slide, beat: _rv.beat, ready: _rv.ready, editing, text: editing ? ce.getDocumentData().body.dataStream.replace(/\r\n$/, "") : "",
           marks: _rv.marks.length, tabs: [...document.querySelectorAll(".rv-tab")].map((t) => t.textContent),
           caption: document.getElementById("rv-caption-text").textContent,
           newestOn: !!_rv.marks.length && _rvOnScreen(_rv.marks[_rv.marks.length - 1].a.range || _rv.marks[_rv.marks.length - 1].a.from) };
});
/** Wait until the Next pulse is near its widest, so a screenshot shows it. */
async function atPulsePeak(frame) {
  await frame.evaluate(async () => {
    const a = document.getElementById("rv-next").getAnimations().find((x) => x.animationName === "rv-next-pulse");
    if (!a) return;
    const left = (700 - (a.currentTime % 1400) + 1400) % 1400;
    await new Promise((r) => setTimeout(r, left));
  });
}

async function N1(browser) {
  const tag = "N1";
  const payload = fixture("l9-review.json");
  L.seed("seed-L9-p101.json");
  const { ctx, page } = await newPage(browser, 1440, 900);
  // The seed has L9 done and its exercise (p101, ef20e1c4) still current: open the exercise page directly.
  // That page keeps the app's side menu, so the frame sits lower: scroll it into view for real clicks.
  await page.goto(L.BASE + "exercise");
  const frame = await L.univerFrame(page);
  await L.sleep(3000);
  await (await frame.frameElement()).evaluate((el) => el.scrollIntoView({ block: "end" }));
  await L.sleep(500);
  await frame.evaluate(() => { window.__marker = 1; window.__REVIEW_SPEED__ = 0.3; localStorage.removeItem("gm_review_queue");
    window.__ended = null; reviewEvents().then((v) => { window.__ended = v; }); });
  await frame.evaluate(() => lockForReview());
  await frame.evaluate((p) => startReview(p), payload);
  const at = async (k, b) => waitFor(frame, ([k, b]) => _rv.slide === k && _rv.beat === b && _rv.ready && document.getElementById("rv-next").classList.contains("rv-ready"), [k, b], 60000);
  const next = async () => { await clickCtl(page, frame, "rv-next"); await L.sleep(100); };

  ok(`${tag}: slide 1 (concept) beat 1 plays, then waits`, await at(0, 0));
  const s0 = await edState(frame);
  ok(`${tag}: concept caption shown`, s0.caption === payload.slides[0].actions[1].text, s0.caption);
  await page.screenshot({ path: `${SHOTS_TEACH}/teach-concept.png` });
  await L.sleep(3000);
  const s0b = await edState(frame);
  const pulse = await frame.evaluate(() => { const b = document.getElementById("rv-next");
    return { disabled: b.disabled, text: b.textContent, anim: b.getAnimations().map((a) => a.animationName + ":" + a.playState) }; });
  ok(`${tag}: no auto-advance (3 s later still slide 1 beat 1, Next on and pulsing)`, s0b.slide === 0 && s0b.beat === 0 && s0b.ready && !pulse.disabled &&
     pulse.anim.includes("rv-next-pulse:running"), { s0b, pulse });
  ok(`${tag}: Back is off at the first beat`, await frame.evaluate(() => document.getElementById("rv-back").disabled));
  await atPulsePeak(frame);
  await page.screenshot({ path: `${SHOTS_TEACH}/teach-ready-next-pulse.png` });
  const fb = await (await frame.frameElement()).boundingBox();
  const bar = await frame.evaluate(() => document.getElementById("rv-controls").getBoundingClientRect().toJSON());
  await atPulsePeak(frame);
  await page.screenshot({ path: `${SHOTS_TEACH}/teach-ready-next-pulse-bar.png`,
    clip: { x: fb.x + bar.left - 10, y: fb.y + bar.top - 12, width: bar.width + 20, height: bar.height + 24 } });
  await next();
  ok(`${tag}: Next -> beat 2 of slide 1`, await at(0, 1));
  ok(`${tag}: second concept caption`, (await edState(frame)).caption === payload.slides[0].actions[2].text);
  await next();
  ok(`${tag}: -> slide 2 ($ concept)`, await at(1, 0));
  await page.screenshot({ path: `${SHOTS_TEACH}/teach-concept-dollar.png` });
  await next();
  ok(`${tag}: -> slide 3 (answer) beat 1`, await at(2, 0));
  await next();
  ok(`${tag}: -> answer beat 2`, await at(2, 1));
  const b1 = await edState(frame);
  await next();
  ok(`${tag}: -> answer beat 3`, await at(2, 2));
  const b2 = await edState(frame);
  console.log("  N1 answer beats:", JSON.stringify({ b1, b2 }));
  await page.screenshot({ path: `${SHOTS_TEACH}/teach-answer-mid.png` });
  // Three boxes so far; the newest one (the beat ends on it) is on screen with its role label.
  ok(`${tag}: answer beat 3 shows the typed pieces and the newest role-labelled box`, b2.editing && b2.text === "=COUNTIFS($B$2:$B$9,F2,$C$2:$C$9," &&
     b2.marks === 3 && b2.tabs.includes("where to look") && b2.newestOn, b2);

  // Back from beat 3 -> beat 2: the editor holds the pieces up to the end of beat 2, the same marks as when it first played.
  await clickCtl(page, frame, "rv-back");
  ok(`${tag}: Back -> answer beat 2`, await at(2, 1));
  const bb = await edState(frame);
  ok(`${tag}: after Back the editor text and marks equal beat 2's`, bb.editing && bb.text === b1.text && b1.text === "=COUNTIFS($B$2:$B$9,F2," &&
     bb.marks === b1.marks && JSON.stringify(bb.tabs) === JSON.stringify(b1.tabs) && bb.caption === b1.caption, { b1, bb });
  // Replay: the same beat again, cells back to the slide's start content.
  await clickCtl(page, frame, "rv-replay");
  ok(`${tag}: Replay -> the same beat`, await at(2, 1));
  const rp = await frame.evaluate((st) => st.filter((x) => {
    const ws = univerAPI.getActiveWorkbook().getSheets().find((s) => s.getSheetName() === x.sheet), g = ws.getRange(x.r, x.c);
    const got = g.getFormula() || (g.getValue() === null || g.getValue() === undefined || g.getValue() === "" ? null : String(g.getValue()));
    return (got || null) !== (x.content || null); }).length, payload.start_states[2]);
  const br = await edState(frame);
  ok(`${tag}: Replay keeps the beat, editor text and marks; cells at the slide's start`, br.text === b1.text && br.marks === b1.marks && rp === 0, { br, rp });
  // Back at beat 1 -> the previous slide's last beat; again -> slide 1's last beat (2 beats).
  await clickCtl(page, frame, "rv-back");
  ok(`${tag}: Back -> answer beat 1`, await at(2, 0));
  await clickCtl(page, frame, "rv-back");
  ok(`${tag}: Back at beat 1 -> previous slide (one beat)`, await at(1, 0));
  await clickCtl(page, frame, "rv-back");
  ok(`${tag}: Back -> slide 1's last beat (beat 2)`, await at(0, 1));
  ok(`${tag}: its caption is the second one`, (await edState(frame)).caption === payload.slides[0].actions[2].text);
  await frame.evaluate(() => { window.__REVIEW_SPEED__ = 0.05; });
  await playToEnd(page, frame);
  ok(`${tag}: review ended`, await waitFor(frame, () => window.__ended === "ended", null, 5000));
  const errs = await frame.evaluate(() => { const ws = univerAPI.getActiveWorkbook().getSheets().find((s) => s.getSheetName() === "Training Audit");
    return ws.getRange("I2:K9").getValues().flat().filter((v) => typeof v !== "number"); });
  ok(`${tag}: I2:K9 all numbers`, !errs.length, errs);
  const q = await frame.evaluate(() => JSON.parse(localStorage.getItem("gm_review_queue") || "[]"));
  const rep = q.filter((x) => x.type === "slide_replayed").map((x) => [x.slide, x.beat, x.how]);
  ok(`${tag}: slide_replayed with beats`, JSON.stringify(rep) === JSON.stringify([[2, 1, "back"], [2, 1, "replay"], [2, 0, "back"], [1, 0, "back"], [0, 1, "back"]]), rep);
  const nb = q.filter((x) => x.type === "beat_shown").length, nc = q.filter((x) => x.type === "next_clicked").length;
  ok(`${tag}: beat_shown and next_clicked logged (${nb}, ${nc})`, nb > 20 && nc > 20 && q.filter((x) => x.type === "review_completed").length === 1, { nb, nc });
  await markerKept(frame, tag);
  ok(`${tag}: no page errors`, !page.__errs.length, page.__errs);
  await ctx.close();
}
/* ---------------- X1 the old review never replays on the next lesson's sheet ---------------- */
const PLAYER_EVENTS = ["beat_shown", "next_clicked", "slide_viewed", "slide_replayed", "review_completed", "review_cell_error"];
async function X1(browser, mode) {
  const tag = `X1-${mode}`;
  const http = require("http");
  const mockEx = fs.readFileSync(path.join(__dirname, "fixtures", "x1-start-exercise.json"));
  const server = http.createServer((req, res) => {
    req.resume();
    req.on("end", () => {
      const okPath = req.method === "POST" && req.url.includes("start-exercise");
      res.writeHead(okPath ? 200 : 500, { "content-type": "application/json" });
      res.end(okPath ? mockEx : JSON.stringify({ error: "mock" }));
    });
  });
  await new Promise((r) => server.listen(8622, "127.0.0.1", r));
  try {
    L.seed("seed-L10-v2.json");
    const st0 = store(); st0.lessons_done.L8 = false; fs.writeFileSync(STORE, JSON.stringify(st0));
    const { ctx, page } = await newPage(browser);
    const f1 = await L.openLesson(page, "L10");
    await f1.evaluate(() => { window.__REVIEW_SPEED__ = 0.05; });
    await page.getByRole("button", { name: "Show answer" }).first().click();
    ok(`${tag}: review playing on L10`, await waitFor(f1, () => typeof _rv !== "undefined" && _rv.playing, null, 60000));
    if (mode === "done") {
      await playToEnd(page, f1);
      ok(`${tag}: review ended`, await waitUntil(() => (store().review || {}).state === "done", 30000));
    } else {
      await nextWhenReady(page, f1);
    }
    await page.locator(".st-key-back_to_lessons button").click();
    await page.getByText("Learning Path").first().waitFor({ timeout: 30000 });
    await L.sleep(2500);
    const nEv = ev().length;
    await page.locator(".st-key-start_L8_False button").click();
    await L.univerFrame(page);
    await L.sleep(8000);
    const frames = [];
    for (const f of page.frames()) {
      try {
        const r = await f.evaluate(() => typeof univerAPI === "undefined" ? null : ({
          lesson: window.__LESSON_ID__, ex: window.__EXERCISE_ID__, on: document.body.classList.contains("review-on"),
          shield: !!document.getElementById("rv-shield"), bubble: !!document.getElementById("rv-bubble"),
          marks: document.querySelectorAll(".rv-mark, #rv-marks *, svg [class*=rv]").length,
          playing: typeof _rv !== "undefined" ? !!_rv.playing : false,
          queue: JSON.parse(localStorage.getItem("gm_review_queue") || "[]").filter((e) => e.lesson === "L8").length }));
        if (r) frames.push(r);
      } catch (e) {}
    }
    const nf = frames.filter((r) => r.lesson === "L8");
    ok(`${tag}: the new lesson's sheet is up with the mock exercise`, nf.length === 1 && nf[0].ex === "x1-new-L8", frames);
    ok(`${tag}: no review-on, #rv-shield, #rv-bubble or marks on the new sheet, no player running`,
       nf.length === 1 && nf.every((r) => !r.on && !r.shield && !r.bubble && !r.marks && !r.playing && !r.queue), frames);
    const later = ev().slice(nEv);
    const bad = later.filter((e) => e.lesson === "L8" && (PLAYER_EVENTS.includes(e.type) || e.type.startsWith("review_")));
    ok(`${tag}: no player events logged for L8`, !bad.length, bad.map((e) => e.type));
    const s = store();
    ok(`${tag}: store has the new exercise and no review`, s.current_lesson.id === "L8" && s.exercise_id === "x1-new-L8" && !s.review,
       { lesson: s.current_lesson.id, ex: s.exercise_id, review: s.review });
    const show = page.getByRole("button", { name: "Show answer" }).first();
    ok(`${tag}: Show answer is enabled on the new lesson`, (await show.count()) === 1 && !(await show.isDisabled()));
    await page.screenshot({ path: `${OUT}/${tag}-new-lesson.png` });
    ok(`${tag}: no page errors`, !page.__errs.length, page.__errs);
    await ctx.close();
  } finally {
    await new Promise((r) => server.close(r));
  }
}

(async () => {
  const browser = await L.launch();
  try {
    if (which === "E1") await E1(browser);
    if (which === "E2") await E2(browser);
    if (which === "E3") await E3(browser);
    if (which === "E4") await E4(browser);
    if (which === "E5") await E5(browser);
    if (which === "E7") { await E7(browser, 1440, 1000); await E7(browser, 1100, 900); }
    if (which === "E8") await E8(browser);
    if (which === "H1") await H1(browser);
    if (which === "H2") await H2(browser);
    if (which === "W1") await W1(browser);
    if (which === "B1") { await B1(browser, 1280, 720); await B1(browser, 1512, 982); }
    if (which === "N1") await N1(browser);
    if (which === "X1") { await X1(browser, "playing"); await X1(browser, "done"); }
  } catch (e) { fails++; console.log("FAIL exception", e.stack); }
  await browser.close();
  console.log(fails ? `${fails} FAILED` : "ALL PASS");
  process.exit(fails ? 1 : 0);
})();
