/* RiceFlow dashboard — main controller. */
"use strict";

const App = {
  snap: null, states: {}, levels: {}, reasons: [], th: { minor_ratio: 2.5, severe_ratio: 4 },
  hist: {},            // machine -> [{t,r,i,c,s}]
  tl: {},              // machine -> [[t0,t1,state]]
  sel: null, tab: "overview", wfSel: null, sound: false, ws: null, ackCtx: null,
  longHist: null, events: [], cfg: null, raw: [], srcDetail: [],
};
const MAXPTS = 3000;

/* ---------------- WebSocket ---------------- */
function connectWS() {
  const ws = new WebSocket(`ws://${location.host}/ws`);
  App.ws = ws;
  ws.onopen = () => $("#wsDot").className = "dot connected";
  ws.onclose = () => { $("#wsDot").className = "dot error"; setTimeout(connectWS, 2000); };
  ws.onerror = () => ws.close();
  ws.onmessage = (ev) => handle(JSON.parse(ev.data));
}

function handle(m) {
  if (m.type === "init") {
    App.advice = m.advice || null;
    App.hist = {}; for (const [id, pts] of Object.entries(m.history || {})) App.hist[id] = pts;
    applySnapshot(m.snapshot, true);
  } else if (m.type === "tick") {
    const mm = App.snap.machines.find(x => x.id === m.machine);
    if (!mm) return;
    mm.state = m.state; mm.feat = m.feat; mm.health = m.health; mm.stale = m.stale;
    mm.last_seen_age = 0;
    const a = App.hist[m.machine] = App.hist[m.machine] || [];
    if (!m.stale) a.push({ t: m.t, r: m.feat.rms_ratio, i: m.feat.impact_rate, c: m.feat.current_a, tp: m.feat.temp_c, s: m.state.state });
    if (a.length > MAXPTS) a.splice(0, a.length - MAXPTS);
    const tl = App.tl[m.machine] = App.tl[m.machine] || [];
    const last = tl[tl.length - 1];
    if (!last || last[2] !== m.state.state) {
      if (last) last[1] = m.t;
      tl.push([m.t, null, m.state.state]);
      if (tl.length > 200) tl.shift();
    }
    scheduleRender();
  } else if (m.type === "status") {
    App.snap.sources = m.sources; App.snap.summary = m.summary; App.snap.sim = m.sim; App.snap.now = m.now;
    scheduleRender();
  } else if (m.type === "advice") {
    App.advice = m.advice; scheduleRender();
  } else if (m.type === "event") {
    onEvent(m.event);
  } else if (m.type === "ack") {
    refreshEventsSoon();
  }
}

function applySnapshot(s, first) {
  App.snap = s; App.states = s.states; App.levels = s.levels; App.reasons = s.ack_reasons; App.th = s.thresholds;
  for (const m of s.machines) {
    App.tl[m.id] = (m.timeline || []).map(x => x.slice());
  }
  if (first) {
    $("#siteName").textContent = s.site.name;
    if (!App.sel) App.sel = s.machines[0] && s.machines[0].id;
    buildMachineChips(); buildSimButtons(); buildStateDiagramOnce();
    $("#wfMachine").innerHTML = "";
    for (const m of s.machines) $("#wfMachine").append(h("option", { value: m.id }, m.name));
    $("#wfMachine").value = App.sel;
    $("#evMachine").innerHTML = '<option value="">ทุกเครื่อง</option>';
    for (const m of s.machines) $("#evMachine").append(h("option", { value: m.id }, m.name));
    $("#ackReason").innerHTML = "";
    for (const r of s.ack_reasons) $("#ackReason").append(h("option", { value: r.id }, r.label));
    buildWorkflow(id => { App.wfSel = id; showNodeInfo(id); scheduleRender(); });
    $("#mqttExample").textContent = mqttExample(s);
    refreshEvents();
  }
  scheduleRender();
}

function buildStateDiagramOnce() { buildStateDiagram(App.states); }

function mqttExample(s) {
  const mid = s.machines[0] ? s.machines[0].id : "vta12-1a";
  const site = s.site.id;
  return `mosquitto_pub -h 127.0.0.1 -t raice/${site}/${mid}/feat -m ` +
    `'{"rms_ratio":1.1,"impact_rate":2,"persist":0.2,"current_a":6.5,"temp_c":41.5}'\n` +
    `# ลองรั่วน้อย:  rms_ratio 3.0   ·   รั่วมาก: rms_ratio 5.0 ต่อเนื่อง ≥ 3 วินาที`;
}

/* ---------------- render ---------------- */
const scheduleRender = rafThrottle(render);

function render() {
  if (!App.snap) return;
  $("#clock").textContent = fmtClock(Date.now() / 1000);
  renderTop();
  renderAlarm();
  if (App.tab === "overview") renderOverview();
  else if (App.tab === "machine") renderMachine();
  else if (App.tab === "workflow") renderWorkflow();
  else if (App.tab === "hardware") renderHardware();
  else if (App.tab === "advisor") renderAdvisor();
}

function renderTop() {
  const s = App.snap;
  $("#simBadge").classList.toggle("hidden", !s.sim);
  const box = $("#srcChips");
  // only surface connection trouble; healthy/disabled sources live in the Hardware tab
  const bad = s.sources.filter(x => x.enabled && x.kind !== "sim" && (x.state === "error" || x.state === "connecting"));
  const key = bad.map(x => x.name + x.state).join("|");
  if (box._key === key) return;
  box._key = key; box.innerHTML = "";
  if (bad.length) box.append(h("div", { class: "hdr-warn", title: bad.map(x => `${x.label}: ${x.detail}`).join("\n"), onclick: () => switchTab("hardware") },
    `⚠ การเชื่อมต่อมีปัญหา ${bad.length} รายการ`));
}

function worstLevel(m) { return m.state ? m.state.level : null; }

function renderAlarm() {
  const box = $("#alarmBanner");
  const crit = App.snap.machines.filter(m => m.state && m.state.level === "L3");
  if (!crit.length) {
    box.classList.add("hidden"); box.innerHTML = ""; App.alarmKey = ""; return;
  }
  box.classList.remove("hidden");
  const key = crit.map(m => m.id).join(",");
  if (App.alarmKey === key) return;
  App.alarmKey = key; box.innerHTML = "";
  for (const m of crit) {
    box.append(h("div", { class: "row" },
      h("span", { class: "blink" }),
      h("b", {}, `${m.name}: ${App.states[m.state.state].name} — แนะนำให้หยุดเครื่องและตรวจตะแกรง`),
      h("span", { class: "spacer" }),
      h("button", { class: "btn primary small", onclick: () => openAck({ machine: m.id, name: m.name }) }, "รับทราบ…")));
  }
}

