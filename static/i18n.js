/* i18n: Thai (source language) / English / Simplified Chinese.
   - tt(key, vars)  : messages composed in code (pumpkin speech, chat UI)
   - DOM translator : every Thai text/attribute in the page is rewritten through PHRASES + RULES,
                      so server-provided strings (state names, advisor reasons) are covered too.
   Thai stays the source of truth; switching back to Thai restores the original text. */
"use strict";
(function () {
  const LANGS = ["th", "en", "zh"];
  const THAI = /[฀-๿]/;
  let lang = "th";
  try {
    const q = new URLSearchParams(location.search).get("lang");
    const saved = localStorage.getItem("rf_lang");
    lang = LANGS.includes(q) ? q : LANGS.includes(saved) ? saved : "th";
  } catch (_) { }

  /* ---------- messages built in code ---------- */
  const MSG = {
    "pk.ok_title": ["ตอนนี้ทุกอย่างโอเค", "Everything looks fine right now", "现在一切正常"],
    "pk.warn_title": ["มีเรื่องให้เตรียมนิดหน่อย", "A little something to prepare", "有点事需要准备一下"],
    "pk.crit_title": ["ต้องรีบไปดูเครื่องนะ!", "Please check the machine now!", "请马上去看看机器！"],
    "pk.ok_run": ["{names} เสียงปกติดี เดินต่อได้เลย", "{names}: sounds normal. Keep running.", "{names}：声音正常，可以继续运转。"],
    "pk.ok_idle": ["{names} หยุดอยู่ ไม่มีอะไรน่ากังวล", "{names}: stopped, nothing to worry about.", "{names}：已停机，没有异常。"],
    "pk.nodata": ["ยังไม่ได้ยินเสียงจากเครื่องเลย รอสักครู่นะ", "I can't hear the machines yet. Please wait a moment.", "还听不到机器的声音，请稍等。"],
    "pk.join": [" กับ ", " and ", "和"],
    "pk.and": [" และ ", " and ", "，也可能是"],
    "pk.todo_stop": ["{name}: ข้าวหลุดเยอะแล้ว ควรหยุดเครื่องแล้วไปดูตะแกรง", "{name}: lots of rice is slipping through. Stop it and check the screen.", "{name}：漏米很多了，请停机检查筛网。"],
    "pk.todo_soon": ["{name}: ข้าวเริ่มหลุดนิดหน่อย ยังเดินต่อได้ พอหยุดเครื่องได้ให้ไปดูตะแกรง", "{name}: a little rice is slipping through. You can keep running, but check the screen at the next stop.", "{name}：开始有少量漏米，可以继续运转，下次停机时请检查筛网。"],
    "pk.todo_sensor": ["{name}: ข้อมูลจากเครื่องดูแปลก ๆ ลองเช็คสายกับตัวเซนเซอร์ว่าหลวมไหม", "{name}: the readings look odd. Check whether the cable or sensor has come loose.", "{name}：数据看起来不对，请检查线缆和传感器是否松动。"],
    "pk.because": [" (น่าจะเพราะ{why})", " (probably because {why})", "（可能是因为{why}）"],
    "pk.cause_S4": ["ตะแกรงเริ่มสึกหรือมีรูเล็ก ๆ", "the screen is starting to wear or has small holes", "筛网开始磨损或有小孔"],
    "pk.cause_S5": ["ตะแกรงฉีกหรือหลุด", "the screen is torn or has come off", "筛网撕裂或脱落"],
    "pk.cause_S6": ["มีเสียงอื่นที่ไม่ใช่ข้าวหลุด เช่น เคาะท่อหรือมีของแปลกปลอม", "some other noise that isn't rice, like knocking on the pipe or a foreign object", "有不是漏米的其他声音，比如敲击管道或有异物"],
    "pk.cause_S7": ["สายหรือเซนเซอร์หลวม", "a loose cable or sensor", "线缆或传感器松动"],
    "pk.cause_day": ["ช่วงหนึ่งวันที่ผ่านมาข้าวหลุดสะสมอยู่บ้าง", "some rice has slipped through over the past day", "过去一天累计有一些漏米"],
    "pk.cause_hour": ["ช่วงเวลานี้ของวันเคยมีข้าวหลุดบ่อยกว่าปกติ", "this time of day has had more leaks than usual", "一天中这个时段以往漏米比平时多"],
    "pk.cause_wx": ["อากาศแบบนี้เคยทำให้ข้าวหลุดบ่อยกว่าปกติ", "weather like this has had more leaks than usual", "这样的天气以往漏米比平时多"],
    "pk.cause_hist": ["ประวัติเก่าบอกว่าเรื่องนี้เคยเกิดบ่อยกว่าปกติ", "past records show this happens more often than usual", "历史记录显示这种情况比平时更常发生"],
    "pk.step_run": ["ให้ {name} เดินรับงานแทนไปก่อน", "Let {name} take over the work for now.", "先让{name}接手运转。"],
    "pk.step_start": ["ถ้าจำเป็น เปิด {name} เป็นเครื่องสำรองไว้", "If needed, start {name} as the backup machine.", "如有需要，启动{name}作为备用机。"],
    "pk.step_prefer": ["ให้ {name} เดินเป็นหลัก แล้วลดงานของอีกเครื่องที่เสี่ยงกว่า", "Let {name} do most of the work and ease the load on the riskier machine.", "让{name}多承担，减轻风险更高那台的负荷。"],
    "pk.step_none": ["ตอนนี้ยังไม่มีเครื่องสำรองที่ปลอดภัยพอ ดูตามความเร่งด่วนของงานนะ", "There is no safe backup machine right now. Decide based on how urgent the job is.", "目前没有足够安全的备用机，请根据工作紧急程度决定。"],
    "pk.note": ["(ผมแค่ฟังเสียงแล้วเดานะ ไปดูของจริงให้ชัวร์อีกทีนะครับ)", "(I'm only guessing from the sound, so please check it in person.)", "（我只是根据声音猜测，请到现场确认。）"],
    "pk.alt_ok": ["ฟักทองยิ้ม", "Smiling pumpkin", "微笑的南瓜"],
    "pk.alt_warn": ["ฟักทองหน้าเรียบ", "Straight-faced pumpkin", "表情平静的南瓜"],
    "pk.alt_crit": ["ฟักทองตกใจ", "Startled pumpkin", "吓一跳的南瓜"],
    "confirm.reset": ["รีเซ็ตอายุตะแกรงของ {name} ? (ใช้เมื่อเปลี่ยนตะแกรงใหม่)", "Reset the screen age of {name}? (Use this after fitting a new screen.)", "重置{name}的筛网使用时长？（更换新筛网后使用）"],
    "chart.nodata": ["ยังไม่มีข้อมูลในช่วงนี้", "No data in this range yet", "此时间段暂无数据"],
    "chart.nodata_band": ["ยังไม่มีข้อมูล band", "No band data yet", "暂无频段数据"],
    "chart.avg": ["ค่าเฉลี่ย", "average", "平均值"],
  };

  function tt(key, vars) {
    const m = MSG[key];
    let s = m ? (m[LANGS.indexOf(lang)] || m[0]) : key;
    if (vars) s = s.replace(/\{(\w+)\}/g, (_, k) => (vars[k] == null ? "" : vars[k]));
    return s;
  }

  /* ---------- phrases for the DOM translator: [th, en, zh] ---------- */
  const PHRASES = window.I18N_PHRASES || [];
  const RULES = window.I18N_RULES || [];
  let byLen = [];
  let exact = new Map();
  const FRAG = new Set(["นาที", "วินาที", "ชั่วโมง", "ที่แล้ว", "ชม.", "เหตุผล:", "สมชาย"]);
  const cache = { en: new Map(), zh: new Map() };
  function rebuild() {
    byLen = PHRASES.filter(p => p[0].length >= 8 || FRAG.has(p[0])).sort((a, b) => b[0].length - a[0].length);
    exact = new Map(PHRASES.filter(p => p[0] === p[0].trim()).map(p => [p[0], p]));
    cache.en.clear(); cache.zh.clear();
  }

  const i0 = () => (lang === "en" ? 1 : 2);
  function tr(str) {
    if (lang === "th" || typeof str !== "string" || !THAI.test(str)) return str;
    const c = cache[lang];
    if (c.has(str)) return c.get(str);
    const i = lang === "en" ? 1 : 2;
    const ex = exact.get(str.trim());
    if (ex) { const o = str.replace(str.trim(), ex[i0()]); c.set(str, o); return o; }
    let out = str;
    for (const [re, fn] of RULES) out = out.replace(re, (...a) => fn(a, lang));
    if (THAI.test(out)) for (const p of byLen) { if (out.includes(p[0])) out = out.split(p[0]).join(p[i]); }
    out = out.replace(/ {2,}/g, " ");
    if (lang === "zh") out = out.replace(/(\d) (?=[\u4e00-\u9fff])/g, "$1");
    c.set(str, out);
    return out;
  }

  /* ---------- DOM translator ---------- */
  const ATTRS = ["title", "placeholder", "aria-label"];
  const textRec = new WeakMap();   // text node -> { th, out }
  const attrRec = new WeakMap();   // element -> { attr: {th,out} }
  let busy = false, obs = null, queued = false;

  const skipEl = el => !el || el.closest && el.closest("[data-no-i18n],script,style,textarea");

  function doText(n) {
    if (skipEl(n.parentElement)) return;
    const rec = textRec.get(n);
    let th;
    if (rec && n.data === rec.out) th = rec.th;
    else { th = n.data; if (!THAI.test(th) && !rec) return; }
    const out = tr(th);
    if (out !== n.data) n.data = out;
    textRec.set(n, { th, out });
  }
  function doAttrs(el) {
    if (skipEl(el)) return;
    let rec = attrRec.get(el);
    for (const a of ATTRS) {
      if (!el.hasAttribute || !el.hasAttribute(a)) continue;
      const cur = el.getAttribute(a);
      const r = rec && rec[a];
      let th;
      if (r && cur === r.out) th = r.th; else { th = cur; if (!THAI.test(th) && !r) continue; }
      const out = tr(th);
      if (out !== cur) el.setAttribute(a, out);
      (rec = rec || {})[a] = { th, out };
    }
    if (rec) attrRec.set(el, rec);
  }
  function sweep(root) {
    busy = true;
    try {
      const w = document.createTreeWalker(root, NodeFilter.SHOW_ELEMENT | NodeFilter.SHOW_TEXT);
      let n = root.nodeType === 3 ? root : w.currentNode;
      if (root.nodeType === 3) doText(root);
      else { if (root.nodeType === 1) doAttrs(root); while ((n = w.nextNode())) { n.nodeType === 3 ? doText(n) : doAttrs(n); } }
    } finally { busy = false; if (obs) obs.takeRecords(); }
  }
  function flush(recs) {
    if (busy) return;
    busy = true;
    try {
      for (const r of recs) {
        if (r.type === "characterData") doText(r.target);
        else if (r.type === "attributes") doAttrs(r.target);
        else for (const n of r.addedNodes) { if (n.nodeType === 3) doText(n); else if (n.nodeType === 1) { busy = false; sweep(n); busy = true; } }
      }
    } finally { busy = false; if (obs) obs.takeRecords(); }
  }
  function start() {
    rebuild();
    sweep(document.body);
    obs = new MutationObserver(flush);
    obs.observe(document.body, { subtree: true, childList: true, characterData: true, attributes: true, attributeFilter: ATTRS });
    document.documentElement.lang = lang;
    paintSwitch();
  }

  function paintSwitch() {
    document.querySelectorAll("[data-lang]").forEach(b => {
      const on = b.dataset.lang === lang;
      b.classList.toggle("on", on); b.setAttribute("aria-pressed", on ? "true" : "false");
    });
  }
  function set(l) {
    if (!LANGS.includes(l) || l === lang) return;
    lang = l;
    try { localStorage.setItem("rf_lang", l); } catch (_) { }
    document.documentElement.lang = l;
    paintSwitch();
    sweep(document.body);
    window.dispatchEvent(new CustomEvent("langchange", { detail: l }));
  }

  window.tt = tt;
  window.tr = tr;
  window.I18N = { get lang() { return lang; }, set, tt, tr, LANGS, addPhrases(list) { PHRASES.push(...list); rebuild(); sweep(document.body); } };
  window.addEventListener("DOMContentLoaded", () => {
    document.querySelectorAll("[data-lang]").forEach(b => b.addEventListener("click", () => set(b.dataset.lang)));
    start();
  });
})();
