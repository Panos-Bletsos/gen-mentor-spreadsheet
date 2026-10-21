// End-to-end checks for the Exercise panel redesign (docs/superpowers/plans/2026-10-21-exercise-panel-redesign.md).
// PARTICIPANT_ID=2 REVIEW_FORCE_FALLBACK=1 bash ./scripts/start_frontend.sh 8621, no backend (the chat gets the
// "trouble connecting" reply, so nothing is paid for).   node frontend/tests/browser/panel_e2e.js
// SHOTS=<dir> sets the screenshot folder (panel-open.png, panel-folded.png, panel-review.png).
const L = require("./lib");
const fs = require("fs");
const path = require("path");
const OUT = process.env.SHOTS || path.join(__dirname, "review-out");
fs.mkdirSync(OUT, { recursive: true });
let fails = 0;
const ok = (name, pass, info) => { if (!pass) fails++; console.log((pass ? "PASS " : "FAIL ") + name, info === undefined ? "" : JSON.stringify(info).slice(0, 700)); };
const ofType = (t) => L.events().filter((e) => e.type === t);

async function waitUntil(fn, ms) {
  const t0 = Date.now();
  while (Date.now() - t0 < (ms || 30000)) { try { if (await fn()) return true; } catch (e) {} await L.sleep(200); }
  return false;
}

async function open(browser, w, h) {
  L.seed("seed-L2-v2.json");
  const ctx = await browser.newContext({ viewport: { width: w, height: h } });
  const page = await ctx.newPage();
  page.__errs = [];
  page.on("pageerror", (e) => page.__errs.push(String(e)));
  const frame = await L.openLesson(page, "L2");
  await frame.evaluate(() => { window.__marker = 1; window.__REVIEW_SPEED__ = 0.05; });
  await page.locator(".st-key-step_strip").waitFor({ timeout: 30000 });
  return { ctx, page, frame };
}
async function markerKept(frame, tag) {
  ok(`${tag}: iframe never reloaded (__marker === 1)`, await frame.evaluate(() => window.__marker === 1).catch(() => false));
}
const label = (page) => page.locator(".strip-label").first().textContent().catch(() => null);
const btn = (page, key) => page.locator(`.st-key-${key} button`).first();
const geom = (page) => page.evaluate(() => {
  const r = (s) => { const e = document.querySelector(s); return e ? e.getBoundingClientRect().toJSON() : null; };
  const p = document.querySelector(".st-key-tutor_panel");
  const chat = document.querySelector(".st-key-tutor_chat");
  const check = [...document.querySelectorAll(".st-key-tutor_panel button")].find((b) => b.textContent.trim() === "Check my work");
  const input = document.querySelector('[data-testid="stChatInput"]');
  return { ih: innerHeight, panel: r(".st-key-tutor_panel"), sh: p.scrollHeight, ch: p.clientHeight,
           chatH: chat ? chat.getBoundingClientRect().height : 0, chatTop: chat ? chat.scrollTop : null,
           check: check && check.getBoundingClientRect().toJSON(), input: input && input.getBoundingClientRect().toJSON() };
});
const inView = (g, r) => r && r.top >= 0 && r.bottom <= g.ih + 0.5;

/* P1: the panel fits the window; Check and the chat box are on screen; it stays in view when the page scrolls. */
async function P1(browser) {
  for (const [w, h] of [[1100, 900], [1280, 720], [1280, 500]]) {
    const tag = `P1 ${w}x${h}`;
    const { ctx, page, frame } = await open(browser, w, h);
    await L.sleep(800);
    let g = await geom(page);
    // 500 px tall is only for the sticky check: there the open panel is taller than the window (fold to fit).
    if (h >= 720) ok(`${tag}: panel does not scroll`, g.sh <= g.ch + 1, { sh: g.sh, ch: g.ch });
    ok(`${tag}: Check my work and chat input in the viewport`, inView(g, g.check) && inView(g, g.input), g);
    await page.evaluate(() => { const sc = document.querySelector('[data-testid="stMain"]') || document.scrollingElement; sc.scrollTop = sc.scrollHeight; });
    await L.sleep(400);
    g = await geom(page);
    ok(`${tag}: page scrolled to the bottom keeps the panel in view`, inView(g, g.panel) && inView(g, g.check) && inView(g, g.input), g.panel);
    if (w === 1280 && h === 720) await page.screenshot({ path: `${OUT}/panel-open.png` });
    await markerKept(frame, tag);
    await ctx.close();
  }
}