function renderOverview() {
  renderAdvBar();
  const s = App.snap, sm = s.summary;
  const kp = $("#kpis");
  const items = [
    ["เครื่องทั้งหมด", s.machines.length, ""],
    ["เดินปกติ", sm.L0, "ok"], ["เตือน (L2)", sm.L2, sm.L2 ? "warn" : ""],
    ["วิกฤต (L3)", sm.L3, sm.L3 ? "bad" : ""], ["เซนเซอร์ผิดปกติ", sm.LF, sm.LF ? "bad" : ""],
    ["รอรับทราบ", sm.unacked, sm.unacked ? "warn" : ""], ["เวลาเดินเครื่อง 24 ชม.", fmtHours(sm.run_hours_24h), ""],
  ];
  kp.innerHTML = "";
  for (const [l, v, c] of items) kp.append(h("div", { class: `kpi ${c}` }, h("label", {}, l), h("b", {}, v)));

  const grid = $("#cards");
  if (!grid.children.length) {
    for (const m of s.machines) grid.append(makeCard(m));
  }
  const now = Date.now() / 1000;
  for (const m of s.machines) updateCard(m, now);
}

function makeCard(m) {
  const el = h("div", { class: "card", id: `card-${m.id}`, onclick: () => { App.sel = m.id; switchTab("machine"); } },
    h("div", { class: "card-h" }, h("span", { class: "name" }, m.name, h("span", { class: "live", "data-k": "live" }, "● สด")), h("span", { class: "badge none", "data-k": "lv" }, "—")),
    h("div", { class: "sline" }, h("span", { class: "sdot", "data-k": "sdot" }), h("b", { "data-k": "sname" }, "—")),
    h("div", { class: "dwell", "data-k": "dwell" }),
    h("canvas", { class: "spark", "data-k": "spark" }),
    h("div", { class: "tlcap" }, "ไทม์ไลน์สถานะ 10 นาทีล่าสุด"),
    h("canvas", { class: "tl", "data-k": "tl" }),
    h("div", { class: "metrics" },
      h("div", {}, h("label", {}, "RMS ratio"), h("b", { "data-k": "r" }, "—")),
      h("div", {}, h("label", {}, "Impact/s"), h("b", { "data-k": "i" }, "—")),
      h("div", {}, h("label", {}, "กระแส (A)"), h("b", { "data-k": "c" }, "—")),
      h("div", {}, h("label", {}, "อุณหภูมิ"), h("b", { "data-k": "tp" }, "—"))),
    h("div", { class: "hrow" }, h("span", {}, "สุขภาพ"), h("div", { class: "bar" }, h("i", { "data-k": "hbar" })), h("b", { "data-k": "hval" }, "—")),
    h("div", { class: "reason", "data-k": "reason" }),
    h("div", { class: "foot" }, h("span", { "data-k": "run" }), h("span", { "data-k": "seen" })));
  return el;
}

function updateCard(m, now) {
  const el = $(`#card-${m.id}`); if (!el) return;
  const q = k => $(`[data-k=${k}]`, el);
  const st = m.state, lv = st ? st.level : null;
  el.className = `card ${lv || ""} ${m.stale ? "stale" : ""}`;
  const b = q("lv"); b.className = `badge ${lv || "none"}`; b.textContent = lv ? `${lv} ${App.levels[lv].name}` : "ไม่มีข้อมูล";
  const color = st ? App.states[st.state].color : "#5a5550";
  q("sdot").style.background = color;
  q("sname").textContent = st ? `${st.state} · ${App.states[st.state].name}` : "รอข้อมูลจากฮาร์ดแวร์";
  q("dwell").textContent = st ? `อยู่ในสถานะนี้มา ${fmtDur(now - st.since)}` : "";
  const lv2 = q("live"); const fresh = m.last_seen_age != null && m.last_seen_age < 3 && !m.stale;
  lv2.textContent = fresh ? "● สด" : "● ไม่มีข้อมูลสด"; lv2.className = "live" + (fresh ? "" : " off");
  el.style.borderLeft = `6px solid ${color}`;
  timelineBar(q("tl"), App.tl[m.id] || [], now - 600, now, App.states);
  q("r").textContent = fmt(m.feat.rms_ratio, 2);
  q("i").textContent = fmt(m.feat.impact_rate, 1);
  q("c").textContent = fmt(m.feat.current_a, 1);
  q("tp").textContent = m.feat.temp_c == null ? "—" : fmt(m.feat.temp_c, 1) + "°C";
  const hi = m.health.health_index;
  const bar = q("hbar"); bar.style.width = hi + "%";
  bar.style.background = hi >= 80 ? "var(--ok)" : hi >= 55 ? "var(--warn)" : "var(--bad)";
  q("hval").textContent = hi.toFixed(0);
  q("reason").textContent = st && st.reason ? st.reason : (st ? st.advice : "");
  q("run").textContent = `เดิน ${fmtHours(m.health.run_hours_total)} · ตะแกรง ${fmtHours(m.health.screen_age_h)}`;
  q("seen").textContent = m.last_seen_age == null ? "ไม่เคยได้ข้อมูล" : (m.stale ? "ข้อมูลขาด " : "") + ago(m.last_seen_age + (m.stale ? 0 : 0));
  const pts = (App.hist[m.id] || []).filter(p => p.r != null && p.t > now - 120).map(p => [p.t, p.r]);
  sparkline(q("spark"), pts, {
    tMin: now - 120, tMax: now, color: color === "#444444" ? "#9b948d" : color,
    thresholds: [{ v: App.th.minor_ratio, color: "#f5b40088" }, { v: App.th.severe_ratio, color: "#c0392b88" }], yMax: 6,
  });
  // ack button on warning/critical
  let ab = $(".ackbtn", el);
  const need = lv === "L2" || lv === "L3" || lv === "LF";
  if (need && !ab) el.append(h("button", { class: "btn small primary ackbtn", onclick: (e) => { e.stopPropagation(); openAck({ machine: m.id, name: m.name }); } }, "รับทราบ"));
  if (!need && ab) ab.remove();
}

