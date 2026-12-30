/* Chat with the pumpkin advisor. Uses a LOCAL model through /api/chat (Ollama); if no model is reachable
   it answers from a small built-in rice FAQ so the feature never looks dead. Nothing is sent to the internet. */
"use strict";
(function () {
  const LI = () => ({ th: 0, en: 1, zh: 2 }[window.I18N.lang] || 0);
  const CT = {
    title: ["คุยกับฟักทอง", "Chat with Pumpkin", "和南瓜聊聊"],
    placeholder: ["ถามเรื่องข้าวสารหรือโรงสี…", "Ask about rice or the mill…", "问问大米或碾米厂的事…"],
    send: ["ส่ง", "Send", "发送"],
    close: ["ปิด", "Close", "关闭"],
    thinking: ["ฟักทองกำลังคิด…", "Pumpkin is thinking…", "南瓜正在想…"],
    mode_model: ["โมเดลโลคอล: {model}", "Local model: {model}", "本地模型：{model}"],
    mode_faq: ["ยังไม่ได้ต่อโมเดลโลคอล · ตอบแบบสำเร็จรูป", "No local model connected · ready-made answers", "未连接本地模型 · 使用预设回答"],
    mode_nomodel: ["ต่อ Ollama ได้แล้ว แต่ยังไม่มีโมเดล {model} · ตอบแบบสำเร็จรูป", "Ollama is running but model {model} is not installed · ready-made answers", "已连接 Ollama，但未安装模型 {model} · 使用预设回答"],
    tag_model: ["ตอบโดยโมเดลโลคอล", "answered by the local model", "由本地模型回答"],
    tag_faq: ["คำตอบสำเร็จรูป", "ready-made answer", "预设回答"],
    fail: ["ติดต่อโมเดลไม่ได้ ใช้คำตอบสำเร็จรูปแทน", "Couldn't reach the model, using a ready-made answer instead", "无法连接模型，改用预设回答"],
    hello: ["สวัสดีครับ ผมคือฟักทอง ถามเรื่องข้าวสาร โรงสี หรือสถานะเครื่องได้เลย", "Hi, I'm Pumpkin. Ask me about rice, the mill, or how the machines are doing.", "你好，我是南瓜。可以问我大米、碾米厂或机器状态。"],
    warn: ["โมเดลเล็กอาจตอบผิดได้ เรื่องเครื่องจริงให้ไปดูของจริงยืนยันนะ", "A small model can be wrong. Always check real machines in person.", "小模型可能出错，涉及真实机器请到现场确认。"],
    ask_why: ["ทำไมถึงแนะนำแบบนี้", "Why do you suggest this?", "为什么这样建议？"],
    chip1: ["ตอนนี้เครื่องเป็นยังไง", "How are the machines now?", "现在机器怎么样？"],
    chip2: ["ข้าวหักคืออะไร", "What is broken rice?", "什么是碎米？"],
    chip4: ["ข้อมูล 30 นาทีที่ผ่านมา", "Last 30 minutes", "最近 30 分钟"],
    chip3: ["ทำไมข้าวถึงหัก", "Why does rice break?", "为什么米会碎？"],
  };
  const ct = (k, v) => { let s = (CT[k] || [k])[LI()] || CT[k][0]; if (v) s = s.replace(/\{(\w+)\}/g, (_, x) => v[x] ?? ""); return s; };

  /* ---------- built-in rice FAQ (general knowledge, hedged) ---------- */
  const FAQ = [
    { kw: ["ทำไมข้าวหัก", "ทำไมข้าวถึงหัก", "หักเยอะ", "หักมาก", "แตกหัก", "ข้าวหักเพิ่ม", "why does rice break", "why is rice broken", "why break", "why so much broken", "为什么米会碎", "为什么碎米", "碎米多"],
      a: ["ข้าวหักเพิ่มได้หลายทาง เช่น ข้าวเปลือกร้าวก่อนสี (อย่างตากหรืออบแห้งเร็วเกินไป) เครื่องสึกหรือตั้งไม่ดี และขัดสีมากเกินไป ถ้าเครื่องเป็นต้นเหตุ มักเริ่มจากตะแกรงหรือชิ้นส่วนที่สึก",
        "Rice breaks more when the paddy is cracked before milling (for example dried too fast), when machines are worn or badly adjusted, or when it is over-milled. If a machine is the cause, it often starts with a worn screen or part.",
        "碎米增多有几个原因：稻谷在加工前就有裂纹（例如干燥过快）、机器磨损或调整不当、碾磨过度。如果是机器的原因，通常从磨损的筛网或部件开始。"] },
    { kw: ["ข้าวหัก", "ข้าวเต็มเมล็ด", "ต้นข้าว", "ปลายข้าว", "head rice", "broken rice", "broken", "整米", "碎米", "完整米"],
      a: ["ข้าวเต็มเมล็ดคือเมล็ดที่หลังสีแล้วยังยาวอย่างน้อย 3 ใน 4 ของเมล็ดเต็ม ที่สั้นกว่านั้นเรียกข้าวหัก ข้าวเต็มเมล็ดขายได้ราคาดีกว่าข้าวหักชัดเจน โรงสีเลยอยากให้ข้าวหักน้อยที่สุด",
        "Head rice is milled rice that keeps at least three quarters of its full length. Shorter pieces are broken rice. Head rice sells for clearly more than broken rice, so mills want as little broken rice as possible.",
        "整米是指碾磨后仍保持完整米粒至少四分之三长度的米，更短的碎粒就叫碎米。整米的售价明显高于碎米，所以碾米厂希望碎米越少越好。"] },
    { kw: ["ตะแกรง", "screen", "sieve", "筛网", "筛"],
      a: ["ตะแกรงในโรงสีใช้แยกของตามขนาด ถ้าฉีกหรือสึก ของที่ไม่ควรผ่านจะหลุดผ่านไป ระบบนี้เลยให้ผมคอยฟังเสียงสั่นของท่อ ถ้าตะแกรงมีปัญหา เสียงจะเปลี่ยนไป แล้วผมจะบอกให้ไปดู",
        "A screen in the mill separates material by size. If it is torn or worn, things that shouldn't pass get through. That's why I listen to the pipe's vibration: when the screen has a problem the sound changes, and I tell you to take a look.",
        "碾米厂的筛网按大小分离物料。如果撕裂或磨损，本不该通过的东西就会漏过去。所以我会听管道的振动声，筛网有问题时声音会变，我就会提醒你去看看。"] },
    { kw: ["ขั้นตอน", "สีข้าว", "แกลบ", "รำ", "ข้าวเปลือก", "ข้าวกล้อง", "steps", "process", "milling", "paddy", "husk", "bran", "工序", "稻谷", "糠", "谷壳", "糙米", "碾米"],
      a: ["ลำดับคร่าว ๆ: ข้าวเปลือก → กะเทาะเปลือก (ได้แกลบ) → ข้าวกล้อง → ขัดขาว (ได้รำ) → ข้าวสาร → คัดแยกข้าวเต็มเมล็ดออกจากข้าวหักและปลายข้าว",
        "Roughly: paddy → husking (gives husk) → brown rice → whitening (gives bran) → white rice → sorting whole grains from broken pieces.",
        "大致顺序：稻谷 → 脱壳（得到稻壳）→ 糙米 → 碾白（得到米糠）→ 白米 → 把整米与碎米分开。"] },
    { kw: ["ความชื้น", "เก็บข้าว", "moisture", "storage", "store", "水分", "含水", "储存", "储藏"],
      a: ["โดยทั่วไปข้าวเปลือกที่เก็บและสีมักอยู่ที่ความชื้นราว 14% สูงกว่านี้เสียง่าย ส่วนแห้งเกินไปเมล็ดจะร้าวง่ายและหักตอนสี (นี่เป็นค่าทั่วไป ไม่ใช่ค่าที่วัดจากโรงสีของคุณ)",
        "In general paddy is stored and milled at about 14% moisture. Wetter spoils faster; too dry and the grains crack and break during milling. (This is a general figure, not a measurement from your mill.)",
        "一般来说，稻谷的储存和加工水分在 14% 左右。再湿就容易变质，太干则米粒容易开裂，加工时变碎。（这是通用数值，不是你们碾米厂的实测值。）"] },
    { kw: ["แม่น", "เชื่อได้", "ทำงานยังไง", "ทำงานอย่างไร", "ฟังเสียง", "accurate", "accuracy", "how do you work", "how does it work", "how do you know", "准确", "原理", "怎么工作", "怎么知道"],
      a: ["ผมฟังเสียงสั่นของท่อ ถ้าข้าวหลุดผ่านตะแกรงมากผิดปกติ เสียงจะเปลี่ยนเป็นช่วง ๆ ตอนนี้ผลทดสอบเป็นแบบบนโต๊ะ ยังไม่ได้พิสูจน์ที่โรงสีจริง ผมจึงเป็นผู้ช่วยเตือนเท่านั้น ไม่ได้สั่งหยุดเครื่อง และควรไปดูของจริงยืนยันเสมอ",
        "I listen to the vibration of the pipe. When too much rice gets past the screen, the sound changes in bursts. So far the tests were on a bench, not proven in a real mill, so I'm only a warning helper. I never stop machines, and you should always check in person.",
        "我听管道的振动声。当过多的米漏过筛网时，声音会变得断断续续。目前的测试只是在台面上做的，还没有在真实碾米厂验证，所以我只是预警助手，不会停机，请务必到现场确认。"] },
    { kw: ["ทำไมถึงแนะนำ", "ทำไมแนะนำ", "why do you suggest", "why do you recommend", "为什么这样建议", "ตอนนี้", "สถานะ", "เป็นยังไง", "เครื่องปกติ", "เครื่อง a", "เครื่อง b", "status", "right now", "how are the machines", "how is the machine", "current", "状态", "现在", "目前", "机器怎么样"], status: true },
    { kw: ["สวัสดี", "หวัดดี", "hello", "hi", "hey", "你好", "您好"],
      a: ["สวัสดีครับ ถามเรื่องข้าวสาร โรงสี หรือสถานะเครื่องได้เลย", "Hello! Ask me about rice, the mill, or the machines.", "你好！可以问我大米、碾米厂或机器状态。"] },
    { kw: ["ขอบคุณ", "thanks", "thank you", "谢谢"],
      a: ["ยินดีครับ มีอะไรถามได้อีก", "You're welcome! Ask me anything else.", "不客气，还有问题尽管问。"] },
  ];
  const FALLBACK = ["ตอนนี้ผมตอบแบบสำเร็จรูปอยู่ เพราะยังไม่ได้ต่อโมเดลโลคอล ลองถามเรื่อง ข้าวหักคืออะไร, ทำไมข้าวถึงหัก, ขั้นตอนการสีข้าว, ตะแกรง, ความชื้น หรือ \"ตอนนี้เครื่องเป็นยังไง\"",
    "I'm answering from ready-made notes because no local model is connected. Try: what is broken rice, why does rice break, milling steps, screens, moisture, or \"how are the machines now?\"",
    "目前没有连接本地模型，我只能用预设内容回答。可以试试问：什么是碎米、为什么米会碎、碾米工序、筛网、水分，或“现在机器怎么样？”"];
  const hit = (q, k) => (/^[a-z ]+$/.test(k) ? new RegExp("\\b" + k.replace(/ /g, "\\s+") + "\\b", "i").test(q) : q.includes(k));
  function faqAnswer(text) {
    const q = text.toLowerCase();
    for (const e of FAQ) {
      if (!e.kw.some(k => hit(q, k))) continue;
      if (e.status) {
        if (!App.advice) return ["ตอนนี้ยังไม่เห็นข้อมูลจากเครื่อง รอสักครู่นะครับ", "I can't see the machines yet. Please wait a moment.", "现在还看不到机器的数据，请稍等。"][LI()];
        const s = pumpkinSays(App.advice);
        return [s.title, ...s.lines.filter(x => !x.startsWith("("))].join("\n");
      }
      return e.a[LI()];
    }
    return FALLBACK[LI()];
  }

  /* ---------- UI ---------- */
  const st = { open: false, msgs: [], busy: false, mode: "faq", model: "", log: [] };   // msgs = model history, log = what is drawn
  let fab, panel, logEl, input, sendBtn, modeEl, chipsEl, titleEl, closeBtn, warnEl;

  function bubble(role, text, tag) {
    const row = h("div", { class: `cm ${role}` });
    if (role === "bot") row.append(mascot("ok", 28));
    const body = h("div", { class: "cb" });
    String(text).split("\n").forEach(line => body.append(h("div", {}, line)));
    if (tag) body.append(h("div", { class: "ctag" }, tag));
    row.append(body);
    return row;
  }
  function draw() {
    logEl.replaceChildren(...st.log.map(m => bubble(m.role, m.text, m.tagKey ? ct(m.tagKey) + (m.reason ? " [" + m.reason + "]" : "") : "")));
    if (st.busy) { const b = bubble("bot", ct("thinking")); b.classList.add("typing"); logEl.append(b); }
    logEl.scrollTop = logEl.scrollHeight;
  }
  function chrome() {
    titleEl.textContent = ct("title");
    fab.querySelector(".fabt").textContent = ct("title");
    input.placeholder = ct("placeholder");
    sendBtn.textContent = ct("send");
    closeBtn.setAttribute("aria-label", ct("close"));
    warnEl.textContent = ct("warn");
    modeEl.textContent = st.mode === "model" ? ct("mode_model", { model: st.model }) : st.mode === "nomodel" ? ct("mode_nomodel", { model: st.model }) : ct("mode_faq");
    modeEl.className = "cmode " + (st.mode === "model" ? "on" : "");
    chipsEl.replaceChildren(...["chip1", "chip2", "chip3", "chip4"].map(k => h("button", { type: "button", class: "chip2", onclick: () => ask(ct(k)) }, ct(k))));
    for (const m of st.log) {                      // ready-made answers and the greeting follow the chosen language; model answers keep the language they were written in
      if (m.hello) m.text = ct("hello");
      else if (m.q) m.text = faqAnswer(m.q);
    }
    draw();
  }
  async function refreshMode() {
    try {
      const s = await api("/api/chat/status");
      st.model = s.model || "";
      st.mode = s.enabled && s.reachable && s.model_present !== false ? "model" : s.enabled && s.reachable ? "nomodel" : "faq";
    } catch (_) { st.mode = "faq"; }
    chrome();
  }
  async function ask(text) {
    text = String(text || "").trim().slice(0, 300);
    if (!text || st.busy) return;
    st.log.push({ role: "user", text });
    st.msgs.push({ role: "user", content: text });
    input.value = "";
    st.busy = true; draw();
    let answer, tagKey, reason = "", q = null;
    if (st.mode === "model") {
      try {
        const r = await post("/api/chat", { messages: st.msgs.slice(-8), lang: window.I18N.lang });
        answer = r.reply; tagKey = "tag_model";
      } catch (e) {   // one failure (timeout, busy) must not lock the chat into FAQ mode: try the model again next time
        q = text; answer = faqAnswer(text); tagKey = "fail";
        reason = e && e.message ? String(e.message).replace(/^model_unavailable:\s*/, "").slice(0, 90) : "";
      }
    } else { q = text; answer = faqAnswer(text); tagKey = "tag_faq"; }
    st.msgs.push({ role: "assistant", content: answer });
    st.log.push({ role: "bot", text: answer, tagKey, reason, q });
    st.busy = false; draw(); input.focus();
  }
  function setOpen(on) {
    st.open = on;
    panel.classList.toggle("hidden", !on);
    fab.classList.toggle("hidden", on);
    if (on) {
      if (!st.log.length) st.log.push({ role: "bot", text: ct("hello"), hello: true });
      chrome(); refreshMode(); setTimeout(() => input.focus(), 30);
    } else fab.focus();
  }
  function build() {
    fab = h("button", { type: "button", id: "chatFab", class: "chatfab", onclick: () => setOpen(true) }, mascot("ok", 34), h("span", { class: "fabt" }, ""));
    titleEl = h("b", {}); modeEl = h("small", { class: "cmode" });
    closeBtn = h("button", { type: "button", class: "cclose", onclick: () => setOpen(false) }, "×");
    logEl = h("div", { class: "clog", "aria-live": "polite" });
    chipsEl = h("div", { class: "cchips" });
    warnEl = h("div", { class: "cwarn" });
    input = h("input", { type: "text", maxlength: "300", autocomplete: "off" });
    sendBtn = h("button", { type: "submit", class: "btn primary" }, "");
    const form = h("form", { class: "cform", onsubmit: (e) => { e.preventDefault(); ask(input.value); } }, input, sendBtn);
    panel = h("section", { id: "chatPanel", class: "chatpanel hidden", role: "dialog", "aria-label": "Pumpkin chat" },
      h("header", {}, mascot("ok", 36), h("div", { class: "ch" }, titleEl, modeEl), closeBtn), logEl, chipsEl, form, warnEl);
    panel.addEventListener("keydown", e => { if (e.key === "Escape") setOpen(false); });
    for (const el of [fab, panel]) el.setAttribute("data-no-i18n", "");
    document.body.append(fab, panel);
    chrome();
  }
  window.addEventListener("DOMContentLoaded", build);
  window.addEventListener("langchange", () => { if (panel) chrome(); });
  window.PumpkinChat = { faqAnswer, open: (q) => { if (!panel) return; setOpen(true); if (q) ask(q); } };
  if (window.I18N && I18N.addPhrases) I18N.addPhrases([["💬 ถามฟักทอง", "💬 Ask Pumpkin", "💬 问南瓜"]]);
})();