/* P2-P7 on one page. */
async function flow(browser) {
  const { ctx, page, frame } = await open(browser, 1280, 720);
  await L.sleep(800);

  /* P2 fold scenario, then the step: blue bar, chat grows; Show restores both. */
  const h0 = (await geom(page)).chatH;
  await btn(page, "fold_scenario_btn").click();
  await waitUntil(async () => (await btn(page, "fold_scenario_btn").textContent()) === "Show");
  await btn(page, "fold_step_btn").click();
  const bar = await waitUntil(async () => (await page.locator(".st-key-step_bar").count()) === 1);
  await L.sleep(500);
  const g2 = await geom(page);
  const barText = await page.locator(".st-key-step_bar .sb").textContent();
  ok("P2: folded: blue bar 'Step 1 of 4' and no strip", bar && barText.startsWith("Step 1 of 4") && (await page.locator(".st-key-step_strip").count()) === 0, barText);
  ok("P2: chat grows when folded", g2.chatH > h0 + 100, { before: h0, after: g2.chatH });
  ok("P2: folded panel does not scroll", g2.sh <= g2.ch + 1, g2);
  await page.screenshot({ path: `${OUT}/panel-folded.png` });
  await btn(page, "unfold_step_btn").click();
  await page.locator(".st-key-step_strip").waitFor({ timeout: 15000 });
  await btn(page, "fold_scenario_btn").click();
  await waitUntil(async () => (await btn(page, "fold_scenario_btn").textContent()) === "Hide");
  await L.sleep(500);
  ok("P2: Show restores both", Math.abs((await geom(page)).chatH - h0) < 4 && (await page.locator(".st-key-ex_scenario_card [data-testid='stCaptionContainer']").count()) === 1);
  const tog = ofType("panel_toggled").map((e) => [e.part, e.open]);
  ok("P2: panel_toggled logged", JSON.stringify(tog) === JSON.stringify([["scenario", false], ["step", false], ["step", true], ["scenario", true]]), tog);
  await markerKept(frame, "P2");

  /* P3 pills and arrows change the shown step; the hint row points back to step 1. */
  await btn(page, "pill_2").click();
  ok("P3: pill 3 shows step 3", await waitUntil(async () => (await label(page)) === "Step 3 of 4"));
  const goto = await page.locator(".st-key-hint_row").textContent();
  ok("P3: hint row reads 'Go to step 1'", goto.includes("Hints are for step 1") && (await btn(page, "go_step").textContent()) === "Go to step 1", goto);
  await btn(page, "step_next").click();
  ok("P3: next arrow shows step 4", await waitUntil(async () => (await label(page)) === "Step 4 of 4"));
  await btn(page, "step_prev").click();
  ok("P3: previous arrow shows step 3", await waitUntil(async () => (await label(page)) === "Step 3 of 4"));
  await btn(page, "go_step").click();
  ok("P3: Go to step 1", await waitUntil(async () => (await label(page)) === "Step 1 of 4"));
  const views = ofType("step_viewed").map((e) => [e.shown_step, e.how]);
  ok("P3: step_viewed logged", JSON.stringify(views) === JSON.stringify([[2, "pill"], [3, "arrow"], [2, "arrow"], [0, "pill"]]), views);
  await markerKept(frame, "P3");

  /* P4 a correct cell + Check: tick on pill 1 and the card moves to step 2. */
  await L.typeCell(page, frame, "E2", "=SUM(C2:C7)");
  await page.getByRole("button", { name: "Check my work" }).click();
  const moved = await waitUntil(async () => (await label(page)) === "Step 2 of 4" && (await btn(page, "pill_0").textContent()) === "✓", 30000);
  ok("P4: tick on step 1 and the card moves to step 2", moved, { label: await label(page), pill: await btn(page, "pill_0").textContent() });
  ok("P4: step_viewed auto", ofType("step_viewed").some((e) => e.how === "auto" && e.shown_step === 1));
  await markerKept(frame, "P4");

  /* P5 Show hint adds the hint to the chat and the card. */
  await page.getByRole("button", { name: "Show hint for step 2" }).click();
  const hinted = await waitUntil(async () => (await page.locator(".st-key-tutor_chat").textContent()).includes("Hint for step 2"), 30000);
  ok("P5: hint in the chat", hinted);
  ok("P5: used hint shown in the card", (await page.locator(".st-key-hint_row").textContent()).includes("Hint for step 2:"));
  const hr = ofType("hint_requested");
  ok("P5: hint_requested has shown_step", hr.length === 1 && hr[0].step === 1 && hr[0].shown_step === 1, hr);
  await markerKept(frame, "P5");

  /* P6 a chat message gets the "Step 2" tag and the reply; the chat stays scrolled to the newest message. */
  const input = page.locator('[data-testid="stChatInputTextArea"]');
  await input.fill("is this right?");
  await input.press("Enter");
  const replied = await waitUntil(async () => (await page.locator(".st-key-tutor_chat").textContent()).includes("trouble connecting"), 60000);
  await L.sleep(500);
  const tag = await page.locator(".st-key-tutor_chat .step-tag").first().textContent().catch(() => null);
  const g6 = await geom(page);
  ok("P6: reply shown and the message has the 'Step 2' tag", replied && tag === "Step 2", tag);
  ok("P6: chat scrolled to the newest message", Math.abs(g6.chatTop) < 2, g6.chatTop);
  const chats = ofType("chat_message").filter((e) => e.where === "exercise");
  ok("P6: chat_message events carry shown_step", chats.length === 2 && chats.every((e) => e.shown_step === 1), chats.map((e) => [e.role, e.shown_step, e.step]));
  ok("P6: panel still does not scroll", g6.sh <= g6.ch + 1, g6);
  await markerKept(frame, "P6");

  /* P7 Show answer: the controls are paused during the review. */
  await page.getByRole("button", { name: "Show answer" }).click();
  const playing = await waitUntil(async () => frame.evaluate(() => typeof _rv !== "undefined" && _rv.playing), 60000);
  await page.getByText("Buttons are paused while the tutor explains.").first().waitFor({ timeout: 30000 }).catch(() => {});
  await L.sleep(1200);
  const dis = {};
  for (const k of ["pill_0", "pill_1", "step_prev", "step_next", "fold_step_btn", "fold_scenario_btn", "show_answer"]) dis[k] = await btn(page, k).isDisabled();
  dis.check = await page.getByRole("button", { name: "Check my work" }).isDisabled();
  dis.finish = await page.getByRole("button", { name: "Finish Exercise" }).isDisabled();
  ok("P7: review playing, pills, arrows, folds, Check, Show answer and Finish disabled", playing && Object.values(dis).every(Boolean), dis);
  await page.screenshot({ path: `${OUT}/panel-review.png` });
  await markerKept(frame, "P7");
  ok("no page errors", !page.__errs.length, page.__errs);
  await ctx.close();
}

(async () => {
  const browser = await L.launch();
  try {
    await P1(browser);
    await flow(browser);
  } catch (e) { fails++; console.log("FAIL exception", e.stack); }
  await browser.close();
  console.log(fails ? `${fails} FAILED` : "ALL PASS");
  process.exit(fails ? 1 : 0);
})();