/* ---------------- machine detail ---------------- */
function buildMachineChips() {
  const box = $("#mchips"); box.innerHTML = "";
  for (const m of App.snap.machines) {
    box.append(h("div", { class: "mchip", "data-id": m.id, onclick: () => { App.sel = m.id; scheduleRender(); } },
      h("span", { class: "sdot", style: { background: "#5a5550" } }), m.name));
  }
  $("#stateLegend").innerHTML = "";
  for (const [id, st] of Object.entries(App.states)) {
    $("#stateLegend").append(h("span", {}, h("i", { style: { background: st.color } }), `${id} ${st.code}`));
  }
}

function renderMachine() {
  const m = App.snap.machines.find(x => x.id === App.sel); if (!m) return;
  const now = Date.now() / 1000;
  $$("#mchips .mchip").forEach(c => {
    const mm = App.snap.machines.find(x => x.id === c.dataset.id);
    c.classList.toggle("active", c.dataset.id === App.sel);
    c.firstChild.style.background = mm.state ? App.states[mm.state.state].color : "#5a5550";
  });
  const st = m.state, box = $("#mState");
  if (st) {
    const c = App.states[st.state];
    box.textContent = `${st.state} · ${c.name}`; box.style.background = c.color + "55"; box.style.border = `2px solid ${c.color}`;
    const lb = $("#mLevel"); lb.className = `badge ${st.level}`; lb.textContent = `${st.level} ${App.levels[st.level].name}`;
    $("#mAdvice").textContent = st.advice;
    $("#mReason").textContent = st.reason ? `เหตุผล: ${st.reason}` : "";
    $("#mMeta").textContent = `อยู่ในสถานะนี้ ${fmtDur(now - st.since)} · source: ${m.sources.join(", ") || "—"}`;
  } else {
    box.textContent = "ยังไม่มีข้อมูล"; box.style.background = "#2a2724"; box.style.border = "2px solid #5a5550";
    $("#mLevel").className = "badge none"; $("#mLevel").textContent = "—"; $("#mAdvice").textContent = "";
    $("#mReason").textContent = "รอข้อมูลจากฮาร์ดแวร์ — ดูแท็บ 'ฮาร์ดแวร์ / การเชื่อมต่อ'"; $("#mMeta").textContent = "";
  }
  const need = st && ["L2", "L3", "LF"].includes(st.level);
  $("#mAck").disabled = !need;

  // charts
  const range = +$("#rangeSel").value;
  const tMax = now, tMin = now - range;
  const useLong = range > 900;
  let pts = App.hist[m.id] || [];
  if (useLong) {
    if (!App.longHist || App.longHist.m !== m.id || App.longHist.range !== range || now - App.longHist.at > 15) {
      App.longHist = { m: m.id, range, at: now, pts: [] };
      api(`/api/history?machine=${m.id}&seconds=${range}`).then(r => { App.longHist.pts = r.points; scheduleRender(); }).catch(() => { });
    }
    pts = App.longHist.pts;
  }
  pts = pts.filter(p => p.t >= tMin);
  $("#rangeNote").textContent = useLong ? "จากฐานข้อมูล (ทุก ~2 วินาที)" : "ข้อมูลสดในหน่วยความจำ";
  const bands = [];
  let b0 = null;
  for (const p of pts) {
    if (!b0) b0 = { t0: p.t, s: p.s };
    else if (p.s !== b0.s) { bands.push([b0.t0, p.t, (App.states[b0.s] || {}).color || "#555"]); b0 = { t0: p.t, s: p.s }; }
  }
  if (b0 && pts.length) bands.push([b0.t0, pts[pts.length - 1].t, (App.states[b0.s] || {}).color || "#555"]);
  lineChart($("#chR"), {
    pts: pts.map(p => [p.t, p.r]), tMin, tMax, color: "#efebe6", yMax: 8, digits: 2, bands,
    thresholds: [{ v: App.th.minor_ratio, color: "#f5b400", label: `รั่วน้อย ≥ ${App.th.minor_ratio}` },
    { v: App.th.severe_ratio, color: "#ff5a4a", label: `รั่วมาก ≥ ${App.th.severe_ratio}` }],
  });
  lineChart($("#chI"), { pts: pts.map(p => [p.t, p.i]), tMin, tMax, color: "#f28500", digits: 1, bands });
  lineChart($("#chC"), { pts: pts.map(p => [p.t, p.c]), tMin, tMax, color: "#4a9be0", digits: 1, unit: " A", bands: [] });
  lineChart($("#chT"), { pts: pts.map(p => [p.t, p.tp]), tMin, tMax, color: "#e0644a", digits: 1, unit: " °C", bands: [], yMin: tempRange(pts)[0], yMax: tempRange(pts)[1] });
  bandBars($("#chB"), m.feat.band);
  const tl = (App.tl[m.id] || []);
  timelineBar($("#mTimeline"), tl, now - 1800, now, App.states);

  const f = m.feat;
  const kv = (arr) => arr.flatMap(([k, v]) => [h("span", {}, k), h("span", {}, v)]);
  const F = $("#mFeat"); F.innerHTML = "";
  F.append(...kv([["RMS ratio", fmt(f.rms_ratio, 2)], ["Impact rate", fmt(f.impact_rate, 1)], ["Persist", fmt(f.persist, 2)],
  ["Crest", fmt(f.crest, 1)], ["Kurtosis", fmt(f.kurt, 1)], ["Centroid (Hz)", fmt(f.centroid, 0)],
  ["CH ratio", fmt(f.ch_ratio, 2)], ["RMS", fmt(f.rms, 3)], ["กระแส (A)", fmt(f.current_a, 1)], ["อุณหภูมิ (°C)", fmt(f.temp_c, 1)]]));
  const H = m.health, HB = $("#mHealth"); HB.innerHTML = "";
  HB.append(...kv([["Health index", `${H.health_index} / 100`], ["เวลาเดินรวม", fmtHours(H.run_hours_total)],
  ["เดิน 24 ชม.", fmtHours(H.run_hours_24h)], ["อายุตะแกรง", fmtHours(H.screen_age_h)],
  ["รั่วน้อย (นาที/24ชม.)", H.minor_min_24h], ["รั่วมาก (นาที/24ชม.)", H.severe_min_24h],
  ["เหตุการณ์รั่ว 24 ชม.", H.leak_events_24h], ["หักจากเวลา / เหตุการณ์", `${H.penalty_time} / ${H.penalty_events}`]]));
}

