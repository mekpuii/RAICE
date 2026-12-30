/* Live workflow diagram + state diagram (pure SVG, no libraries). */
"use strict";

const NODE_INFO = {
  piezo: { t: "Piezo + Guitar pickup", d: "เซนเซอร์วัดการสั่นของผนังท่อ bran ติดภายนอกท่อ (ไม่ต้องใช้ไฟเลี้ยง) piezo เป็นช่องหลัก ส่วน guitar pickup เป็นช่องอ้างอิง" },
  esp: { t: "ESP32 C1 board", d: "ขยาย/กรองสัญญาณ อ่าน ADC 8 kHz คำนวณ RMS และ impact rate ทุก 0.1–1 วินาที ตัดสินใจเตือนเองด้วยกฎเดิม (fw 0.2.0) ส่งเวกเตอร์ฟีเจอร์เข้า hub ผ่าน MQTT (Ethernet) หรือ USB serial" },
  light: { t: "Tower light + horn", d: "ไฟ 3 สีและแตร 24 V ที่หน้างาน ทำงานเองจาก ESP32 แม้เครือข่ายหรือคอมล่ม (ตาข่ายนิรภัย) แดชบอร์ดไม่ได้ควบคุมโดยตรง ส่งได้แค่คำสั่งรับทราบ (ack)" },
  adam: { t: "ADAM-6017-D + CT", d: "โมดูล analog input ผ่าน Ethernet อ่านกระแสมอเตอร์จาก CT เป็นข้อมูลเสริม ใช้แยก IDLE/RUN และบริบทของภาระ ไม่ใช้ตัดสินเสียงเป็นเงื่อนไขเดี่ยว (ยืนยันรีจิสเตอร์กับคู่มือก่อนใช้)" },
  mqtt: { t: "MQTT broker (Mosquitto)", d: "ช่องทางหลัก: แดชบอร์ดเป็น MQTT client ติดตาม raice/# แล้วแปลง payload ด้วย [field_map] ใน config.toml หาก firmware ใช้ชื่อ/หัวข้อต่างออกไป ปรับที่ config ได้โดยไม่ต้องแก้โค้ด" },
  serial: { t: "USB Serial", d: "ใช้ตอนทดสอบบนโต๊ะ: อ่านบรรทัด JSON หรือ CSV จากพอร์ต COM ของ ESP32 โดยตรง เลือกพอร์ตอัตโนมัติถ้าเป็นชิป CP210x / CH340 / FTDI / ESP32-S3" },
  modbus: { t: "Modbus/TCP", d: "poll ADAM-6017-D ตามรอบ (poll_ms) แล้วแปลงค่า raw เป็นหน่วยวิศวกรรมตามที่ตั้งใน [[modbus.channels]] ไม่มีค่าเดาในโค้ด ต้องตั้งให้ตรงกับคู่มือ" },
  sim: { t: "Simulator", d: "สร้างข้อมูลจำลองตามจำนวนเครื่องที่ตั้งไว้ (ปกติ รั่วน้อย รั่วมาก เคาะท่อ หยุด เซนเซอร์เสีย) ไว้พัฒนา/สาธิต ไม่ใช่หลักฐานเกี่ยวกับโรงสีจริง ปิดได้ใน config.toml" },
  ing: { t: "① Ingest + merge", d: "รับตัวอย่างจากทุก source รวมฟีเจอร์ของเครื่องเดียวกัน (เช่น เสียงจาก MQTT + กระแสจาก Modbus) จำกัดรอบการตัดสินใจ ≈ 1 ครั้ง/วินาที/เครื่อง และสร้างเครื่องใหม่อัตโนมัติถ้าเจอ id ที่ไม่รู้จัก" },
  sm: { t: "② State machine S0–S7", d: "กฎ rule-based ที่เทียบเท่า fw 0.2.0 + สถานะที่เพิ่ม: ตัดสินใจรายวินาที ใช้โหวต N จาก M และ hysteresis (ขึ้นเร็ว ลงช้า) ช่องนี้คือจุดที่เสียบโมเดล ML ที่เทรนแล้วแทนกฎได้ (app/analytics/ml.py)" },
  lv: { t: "③ ระดับ L0–L3 + คำแนะนำ", d: "แปลงสถานะเป็นระดับการตัดสินใจ: L2 เตือน (รั่วน้อยนาน ≥ 10 วินาที) · L3 วิกฤต (รั่วมาก ≥ 5 วินาที) · LF เซนเซอร์ผิดปกติ v1 เป็นแบบ advisory คือแนะนำให้หยุด ผู้ปฏิบัติงานเป็นผู้ตัดสิน" },
  hl: { t: "④ สุขภาพ / ชั่วโมงทำงาน", d: "นับชั่วโมงทำงานต่อเครื่อง อายุตะแกรง (รีเซ็ตเมื่อเปลี่ยน) และดัชนีสุขภาพ 0–100 จากนาทีรั่ว/จำนวนเหตุการณ์ใน 24 ชั่วโมง เป็นสูตรอย่างง่าย ยังไม่ใช่การพยากรณ์อายุคงเหลือ" },
  ack: { t: "⑤ ACK + ป้ายกำกับ", d: "ผู้ปฏิบัติงานกดรับทราบพร้อมเลือกผลการตรวจ (พบตะแกรงฉีก / เตือนผิด / เสียงเครื่องอื่น ...) ระบบเก็บเป็น ground truth และส่งคำสั่ง ack กลับไปที่ฮาร์ดแวร์ถ้ามีช่องทางส่ง" },
  db: { t: "SQLite", d: "เก็บฟีเจอร์ (ทุก 2 วินาที), ประวัติสถานะ, เหตุการณ์ และชั่วโมงทำงาน ในไฟล์เดียว data/riceflow.db (WAL) เก็บย้อนหลังตาม retention_days" },
  ws: { t: "WebSocket → แดชบอร์ด", d: "ส่งข้อมูลสดให้หน้าเว็บทุก tick (≈ 1 Hz ต่อเครื่อง) พร้อมสถานะ source ทุก 2 วินาที รับเฉพาะ origin ที่เป็น localhost" },
  ev: { t: "เหตุการณ์ + การแจ้งเตือน", d: "สร้างเหตุการณ์เมื่อเข้าสู่ L2/L3/LF และเมื่อกลับสู่ปกติ แสดงเป็นแถบสีแดง toast และเสียงเตือน (เปิดเองจากปุ่มด้านบน)" },
  csv: { t: "ส่งออก CSV", d: "ดาวน์โหลดฟีเจอร์ (samples.csv) และป้ายกำกับ (labels.csv) เพื่อเทรนตัวจำแนกสถานะภายหลัง ตามแผนเก็บข้อมูลในโปรเจกต์" },
};