function tempRange(pts) {
  const v = pts.map(p => p.tp).filter(x => x != null);
  if (!v.length) return [20, 60];
  const lo = Math.floor(Math.min(...v) - 2), hi = Math.ceil(Math.max(...v) + 2);
  return [lo, Math.max(hi, lo + 5)];
}

function buildSimButtons() {
  api("/api/config").then(c => {
    App.cfg = c;
    const box = $("#simBtns"); box.innerHTML = "";
    for (const sc of c.scenarios) {
      box.append(h("button", {
        class: "btn small", onclick: async () => {
          try { await post("/api/sim/inject", { machine: App.sel, scenario: sc.id, seconds: sc.id === "severe" ? 15 : 25 }); toast(`จำลอง "${sc.name}" ที่ ${selName()}`, "ok"); }
          catch (e) { toast(e.message, "bad"); }
        }
      }, sc.name));
    }
  }).catch(() => { });
}
const selName = () => (App.snap.machines.find(x => x.id === App.sel) || {}).name || "";

/* ---------------- workflow ---------------- */
function renderWorkflow() {
  updateWorkflow(App.snap, App.wfSel);
  const m = App.snap.machines.find(x => x.id === ($("#wfMachine").value || App.sel));
  updateStateDiagram(m);
  timelineBar($("#wfTimeline"), App.tl[m.id] || [], Date.now() / 1000 - 1800, Date.now() / 1000, App.states);
  if (App.wfSel) showNodeInfo(App.wfSel, true);
}

function showNodeInfo(id, quiet) {
  const info = NODE_INFO[id], box = $("#wfSide");
  const sig = id + JSON.stringify((App.snap.sources || []).map(x => [x.state, x.msg_total > 0]));
  if (quiet && box._sig === sig) return;
  box._sig = sig;
  box.innerHTML = "";
  box.append(h("h3", {}, info.t), h("div", { class: "muted" }, info.d));
  const def = WF_NODES.find(n => n.id === id);
  const srcs = (def.src || []).map(n => App.snap.sources.find(x => x.name === n)).filter(Boolean);
  for (const so of srcs) {
    box.append(h("div", { style: { marginTop: "10px" } },
      h("span", { class: `dot ${so.state}`, style: { display: "inline-block", marginRight: "6px" } }),
      h("b", {}, so.label), h("div", { class: "muted", style: { fontSize: "12.5px" } }, `${stateTh(so.state)} · ${so.detail || ""}`),
      h("div", { class: "kv", style: { marginTop: "6px" } },
        h("span", {}, "อัตรา"), h("span", {}, `${so.rate.toFixed(1)} msg/s`),
        h("span", {}, "ข้อความรวม"), h("span", {}, so.msg_total),
        h("span", {}, "ล่าสุด"), h("span", {}, so.last_msg_ts ? fmtClock(so.last_msg_ts) : "—")),
      so.errors && so.errors.length ? h("div", { class: "errs" }, so.errors.slice(-3).join("\n")) : null));
  }
  if (id === "sm") {
    box.append(h("pre", {}, `เกณฑ์ (ปรับใน config.toml):\nรั่วน้อย: rms_ratio ≥ ${App.th.minor_ratio}\nรั่วมาก : ≥ ${App.th.severe_ratio} ติดกัน ${App.th.severe_ticks} tick\nL2 หลังรั่วน้อย ${App.th.l2_after_s} วิ\nL3 หลังรั่วมาก ${App.th.l3_after_s} วิ\nลดระดับช้า ${App.th.deescalate_s} วิ\nCAL ${App.th.cal_seconds} วิ`));
  }
}

/* ---------------- events ---------------- */
let evTimer = null;
function refreshEventsSoon() { clearTimeout(evTimer); evTimer = setTimeout(refreshEvents, 300); }
async function refreshEvents() {
  const q = new URLSearchParams({ limit: 300 });
  if ($("#evMachine").value) q.set("machine", $("#evMachine").value);
  if ($("#evLevel").value) q.set("level", $("#evLevel").value);
  if ($("#evUnacked").checked) q.set("unacked", "true");
  try { App.events = (await api("/api/events?" + q)).events; renderEvents(); } catch (_) { }
}
function renderEvents() {
  const t = $("#evTable"); t.innerHTML = "";
  t.append(h("thead", {}, h("tr", {}, ...["เวลา", "เครื่อง", "ระดับ", "ข้อความ", "ผลตรวจ / รับทราบ"].map(x => h("th", {}, x)))));
  const body = h("tbody", {});
  const mname = id => (App.snap.machines.find(m => m.id === id) || { name: id }).name;
  for (const e of App.events) {
    const can = !e.ack_ts && (e.kind === "level" || e.kind === "fault");
    const rl = App.reasons.find(r => r.id === e.ack_reason);
    body.append(h("tr", {},
      h("td", { class: "mono" }, fmtDateTime(e.ts)), h("td", {}, mname(e.machine)),
      h("td", {}, e.level ? h("span", { class: `badge ${e.level}` }, e.level) : "—"),
      h("td", {}, e.message),
      h("td", {}, can ? h("button", { class: "btn small primary", onclick: () => openAck({ event_id: e.id, name: mname(e.machine), msg: e.message }) }, "รับทราบ…")
        : e.ack_ts ? `${rl ? rl.label : e.ack_reason}${e.ack_note ? " — " + e.ack_note : ""} (${e.ack_by || ""} ${fmtClock(e.ack_ts)})` : "")));
  }
  if (!App.events.length) body.append(h("tr", {}, h("td", { colspan: 5, class: "muted" }, "ยังไม่มีเหตุการณ์")));
  t.append(body);
}
function onEvent(e) {
  const m = App.snap.machines.find(x => x.id === e.machine);
  const name = m ? m.name : e.machine;
  if (e.level === "L3" || e.level === "LF") { toast(e.message, "L3"); beep(); }
  else if (e.level === "L2") toast(e.message);
  else if (e.kind === "info") toast(e.message, "ok");
  refreshEventsSoon();
}

/* ---------------- ack dialog ---------------- */
function openAck(ctx) {
  App.ackCtx = ctx;
  $("#ackWhat").textContent = ctx.msg || `เครื่อง: ${ctx.name}`;
  $("#ackNote").value = "";
  $("#ackBy").value = localStorage.getItem("rf_by") || "";
  $("#ackDialog").showModal();
}
async function doAck() {
  const c = App.ackCtx; if (!c) return;
  const by = $("#ackBy").value.trim() || "operator";
  try { localStorage.setItem("rf_by", by); } catch (_) { }
  try {
    await post("/api/ack", { reason: $("#ackReason").value, by, note: $("#ackNote").value, event_id: c.event_id, machine: c.machine });
    toast("บันทึกการรับทราบแล้ว (เก็บเป็นป้ายกำกับ)", "ok");
    $("#ackDialog").close(); refreshEvents(); App.alarmKey = "";
    api("/api/snapshot").then(s => { App.snap.summary = s.summary; scheduleRender(); });
  } catch (e) { toast(e.message, "bad"); }
}

/* ---------------- hardware tab ---------------- */
let hwTimer = 0;
async function renderHardware() {
  const now = Date.now();
  if (now - hwTimer > 2000) {
    hwTimer = now;
    try { App.srcDetail = (await api("/api/sources")).sources; } catch (_) { }
    buildSources();
    if (!$("#rawPause").checked) {
      try { App.raw = (await api("/api/raw?limit=80&q=" + encodeURIComponent($("#rawQ").value))).messages; } catch (_) { }
      renderRaw();
    }
  }
}
const KIND_HELP = {
  mqtt: "ต้องมี Mosquitto ทำงานอยู่ และ ESP32/Raspberry Pi ส่งหัวข้อ raice/<site>/<เครื่อง>/feat",
  serial: "เสียบ ESP32 ผ่าน USB แล้วตั้ง port = \"auto\" หรือ COMx ใน config.toml (firmware ต้องพิมพ์ JSON ทีละบรรทัด)",
  modbus: "ใส่ IP ของ ADAM-6017-D และ channels ให้ตรงกับคู่มือใน config.toml (ยังไม่มีค่าเดาในโค้ด)",
  sim: "สร้างข้อมูลปลอมไว้ทดสอบหน้าจอ — ปิดเมื่อต่อฮาร์ดแวร์จริง (simulator.enabled = false)",
};
function buildSources() {
  const grid = $("#srcGrid"); grid.innerHTML = "";
  for (const so of App.srcDetail) {
    const card = h("div", { class: "panel" },
      h("div", { class: "src-head" }, h("span", { class: `dot ${so.state}` }), h("b", {}, so.label),
        h("span", { class: "badge" }, stateTh(so.state)), h("span", { class: "spacer" }),
        h("span", { class: "muted mono" }, `${so.rate.toFixed(1)} msg/s`)),
      h("div", { class: "muted", style: { fontSize: "12.5px" } }, so.detail || ""),
      h("div", { class: "kv", style: { margin: "8px 0" } },
        ...Object.entries(so.config || {}).flatMap(([k, v]) => [h("span", {}, k), h("span", {}, typeof v === "object" ? JSON.stringify(v) : String(v))]),
        h("span", {}, "ข้อความรวม"), h("span", {}, so.msg_total),
        h("span", {}, "ข้อความล่าสุด"), h("span", {}, so.last_msg_ts ? fmtClock(so.last_msg_ts) : "—")),
      h("div", { class: "btnrow" },
        h("button", { class: "btn small", onclick: () => srcAction(so.name, "start") }, "เริ่ม"),
        h("button", { class: "btn small", onclick: () => srcAction(so.name, "restart") }, "เริ่มใหม่"),
        h("button", { class: "btn small", onclick: () => srcAction(so.name, "stop") }, "หยุด"),
        ["mqtt", "serial", "modbus"].includes(so.kind) ? h("button", { class: "btn small primary", onclick: (e) => runCheck(so.kind, card) }, "ทดสอบการเชื่อมต่อ") : null),
      so.errors && so.errors.length ? h("div", { class: "errs" }, so.errors.slice(-3).join("\n")) : null,
      h("div", { class: "muted", style: { fontSize: "12px", marginTop: "8px" } }, KIND_HELP[so.kind] || ""),
      h("div", { class: "testres" }));
    grid.append(card);
  }
}
async function srcAction(name, a) {
  try { await post(`/api/sources/${name}/${a}`); toast(`${a}: ${name}`, "ok"); hwTimer = 0; renderHardware(); }
  catch (e) { toast(e.message, "bad"); }
}
async function runCheck(kind, card) {
  const out = $(".testres", card); out.className = "testres"; out.textContent = "กำลังทดสอบ…";
  try {
    const r = await post(`/api/hwcheck/${kind}`);
    out.className = "testres " + (r.ok ? "ok" : "bad");
    out.textContent = (r.ok ? "✔ " : "✘ ") + r.detail + (r.hint ? `\n→ ${r.hint}` : "") +
      (r.samples && r.samples.length ? "\nตัวอย่าง: " + r.samples.slice(0, 3).map(x => JSON.stringify(x)).join("\n") : "") +
      (r.registers ? "\nregisters: " + r.registers.join(", ") : "");
  } catch (e) { out.className = "testres bad"; out.textContent = e.message; }
}
function renderRaw() {
  const t = $("#rawTable"); t.innerHTML = "";
  t.append(h("thead", {}, h("tr", {}, ...["เวลา", "source", "topic", "เนื้อหา"].map(x => h("th", {}, x)))));
  const b = h("tbody", {});
  for (const r of App.raw) b.append(h("tr", {}, h("td", { class: "mono" }, fmtClock(r.t)), h("td", {}, r.src), h("td", { class: "mono" }, r.topic), h("td", { class: "mono" }, r.payload)));
  if (!App.raw.length) b.append(h("tr", {}, h("td", { colspan: 4, class: "muted" }, "ยังไม่มีข้อความเข้ามา")));
  t.append(b);
}

/* ---------------- advisor tab ---------------- */