const WF_NODES = [
  // G1 hardware
  { id: "piezo", x: 35, y: 70, kind: "hw" }, { id: "esp", x: 35, y: 190, kind: "hw", src: ["mqtt", "serial"] },
  { id: "light", x: 35, y: 310, kind: "hw" }, { id: "adam", x: 35, y: 470, kind: "hw", src: ["modbus"] },
  // G2 transports
  { id: "mqtt", x: 320, y: 70, kind: "tr", src: ["mqtt"], sub: "Mosquitto · raice/#" },
  { id: "serial", x: 320, y: 190, kind: "tr", src: ["serial"], sub: "ESP32 ผ่านสาย USB" },
  { id: "sim", x: 320, y: 310, kind: "tr", src: ["sim"], sub: "ข้อมูลจำลอง ไม่ใช่ของจริง" },
  { id: "modbus", x: 320, y: 470, kind: "tr", src: ["modbus"], sub: "ADAM-6017-D" },
  // G3 engine
  { id: "ing", x: 605, y: 70, kind: "engine", sub: "รวมฟีเจอร์ · field_map" },
  { id: "sm", x: 605, y: 170, kind: "engine", sub: "โหวต N/M + hysteresis" },
  { id: "lv", x: 605, y: 270, kind: "engine", sub: "advisory-first" },
  { id: "hl", x: 605, y: 370, kind: "engine", sub: "health index · run-hours" },
  { id: "ack", x: 605, y: 470, kind: "engine", sub: "ผู้ปฏิบัติงานตรวจ → ป้ายกำกับ" },
  // G4 outputs
  { id: "db", x: 940, y: 70, kind: "out", sub: "samples · state · events" },
  { id: "ws", x: 940, y: 190, kind: "out", sub: "กราฟสด · แผนผัง" },
  { id: "ev", x: 940, y: 330, kind: "out", sub: "แถบเตือน · เสียง · toast" },
  { id: "csv", x: 940, y: 470, kind: "out", sub: "samples/labels สำหรับ ML" },
];
const WF_SUB = {
  piezo: "สั่นสะเทือนผนังท่อ bran", esp: "8 kHz → RMS / impact · เตือนเอง",
  light: "ไฟ/แตรหน้างาน (ทำงานเอง)", adam: "กระแสมอเตอร์ (analog)",
};
const NW = 210, NH = 78, EW = 260, EH = 70;
const WF_EDGES = [
  ["piezo", "esp", "v"], ["esp", "light", "v"], ["esp", "mqtt"], ["esp", "serial"], ["adam", "modbus"],
  ["mqtt", "ing", null, "mqtt"], ["serial", "ing", null, "serial"], ["sim", "ing", null, "sim"], ["modbus", "ing", null, "modbus"],
  ["ing", "sm", "v", "*"], ["sm", "lv", "v", "*"], ["lv", "hl", "v", "*"], ["hl", "ack", "v", "*"],
  ["ing", "db", null, "*"], ["sm", "ws", null, "*"], ["lv", "ev", null, "*"], ["ack", "csv", null, "*"],
];