/* ---------------- mascot: ฟักทองที่ปรึกษา ---------------- */
function mascot(level, size) {
  const mouth = level === "ok" ? '<path class="mo" d="M11.5 22.5q4.5 4.6 9 0" />'
    : level === "warn" ? '<path class="mo" d="M12.5 24h7" />'
    : '<path class="mo" d="M11.8 25.4q4.2-4.4 8.4 0" />';
  const brows = level === "ok" ? "" : level === "warn"
    ? '<path class="br" d="M9.5 15.2l4-.8M22.5 15.2l-4-.8" />'
    : '<path class="br" d="M9.3 13.6l4.4 1.6M22.7 13.6l-4.4 1.6" />';
  const cheeks = level === "ok" ? '<ellipse cx="9" cy="21.2" rx="2" ry="1.2" fill="#ff8f5a" opacity=".55"/><ellipse cx="23" cy="21.2" rx="2" ry="1.2" fill="#ff8f5a" opacity=".55"/>' : "";
  const sweat = level === "critical" ? '<path class="sweat" d="M26.6 9.4c1.3 1.8 1.9 2.8 1.9 3.7a1.9 1.9 0 0 1-3.8 0c0-.9.6-1.9 1.9-3.7z" fill="#7cc4ff"/>' : "";
  const s = document.createElement("span");
  s.className = `mascot ${level}`;
  s.style.width = s.style.height = (size || 56) + "px";
  s.setAttribute("role", "img");
  s.setAttribute("aria-label", tt(level === "ok" ? "pk.alt_ok" : level === "warn" ? "pk.alt_warn" : "pk.alt_crit"));
  s.innerHTML = `<svg viewBox="0 0 32 32" aria-hidden="true"><g class="body">
<path d="M16 8.6c0-2.4 1.1-4.2 3.3-5.1" stroke="#5aa845" stroke-width="2.2" fill="none" stroke-linecap="round"/><path d="M19.3 6.4c1.9-1.5 3.7-1.3 4.6-.5-.5 1.9-2.7 2.6-4.6.5z" fill="#5aa845"/>
<ellipse cx="8.6" cy="19.2" rx="6.6" ry="8.8" fill="#d96f00"/><ellipse cx="23.4" cy="19.2" rx="6.6" ry="8.8" fill="#d96f00"/><ellipse cx="16" cy="19.2" rx="6.8" ry="9.8" fill="#f28500"/>
<path d="M11.6 11.4c-1.5 4.8-1.5 11.2 0 16M20.4 11.4c1.5 4.8 1.5 11.2 0 16" stroke="#b85c00" stroke-width="1" fill="none" opacity=".55"/>
<g class="eyes"><ellipse cx="12" cy="18" rx="1.5" ry="${level==="critical"?2.1:1.7}" fill="#2a1b0b"/><ellipse cx="20" cy="18" rx="1.5" ry="${level==="critical"?2.1:1.7}" fill="#2a1b0b"/></g>
${brows}${cheeks}${mouth}</g>${sweat}</svg>`;
  return s;
}

/* ---------------- ฟักทองพูด (ภาษาคน, หลายภาษาผ่าน tt) ---------------- */
const CAUSE_BY_STATE = { S4: "pk.cause_S4", S5: "pk.cause_S5", S6: "pk.cause_S6", S7: "pk.cause_S7" };
function causeOf(m) {
  const out = [];
  if (CAUSE_BY_STATE[m.state]) out.push(tt(CAUSE_BY_STATE[m.state]));
  const live = (m.reasons || []).find(r => r.kind === "live" && /^ดัชนีสุขภาพ/.test(r.text) && r.points > 0);
  if (live && !CAUSE_BY_STATE[m.state]) out.push(tt("pk.cause_day"));
  const lrn = (m.reasons || []).filter(r => r.kind === "learned");
  if (lrn.length) out.push(tt(/^ช่วง /.test(lrn[0].text) ? "pk.cause_hour" : /^สภาพอากาศ/.test(lrn[0].text) ? "pk.cause_wx" : "pk.cause_hist"));
  return out.slice(0, 2);
}
function stepPlain(s, ms) {
  const m = ms.find(x => x.id === s.machine);
  const name = m ? m.name : "";
  if (s.action === "run") return tt("pk.step_run", { name });
  if (s.action === "start") return tt("pk.step_start", { name });
  if (s.action === "prefer") return tt("pk.step_prefer", { name });
  if (s.action === "none") return tt("pk.step_none");
  return null;
}
function pumpkinSays(a) {
  const ms = a.machines || [];
  const join = tt("pk.join");
  if (a.level === "ok") {
    const run = ms.filter(m => m.action === "run" || m.action === "inspect_soon").map(m => m.name);
    const idle = ms.filter(m => m.action === "idle").map(m => m.name);
    const lines = [];
    if (run.length) lines.push(tt("pk.ok_run", { names: run.join(join) }));
    if (idle.length) lines.push(tt("pk.ok_idle", { names: idle.join(join) }));
    if (!lines.length) lines.push(tt("pk.nodata"));
    return { title: tt("pk.ok_title"), lines };
  }
  const lines = [];
  for (const m of ms.filter(x => ["stop_inspect", "inspect_soon", "check_sensor"].includes(x.action))) {
    const key = m.action === "stop_inspect" ? "pk.todo_stop" : m.action === "check_sensor" ? "pk.todo_sensor" : "pk.todo_soon";
    const why = causeOf(m);
    lines.push(tt(key, { name: m.name }) + (why.length ? tt("pk.because", { why: why.join(tt("pk.and")) }) : ""));
  }
  for (const s of (a.steps || [])) {
    if (lines.length >= 3) break;
    if (["prefer", "start", "run", "none"].includes(s.action)) { const t = stepPlain(s, ms); if (t) lines.push(t); }
  }
  lines.push(tt("pk.note"));
  return { title: a.level === "critical" ? tt("pk.crit_title") : tt("pk.warn_title"), lines };
}
function speechBubble(a, max) {
  const s = pumpkinSays(a);
  return h("div", { class: `bubble ${a.level}` }, h("div", { class: "bt" }, s.title), ...s.lines.slice(0, max || 9).map(x => h("div", { class: x.startsWith("(") ? "bl note" : "bl" }, x)));
}

function renderAdvBar() {
  const box = $("#advBar"), a = App.advice;
  if (!box) return;
  box.classList.toggle("hidden", !a);
  if (!a) return;
  const w = a.weather || {};
  box.innerHTML = "";
  box.style.borderLeftColor = LV_COLOR[a.level];
  box.onclick = () => switchTab("advisor");
  box.append(mascot(a.level, 64), speechBubble(a, 3),
    h("div", { class: "wxm" }, w.ok ? [h("span", {}, `${a.time.text} น.`), h("span", {}, `${fmt(w.temp_c, 1)}°C`), h("span", {}, `ชื้น ${fmt(w.humidity, 0)}%`), h("span", {}, w.rain_mm >= .1 ? "ฝนตก" : "ไม่มีฝน")] : [h("span", {}, `${a.time.text} น.`), h("span", { class: "muted" }, "ไม่มีข้อมูลอากาศ")]),
    h("div", { class: "advbtns" },
      h("button", { class: "btn small primary", onclick: (e) => { e.stopPropagation(); window.PumpkinChat && window.PumpkinChat.open(); } }, "💬 ถามฟักทอง"),
      h("button", { class: "btn small" }, "ดูรายละเอียด ›")));
}

const LV_COLOR = { ok: "#2E8B57", warn: "#F5B400", critical: "#C0392B" };
const BASIS_TH = { live: "วัดสด", learned: "เรียนรู้จากประวัติ", context: "บริบท" };
function riskColor(v) { return v < 30 ? "#3fbf7f" : v < 60 ? "#f5b400" : "#ff5a4a"; }

function renderAdvisor() {
  const a = App.advice;
  if (!a) { $("#advHead").textContent = "กำลังรอข้อมูลจากที่ปรึกษา…"; return; }
  const sel = $("#learnMachine");
  if (!sel.options.length) {
    for (const m of App.snap.machines) sel.append(h("option", { value: m.id }, m.name));
    sel.addEventListener("change", renderLearned);
    $("#learnRecompute").addEventListener("click", async () => {
      try { App.learned = await post("/api/learned/recompute"); renderLearned(); toast("คำนวณจากฐานข้อมูลใหม่แล้ว", "ok"); } catch (e) { toast(e.message, "bad"); }
    });
  }
  // headline + time
  const hd = $("#advHead"); hd.innerHTML = "";
  hd.append(h("div", { class: "advhl" },
    h("span", { class: `pill ${a.level}` }, a.headline),
    h("div", {}, h("div", { class: "big" }, `${a.time.text} น. · ${a.time.shift}`),
      h("div", { class: "muted", style: { fontSize: "12.5px" } }, "ที่ปรึกษาประเมินใหม่ทุกไม่กี่วินาทีจากข้อมูลสด + ประวัติ + สภาพอากาศ"))));
  hd.append(h("div", { class: "advspeak" }, mascot(a.level, 84), speechBubble(a)));
  if (a.context && a.context.length) hd.append(h("div", { class: "tags", style: { marginTop: "10px" } }, ...a.context.map(c => h("span", { class: "tag context" }, c))));
  if (a.learned_note) hd.append(h("div", { class: "muted", style: { marginTop: "10px", fontSize: "13px" } }, "ℹ " + a.learned_note));
  // weather
  const w = a.weather, wb = $("#advWx"); wb.innerHTML = "";
  wb.append(h("h3", {}, "สภาพอากาศตอนนี้", h("small", {}, w.ok ? `${w.text || ""}${w.stale ? " · ข้อมูลอาจเก่า" : ""}` : "")));
  if (w.ok) {
    wb.append(h("div", { class: "wxgrid" },
      h("div", {}, h("label", {}, "อุณหภูมิ"), h("b", {}, fmt(w.temp_c, 1) + "°C")),
      h("div", {}, h("label", {}, "ความชื้น"), h("b", {}, fmt(w.humidity, 0) + "%")),
      h("div", {}, h("label", {}, "ฝน"), h("b", {}, fmt(w.rain_mm, 1) + " มม.")),
      h("div", {}, h("label", {}, "ลม"), h("b", {}, fmt(w.wind_kmh, 0) + " กม./ชม."))));
    const hrs = (w.hourly || []).slice(0, 6);
    if (hrs.length) wb.append(h("div", { class: "fc" }, ...hrs.map(x => h("div", {}, h("div", { class: "muted" }, fmtClock(x.t).slice(0, 5)), h("b", {}, fmt(x.temp_c, 0) + "°"), h("div", { class: "r" }, `ฝน ${fmt(x.rain_prob, 0)}%`)))));
    if (w.error) wb.append(h("div", { class: "errs" }, "ดึงข้อมูลล่าสุดไม่สำเร็จ ใช้ค่าเดิม: " + w.error));
    if (w.simulated) wb.append(h("div", { class: "muted", style: { fontSize: "12px", marginTop: "8px" } }, "สภาพอากาศในหน้าเดโมเป็นค่าจำลอง"));
  } else {
    wb.append(h("div", { class: "muted" }, `ยังไม่มีข้อมูลสภาพอากาศ: ${w.error || ""}`),
      h("div", { class: "muted", style: { fontSize: "12.5px", marginTop: "6px" } }, "ตรวจอินเทอร์เน็ตของเครื่อง และพิกัด latitude/longitude ใน config.toml หัวข้อ [weather]"));
  }
  // steps
  $("#advDisc").textContent = a.disclaimer;
  const st = $("#advSteps"); st.innerHTML = "";
  a.steps.forEach((s, i) => st.append(h("div", { class: "step" }, h("div", { class: "n", style: { background: LV_COLOR[a.level] + "55" } }, i + 1),
    h("div", {}, h("div", { class: "tx" }, s.text),
      h("div", { class: "tags" }, ...s.basis.map(b => h("span", { class: `tag ${b}` }, BASIS_TH[b] || b)), h("span", { class: "tag" }, `ความมั่นใจ: ${s.confidence}`))))));
  // machines
  const mb = $("#advMachines"); mb.innerHTML = "";
  for (const m of a.machines) {
    mb.append(h("div", { class: "risk" },
      h("div", { class: "rh" }, h("b", {}, m.name), h("span", {}, m.action_text, h("b", { style: { marginLeft: "10px", color: riskColor(m.score) } }, `${m.score.toFixed(0)}/100`))),
      h("div", { class: "rbar" }, h("i", { style: { width: m.score + "%", background: riskColor(m.score) } })),
      h("ul", {}, ...m.reasons.map(r => h("li", {}, h("span", { class: `tag ${r.kind}`, style: { marginRight: "6px" } }, BASIS_TH[r.kind]), r.text, r.points ? h("span", { class: "pts" }, `+${r.points}`) : null)))));
  }
  renderLearned();
}

async function loadLearned() {
  try { App.learned = await api("/api/learned"); } catch (_) { }
  scheduleRender();
}