let WF = { nodes: {}, edges: [], sel: null };

function nodeBox(n) {
  const w = n.kind === "engine" ? EW : NW, hh = n.kind === "engine" ? EH : NH;
  return { x: n.x, y: n.y, w, h: hh };
}

function buildWorkflow(onSelect) {
  const svg = $("#wfSvg");
  svg.innerHTML = "";
  svg.append(s("defs", {},
    s("marker", { id: "ah", viewBox: "0 0 10 10", refX: "9", refY: "5", markerWidth: "7", markerHeight: "7", orient: "auto" },
      s("path", { d: "M0,0 L10,5 L0,10 z", fill: "#6b655f" }))));
  const groups = [
    [15, "ฮาร์ดแวร์หน้างาน", 250], [300, "ช่องทางเชื่อมต่อ (app/hw)", 250],
    [585, "Engine (engine.py + analytics)", 300], [920, "ผลลัพธ์", 245],
  ];
  for (const [x, label, w] of groups) {
    svg.append(s("rect", { class: "group", x, y: 36, width: w, height: 585 }));
    svg.append(s("text", { class: "glabel", x: x + 14, y: 58 }, label));
  }
  const byId = {};
  WF_NODES.forEach(n => { byId[n.id] = n; });

  // edges first (so nodes paint on top)
  const edgeLayer = s("g", {});
  svg.append(edgeLayer);
  WF.edges = [];
  for (const [a, b, mode, key] of WF_EDGES) {
    const A = nodeBox(byId[a]), B = nodeBox(byId[b]);
    let d;
    if (mode === "v") {
      const x1 = A.x + A.w / 2, y1 = A.y + A.h, y2 = B.y;
      d = `M${x1},${y1} L${x1},${y2 - 2}`;
    } else {
      const x1 = A.x + A.w, y1 = A.y + A.h / 2, x2 = B.x, y2 = B.y + B.h / 2, dx = (x2 - x1) * 0.5;
      d = `M${x1},${y1} C${x1 + dx},${y1} ${x2 - dx},${y2} ${x2 - 2},${y2}`;
    }
    const p = s("path", { class: "edge", d, "marker-end": "url(#ah)" });
    edgeLayer.append(p);
    WF.edges.push({ el: p, a, b, key: key || (a === "esp" || a === "adam" || a === "piezo" ? a : null) });
  }
  // dashed back-channel: ACK -> MQTT (cmd/ack)
  const ackB = nodeBox(byId.ack), mqB = nodeBox(byId.mqtt);
  const dback = `M${ackB.x},${ackB.y + 22} C 555,${ackB.y + 22} 560,${mqB.y + 40} ${mqB.x + mqB.w + 3},${mqB.y + mqB.h - 12}`;
  edgeLayer.append(s("path", { class: "edge dash", d: dback, "marker-end": "url(#ah)" }));
  svg.append(s("text", { x: 556, y: 300, "font-size": 11, fill: "#c28a3a", transform: "rotate(-90 556 300)", style: "fill:#c28a3a;font-size:11px" }, "cmd ack → ฮาร์ดแวร์"));

  WF.nodes = {};
  for (const n of WF_NODES) {
    const b = nodeBox(n), info = NODE_INFO[n.id];
    const g = s("g", { class: `node ${n.kind}`, "data-id": n.id, onclick: () => onSelect(n.id) });
    g.append(s("rect", { x: b.x, y: b.y, width: b.w, height: b.h }));
    g.append(s("text", { class: "t1", x: b.x + 14, y: b.y + 26 }, info.t));
    g.append(s("text", { class: "t2", x: b.x + 14, y: b.y + 46 }, n.sub || WF_SUB[n.id] || ""));
    const t3 = s("text", { class: "t3", x: b.x + 14, y: b.y + b.h - 10 }, "");
    g.append(t3);
    svg.append(g);
    WF.nodes[n.id] = { g, t3, def: n };
  }
}