function renderLearned() {
  const L = App.learned, sel = $("#learnMachine");
  if (!L || !sel.value) return;
  const m = (L.machines || {})[sel.value];
  $("#learnMeta").textContent = L.generated_at ? `คำนวณเมื่อ ${fmtClock(L.generated_at)} · ย้อนหลัง ${L.history_days} วัน${L.simulated ? " · ข้อมูลตัวอย่างจำลอง" : ""}` : "";
  if (!m) { $("#learnNote").textContent = "ยังไม่มีข้อมูลของเครื่องนี้"; return; }
  hourBars($("#learnHours"), m.hours, m.baseline_rate, L.min_samples);
  const t = $("#learnWx"); t.innerHTML = "";
  t.append(h("thead", {}, h("tr", {}, ...["กลุ่มสภาพอากาศ", "ตัวอย่าง", "รั่ว", "เท่าของเฉลี่ย", "ผล"].map(x => h("th", {}, x)))));
  const b = h("tbody", {});
  for (const rows of Object.values(m.weather || {})) for (const r of rows) {
    const verdict = !r.enough ? "ข้อมูลยังไม่พอ" : r.significant ? "ใช้เพิ่มความเสี่ยง" : "ไม่ต่างจากปกติ";
    b.append(h("tr", {}, h("td", {}, r.bucket), h("td", { class: "mono" }, r.n), h("td", { class: "mono" }, r.rate == null ? "—" : (r.rate * 100).toFixed(1) + "%"),
      h("td", { class: "mono" }, r.lift == null ? "—" : r.lift.toFixed(2) + "×"), h("td", { style: { color: r.significant ? "var(--warn)" : "var(--muted)" } }, verdict)));
  }
  if (!b.children.length) b.append(h("tr", {}, h("td", { colspan: 5, class: "muted" }, "ยังไม่มีบันทึกสภาพอากาศเทียบกับข้อมูลเครื่อง — ระบบเริ่มเก็บเมื่อเปิดใช้งานและต่ออินเทอร์เน็ต")));
  t.append(b);
  $("#learnNote").textContent = m.running_samples
    ? `สะสม ${m.running_samples} ตัวอย่างขณะเดินเครื่อง (รั่ว ${m.leak_samples}) · อัตรารั่วเฉลี่ย ${(m.baseline_rate * 100).toFixed(2)}% · กลุ่มต้องมีอย่างน้อย ${L.min_samples} ตัวอย่างและสูงกว่าเฉลี่ย ≥ ${L.lift_min} เท่า จึงจะถูกนำไปเพิ่มความเสี่ยง (ค่าเริ่มต้น ปรับใน config.toml)`
    : "ยังไม่มีข้อมูลขณะเดินเครื่องของเครื่องนี้ในฐานข้อมูล";
}

/* ---------------- audio ---------------- */
let actx = null;
function beep() {
  if (!App.sound) return;
  try {
    actx = actx || new (window.AudioContext || window.webkitAudioContext)();
    for (let i = 0; i < 3; i++) {
      const o = actx.createOscillator(), g = actx.createGain();
      o.frequency.value = 880; g.gain.value = 0.12; o.connect(g); g.connect(actx.destination);
      o.start(actx.currentTime + i * 0.35); o.stop(actx.currentTime + i * 0.35 + 0.2);
    }
  } catch (_) { }
}

/* ---------------- tabs & wiring ---------------- */
function switchTab(t) {
  App.tab = t;
  $$(".tab-btn").forEach(b => b.classList.toggle("active", b.dataset.tab === t));
  $$(".tab").forEach(s => s.classList.toggle("hidden", s.id !== `tab-${t}`));
  if (t === "events") refreshEvents();
  if (t === "hardware") hwTimer = 0;
  if (t === "advisor") loadLearned();
  history.replaceState(null, "", "#" + t);
  scheduleRender();
}

window.addEventListener("DOMContentLoaded", () => {
  $$(".tab-btn").forEach(b => b.addEventListener("click", () => switchTab(b.dataset.tab)));
  $("#soundBtn").addEventListener("click", () => {
    App.sound = !App.sound; $("#soundBtn").textContent = `เสียงเตือน: ${App.sound ? "เปิด" : "ปิด"}`; if (App.sound) beep();
  });
  $("#ackCancel").addEventListener("click", () => $("#ackDialog").close());
  $("#ackOk").addEventListener("click", doAck);
  $("#mAck").addEventListener("click", () => openAck({ machine: App.sel, name: selName() }));
  $("#mReset").addEventListener("click", async () => {
    if (!confirm(tt("confirm.reset", { name: tr(selName()) }))) return;
    try { await post("/api/screen_reset", { machine: App.sel }); toast("รีเซ็ตอายุตะแกรงแล้ว", "ok"); } catch (e) { toast(e.message, "bad"); }
  });
  $("#rangeSel").addEventListener("change", () => { App.longHist = null; scheduleRender(); });
  $("#wfMachine").addEventListener("change", () => { App.sel = $("#wfMachine").value; scheduleRender(); });
  ["evMachine", "evLevel", "evUnacked"].forEach(id => $("#" + id).addEventListener("change", refreshEvents));
  $("#rawQ").addEventListener("input", () => { hwTimer = 0; renderHardware(); });
  $("#portsBtn").addEventListener("click", async () => {
    $("#portsBox").textContent = "กำลังค้นหา…";
    try {
      const r = await api("/api/ports"); const box = $("#portsBox"); box.innerHTML = "";
      if (!r.ports.length) box.textContent = "ไม่พบพอร์ต serial — เสียบสาย USB / ลงไดรเวอร์ CP210x หรือ CH340";
      for (const p of r.ports) box.append(h("div", {}, h("b", { class: "mono" }, p.device), ` ${p.description || ""} `, p.likely_esp32 ? h("span", { class: "badge L0" }, "น่าจะเป็น ESP32 " + (p.hint || "")) : null));
    } catch (e) { $("#portsBox").textContent = e.message; }
  });
  window.addEventListener("resize", scheduleRender);
  window.addEventListener("langchange", () => { buildSimButtons && App.snap && buildSimButtons(); scheduleRender(); });
  setInterval(() => { if (App.snap) scheduleRender(); }, 1000);
  setInterval(() => { if (App.tab === "advisor") loadLearned(); }, 60000);
  const t0 = (location.hash || "#overview").slice(1);
  if (["overview", "machine", "workflow", "advisor", "events", "hardware"].includes(t0)) App.tab = t0;
  connectWS();
  setTimeout(() => switchTab(App.tab), 50);
});