function srcStatus(sources, names) {
  // best status among a node's sources: connected > connecting > error > disabled/idle
  const order = { connected: 0, connecting: 1, error: 2, idle: 3, disabled: 4 };
  let best = null;
  for (const nm of names || []) {
    const so = sources.find(x => x.name === nm);
    if (so && (!best || order[so.state] < order[best.state])) best = so;
  }
  return best;
}

function updateWorkflow(snap, sel) {
  const sources = snap.sources || [];
  const rate = nm => ((sources.find(x => x.name === nm) || {}).rate) || 0;
  const total = sources.reduce((a, x) => a + (x.state === "connected" ? x.rate : 0), 0);
  for (const [id, nd] of Object.entries(WF.nodes)) {
    const def = nd.def;
    let cls = `node ${def.kind}`;
    let line = "";
    if (def.src) {
      const best = srcStatus(sources, def.src);
      const st = best ? best.state : "disabled";
      if (def.kind === "tr" || def.id === "esp" || def.id === "adam") cls += ` ${st}`;
      if (def.kind === "tr" && best) line = `${best.rate.toFixed(1)} msg/s · ${stateTh(st)}`;
      if (def.kind === "hw") {
        const r = def.src.reduce((a, nm) => a + rate(nm), 0);
        line = r > 0 ? `ข้อมูลเข้า ${r.toFixed(1)} msg/s` : "ยังไม่เห็นข้อมูล";
      }
    } else if (def.kind === "engine") {
      if (id === "ing") line = `${total.toFixed(1)} msg/s รวม`;
      if (id === "sm") line = `${(snap.machines || []).filter(m => m.state).length}/${(snap.machines || []).length} เครื่องมีสถานะ`;
      if (id === "lv") line = `L2:${snap.summary.L2} L3:${snap.summary.L3} LF:${snap.summary.LF}`;
      if (id === "hl") line = `รวม ${snap.summary.run_hours_24h} ชม./24 ชม.`;
      if (id === "ack") line = `รอรับทราบ ${snap.summary.unacked} รายการ`;
    }
    if (sel === id) cls += " sel";
    nd.g.setAttribute("class", cls);
    nd.t3.textContent = line;
  }
  for (const e of WF.edges) {
    let on = false, spd = 1.4;
    if (e.key === "*") { on = total > 0; spd = Math.max(0.4, 2 / (1 + total / 3)); }
    else if (e.key) {
      const r = e.key === "esp" ? rate("mqtt") + rate("serial") : e.key === "adam" ? rate("modbus") : rate(e.key);
      on = r > 0; spd = Math.max(0.4, 2 / (1 + r / 3));
    } else if (e.a === "esp") {
      on = e.b === "mqtt" ? rate("mqtt") > 0 : e.b === "serial" ? rate("serial") > 0 : total > 0;
    }
    if (e.a === "esp" && e.b === "mqtt") { on = rate("mqtt") > 0; }
    if (e.a === "esp" && e.b === "serial") { on = rate("serial") > 0; }
    if (e.a === "adam" && e.b === "modbus") { on = rate("modbus") > 0; }
    e.el.setAttribute("class", "edge" + (on ? " flow" : ""));
    e.el.style.setProperty("--spd", spd.toFixed(2) + "s");
  }
}

function stateTh(st) {
  return { connected: "เชื่อมต่อแล้ว", connecting: "กำลังต่อ…", error: "ผิดพลาด", disabled: "ปิดอยู่", idle: "ว่าง" }[st] || st;
}

/* ------------------------------------------------------------------ */
/* State diagram                                                      */
/* ------------------------------------------------------------------ */
const ST_POS = {
  S0: [40, 40], S1: [40, 190], S2: [330, 190], S3: [620, 190], S4: [930, 40], S5: [930, 330], S6: [620, 340], S7: [40, 340],
};
const SW = 210, SH = 82;
let ST = { nodes: {} };

function buildStateDiagram(states) {
  const svg = $("#stSvg");
  svg.innerHTML = "";
  svg.append(s("defs", {},
    s("marker", { id: "ah2", viewBox: "0 0 10 10", refX: "9", refY: "5", markerWidth: "7", markerHeight: "7", orient: "auto" },
      s("path", { d: "M0,0 L10,5 L0,10 z", fill: "#8d867f" }))));
  const c = id => { const [x, y] = ST_POS[id]; return { x, y, cx: x + SW / 2, cy: y + SH / 2, r: x + SW, b: y + SH }; };
  const line = (d, dash, label, lx, ly) => {
    svg.append(s("path", { d, fill: "none", stroke: "#8d867f", "stroke-width": 2, "stroke-dasharray": dash ? "6 5" : null, "marker-end": "url(#ah2)" }));
    if (label) svg.append(s("text", { x: lx, y: ly, "font-size": 12, style: "fill:#c4beb7;font-size:12px", "text-anchor": "middle" }, label));
  };
  const S = id => c(id);
  line(`M${S("S0").cx},${S("S0").b} L${S("S1").cx},${S("S1").y - 2}`, false, "baseline เสร็จ", S("S0").cx + 52, 152);
  line(`M${S("S1").r},${S("S1").cy - 14} L${S("S2").x - 2},${S("S2").cy - 14}`, false, "ป้อนวัตถุดิบ", (S("S1").r + S("S2").x) / 2, S("S2").cy - 22);
  line(`M${S("S2").x},${S("S2").cy + 16} L${S("S1").r + 2},${S("S1").cy + 16}`, true, "หยุด", (S("S1").r + S("S2").x) / 2, S("S2").cy + 34);
  line(`M${S("S2").r},${S("S2").cy - 14} L${S("S3").x - 2},${S("S3").cy - 14}`, false, "ป้อนเสถียร", (S("S2").r + S("S3").x) / 2, S("S2").cy - 22);
  line(`M${S("S3").x},${S("S3").cy + 16} L${S("S2").r + 2},${S("S2").cy + 16}`, true, "ป้อนเปลี่ยน", (S("S2").r + S("S3").x) / 2, S("S2").cy + 34);
  line(`M${S("S3").r - 20},${S("S3").y} C ${S("S3").r + 40},${S("S3").y - 60} ${S("S4").x - 60},${S("S4").cy} ${S("S4").x - 2},${S("S4").cy}`, false, "ratio ≥ 2.5", 800, 120);
  line(`M${S("S4").cx},${S("S4").b} L${S("S5").cx},${S("S5").y - 2}`, false, "ratio ≥ 4 นาน 3 วินาที", S("S4").cx + 80, 240);
  line(`M${S("S3").cx},${S("S3").b} C ${S("S3").cx},${S("S3").b + 60} ${S("S6").cx},${S("S6").y - 60} ${S("S6").cx},${S("S6").y - 2}`, false, "กระแทกสั้น ไม่เหมือนข้าว", S("S3").cx + 100, 300);
  line(`M${S("S5").x},${S("S5").cy + 10} C ${S("S5").x - 140},${S("S5").cy + 10} ${S("S3").r + 120},${S("S3").b + 20} ${S("S3").r - 6},${S("S3").b - 10}`, true, "ปกติต่อเนื่อง 30 วินาที", 820, 330);
  line(`M${S("S7").cx},${S("S7").y} L${S("S1").cx},${S("S1").b + 2}`, true, "ทุกสถานะ → ข้อมูล/เซนเซอร์ผิดปกติ", S("S7").cx + 105, 295);

  ST.nodes = {};
  for (const id of Object.keys(ST_POS)) {
    const [x, y] = ST_POS[id], st = states[id];
    const g = s("g", { class: "sn", "data-s": id });
    g.append(s("rect", { x, y, width: SW, height: SH, style: `fill:${st.color}33;stroke:${st.color}` }));
    g.append(s("rect", { x, y, width: 8, height: SH, style: `fill:${st.color};rx:4` }));
    g.append(s("text", { x: x + 20, y: y + 28, style: "font-size:16px;font-weight:700" }, `${id}  ${st.code}`));
    g.append(s("text", { x: x + 20, y: y + 50, style: "font-size:12px;fill:#c4beb7" }, st.name));
    const t = s("text", { x: x + 20, y: y + 70, style: "font-size:11.5px;fill:#f5b400;font-family:Consolas,monospace" }, "");
    g.append(t);
    svg.append(g);
    ST.nodes[id] = { g, t };
  }
}

function updateStateDiagram(m) {
  const cur = m && m.state ? m.state.state : null;
  for (const [id, n] of Object.entries(ST.nodes)) {
    n.g.setAttribute("class", "sn" + (id === cur ? " cur" : ""));
    n.t.textContent = id === cur ? `● ตอนนี้ · ${fmtDur(m.state.dwell_s)} · ${m.state.level}` : "";
  }
}
