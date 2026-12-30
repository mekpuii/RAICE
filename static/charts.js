/* Tiny dependency-free canvas charts (no CDN needed — works offline). */
"use strict";

function setupCanvas(c) {
  const dpr = window.devicePixelRatio || 1;
  const w = c.clientWidth, hh = c.clientHeight;
  if (!w || !hh) return null;
  if (c.width !== Math.round(w * dpr) || c.height !== Math.round(hh * dpr)) {
    c.width = Math.round(w * dpr); c.height = Math.round(hh * dpr);
  }
  const g = c.getContext("2d");
  g.setTransform(dpr, 0, 0, dpr, 0, 0);
  g.clearRect(0, 0, w, hh);
  return { g, w, h: hh };
}

function niceMax(v) {
  if (!isFinite(v) || v <= 0) return 1;
  const p = Math.pow(10, Math.floor(Math.log10(v)));
  const f = v / p;
  const n = f <= 1 ? 1 : f <= 2 ? 2 : f <= 2.5 ? 2.5 : f <= 5 ? 5 : 10;
  return n * p;
}

/**
 * Line chart with optional state-colour background bands, threshold lines and hover read-out.
 * o = { pts:[[t,v],...], color, tMin, tMax, yMin, yMax, thresholds:[{v,color,label}],
 *       bands:[[t0,t1,color]], unit, digits }
 */
function lineChart(canvas, o) {
  canvas._opts = o;
  if (!canvas._wired) {
    canvas._wired = true;
    canvas.addEventListener("mousemove", (e) => {
      const r = canvas.getBoundingClientRect();
      canvas._hover = e.clientX - r.left;
      drawLine(canvas);
    });
    canvas.addEventListener("mouseleave", () => { canvas._hover = null; drawLine(canvas); });
  }
  drawLine(canvas);
}

function drawLine(canvas) {
  const o = canvas._opts;
  const ctx = setupCanvas(canvas);
  if (!ctx || !o) return;
  const { g, w, h: H } = ctx;
  const m = { l: 40, r: 10, t: 8, b: 20 };
  const pw = w - m.l - m.r, ph = H - m.t - m.b;
  const pts = (o.pts || []).filter(p => p[1] != null);
  let yMax = o.yMax;
  if (yMax == null) {
    yMax = niceMax(Math.max(...pts.map(p => p[1]), ...(o.thresholds || []).map(t => t.v), 1) * 1.08);
  }
  const yMin = o.yMin != null ? o.yMin : 0;
  const X = t => m.l + (t - o.tMin) / (o.tMax - o.tMin) * pw;
  const Y = v => m.t + ph - (Math.min(Math.max(v, yMin), yMax) - yMin) / (yMax - yMin) * ph;

  // state bands
  for (const [t0, t1, col] of o.bands || []) {
    const x0 = Math.max(m.l, X(t0)), x1 = Math.min(m.l + pw, X(t1));
    if (x1 > x0) { g.fillStyle = col + "26"; g.fillRect(x0, m.t, x1 - x0, ph); }
  }
  // grid + y labels
  g.strokeStyle = "#3a3633"; g.lineWidth = 1; g.fillStyle = "#a09a93"; g.font = "11px sans-serif";
  g.textAlign = "right"; g.textBaseline = "middle";
  for (let i = 0; i <= 4; i++) {
    const v = yMin + (yMax - yMin) * i / 4, y = Y(v);
    g.beginPath(); g.moveTo(m.l, y); g.lineTo(m.l + pw, y); g.stroke();
    g.fillText(v >= 100 ? v.toFixed(0) : v.toFixed(v < 10 ? 1 : 0), m.l - 5, y);
  }
  // x labels
  g.textAlign = "center"; g.textBaseline = "top";
  const span = o.tMax - o.tMin;
  const step = span <= 150 ? 30 : span <= 400 ? 60 : span <= 1000 ? 180 : span <= 4000 ? 600 : 3600;
  for (let t = Math.ceil(o.tMin / step) * step; t <= o.tMax; t += step) {
    const x = X(t);
    g.beginPath(); g.moveTo(x, m.t + ph); g.lineTo(x, m.t + ph + 3); g.stroke();
    const d = new Date(t * 1000);
    g.fillText(`${pad(d.getHours())}:${pad(d.getMinutes())}` + (span < 400 ? `:${pad(d.getSeconds())}` : ""), x, m.t + ph + 5);
  }
  // thresholds
  g.setLineDash([5, 4]);
  for (const th of o.thresholds || []) {
    const y = Y(th.v);
    g.strokeStyle = th.color; g.beginPath(); g.moveTo(m.l, y); g.lineTo(m.l + pw, y); g.stroke();
    g.fillStyle = th.color; g.textAlign = "left"; g.textBaseline = "bottom";
    g.fillText(tr(th.label || th.v), m.l + 4, y - 2);
  }
  g.setLineDash([]);
  // series
  if (pts.length) {
    g.beginPath();
    let first = true, prevT = null;
    for (const [t, v] of pts) {
      if (t < o.tMin) continue;
      const x = X(t), y = Y(v);
      if (first || (prevT != null && t - prevT > Math.max(8, span / 40))) g.moveTo(x, y); else g.lineTo(x, y);
      first = false; prevT = t;
    }
    g.strokeStyle = o.color || "#3fbf7f"; g.lineWidth = 1.8; g.stroke();
  } else {
    g.fillStyle = "#9a948d"; g.textAlign = "center"; g.textBaseline = "middle";
    g.fillText(tt("chart.nodata"), m.l + pw / 2, m.t + ph / 2);
  }
  // hover read-out
  if (canvas._hover != null && pts.length) {
    const hx = canvas._hover;
    if (hx >= m.l && hx <= m.l + pw) {
      const tt = o.tMin + (hx - m.l) / pw * span;
      let best = pts[0];
      for (const p of pts) if (Math.abs(p[0] - tt) < Math.abs(best[0] - tt)) best = p;
      const bx = X(best[0]), by = Y(best[1]);
      g.strokeStyle = "#ffffff55"; g.beginPath(); g.moveTo(bx, m.t); g.lineTo(bx, m.t + ph); g.stroke();
      g.fillStyle = o.color || "#3fbf7f"; g.beginPath(); g.arc(bx, by, 3.5, 0, 7); g.fill();
      const txt = `${fmtClock(best[0])}  ${best[1].toFixed(o.digits ?? 2)}${o.unit || ""}`;
      g.font = "12px sans-serif";
      const tw = g.measureText(txt).width + 12;
      const tx = Math.min(Math.max(bx - tw / 2, m.l), m.l + pw - tw);
      g.fillStyle = "#0b1713ee"; g.fillRect(tx, m.t + 2, tw, 20);
      g.strokeStyle = "#55504b"; g.strokeRect(tx, m.t + 2, tw, 20);
      g.fillStyle = "#efebe6"; g.textAlign = "left"; g.textBaseline = "middle";
      g.fillText(tr(txt), tx + 6, m.t + 12);
    }
  }
}

/** Mini sparkline for the machine cards. */
function sparkline(canvas, pts, o = {}) {
  const ctx = setupCanvas(canvas);
  if (!ctx) return;
  const { g, w, h: H } = ctx;
  const m = 4;
  const vals = pts.filter(p => p[1] != null);
  const yMax = o.yMax || niceMax(Math.max(...vals.map(p => p[1]), ...(o.thresholds || []).map(t => t.v), 1) * 1.05);
  const Y = v => H - m - Math.min(v, yMax) / yMax * (H - 2 * m);
  const X = t => (t - o.tMin) / (o.tMax - o.tMin) * w;
  for (const th of o.thresholds || []) {
    g.setLineDash([4, 3]); g.strokeStyle = th.color; g.beginPath();
    g.moveTo(0, Y(th.v)); g.lineTo(w, Y(th.v)); g.stroke();
  }
  g.setLineDash([]);
  if (!vals.length) return;
  g.beginPath();
  vals.forEach(([t, v], i) => { const x = X(t), y = Y(v); i ? g.lineTo(x, y) : g.moveTo(x, y); });
  g.strokeStyle = o.color || "#3fbf7f"; g.lineWidth = 1.6; g.stroke();
  g.lineTo(X(vals[vals.length - 1][0]), H); g.lineTo(X(vals[0][0]), H); g.closePath();
  g.fillStyle = (o.color || "#3fbf7f") + "22"; g.fill();
}

/** State timeline bar. segs = [[t0, t1|null, state]], colours = {S0:{color}} */
function timelineBar(canvas, segs, tMin, tMax, states) {
  canvas._tl = { segs, tMin, tMax, states };
  if (!canvas._wired) {
    canvas._wired = true;
    canvas.addEventListener("mousemove", (e) => {
      canvas._hover = e.clientX - canvas.getBoundingClientRect().left; drawTimeline(canvas);
    });
    canvas.addEventListener("mouseleave", () => { canvas._hover = null; drawTimeline(canvas); });
  }
  drawTimeline(canvas);
}
function drawTimeline(canvas) {
  const o = canvas._tl;
  const ctx = setupCanvas(canvas);
  if (!ctx || !o) return;
  const { g, w, h: H } = ctx;
  const bh = H - 16, now = o.tMax;
  g.fillStyle = "#1d1b19"; g.fillRect(0, 0, w, bh);
  const X = t => (t - o.tMin) / (o.tMax - o.tMin) * w;
  let hoverInfo = null;
  for (const [t0, t1, st] of o.segs) {
    const e = t1 == null ? now : t1;
    const x0 = Math.max(0, X(t0)), x1 = Math.min(w, X(e));
    if (x1 <= x0) continue;
    g.fillStyle = (o.states[st] || {}).color || "#555";
    g.fillRect(x0, 0, Math.max(1, x1 - x0), bh);
    if (canvas._hover != null && canvas._hover >= x0 && canvas._hover <= x1) hoverInfo = { st, t0, e };
    if (x1 - x0 > 46) {
      g.fillStyle = st === "S4" ? "#222" : "#fff"; g.font = "11px sans-serif";
      g.textBaseline = "middle"; g.textAlign = "left";
      g.fillText(`${st} ${(o.states[st] || {}).code || ""}`.slice(0, Math.floor((x1 - x0) / 7)), x0 + 5, bh / 2);
    }
  }
  g.fillStyle = "#a09a93"; g.font = "10.5px sans-serif"; g.textBaseline = "top";
  g.textAlign = "left"; g.fillText(fmtClock(o.tMin), 0, bh + 2);
  g.textAlign = "right"; g.fillText(fmtClock(o.tMax), w, bh + 2);
  if (hoverInfo) {
    const txt = `${hoverInfo.st} ${(o.states[hoverInfo.st] || {}).name || ""} · ${fmtDur(hoverInfo.e - hoverInfo.t0)}`;
    g.font = "12px sans-serif";
    const tw = g.measureText(txt).width + 12;
    const tx = Math.min(Math.max(canvas._hover - tw / 2, 0), w - tw);
    g.fillStyle = "#0b1713f0"; g.fillRect(tx, 2, tw, 20);
    g.strokeStyle = "#f28500"; g.strokeRect(tx, 2, tw, 20);
    g.fillStyle = "#fff"; g.textAlign = "left"; g.textBaseline = "middle"; g.fillText(tr(txt), tx + 6, 12);
  }
}

/** 24 bars: leak share by hour of day. solid = enough data and clearly above average; outline = not enough data. */
function hourBars(canvas, hours, baseline, minSamples) {
  const ctx = setupCanvas(canvas);
  if (!ctx) return;
  const { g, w, h: H } = ctx;
  const m = { l: 36, r: 8, t: 8, b: 20 }, pw = w - m.l - m.r, ph = H - m.t - m.b;
  const rates = hours.map(x => x.rate || 0);
  const mx = Math.max(0.01, ...rates, (baseline || 0) * 1.2);
  g.fillStyle = "#a09a93"; g.font = "11px sans-serif"; g.textAlign = "right"; g.textBaseline = "middle";
  [0, .5, 1].forEach(f => { const y = m.t + ph - ph * f; g.strokeStyle = "#3a3633"; g.beginPath(); g.moveTo(m.l, y); g.lineTo(m.l + pw, y); g.stroke(); g.fillText((mx * f * 100).toFixed(mx < .1 ? 1 : 0) + "%", m.l - 4, y); });
  const bw = pw / 24;
  hours.forEach((x, i) => {
    const bh = ph * ((x.rate || 0) / mx), bx = m.l + i * bw + bw * .15, by = m.t + ph - bh;
    if (x.n === 0) { g.strokeStyle = "#55504b"; g.setLineDash([2, 3]); g.strokeRect(bx, m.t + ph - 3, bw * .7, 3); g.setLineDash([]); }
    else if (x.significant) { g.fillStyle = "#f28500"; g.fillRect(bx, by, bw * .7, Math.max(2, bh)); }
    else if (x.enough) { g.fillStyle = "#8d867f"; g.fillRect(bx, by, bw * .7, Math.max(1, bh)); }
    else { g.strokeStyle = "#8d867f"; g.strokeRect(bx, by, bw * .7, Math.max(2, bh)); }
    if (i % 3 === 0) { g.fillStyle = "#a09a93"; g.textAlign = "center"; g.textBaseline = "top"; g.fillText(String(i).padStart(2, "0"), bx + bw * .35, m.t + ph + 4); }
  });
  if (baseline) {
    const y = m.t + ph - ph * (baseline / mx);
    g.setLineDash([5, 4]); g.strokeStyle = "#f5b400"; g.beginPath(); g.moveTo(m.l, y); g.lineTo(m.l + pw, y); g.stroke(); g.setLineDash([]);
    g.fillStyle = "#f5b400"; g.textAlign = "left"; g.textBaseline = "bottom"; g.fillText(tt("chart.avg"), m.l + 4, y - 2);
  }
}

/** 4 vertical bars for band energy (0-1, 1-2, 2-3, 3-4 kHz). */
function bandBars(canvas, band) {
  const ctx = setupCanvas(canvas);
  if (!ctx) return;
  const { g, w, h: H } = ctx;
  const labels = ["0–1 kHz", "1–2 kHz", "2–3 kHz", "3–4 kHz"];
  const cols = ["#4a78b5", "#2e8b57", "#f5b400", "#c0392b"];
  const m = { t: 10, b: 22, l: 20, r: 20 };
  if (!band || !band.length) {
    g.fillStyle = "#9a948d"; g.textAlign = "center"; g.textBaseline = "middle";
    g.fillText(tt("chart.nodata_band"), w / 2, H / 2); return;
  }
  const mx = Math.max(...band, 0.01), bw = (w - m.l - m.r) / band.length;
  band.forEach((v, i) => {
    const bh = (H - m.t - m.b) * (v / mx), x = m.l + i * bw + bw * 0.18;
    g.fillStyle = cols[i % 4]; g.fillRect(x, H - m.b - bh, bw * 0.64, bh);
    g.fillStyle = "#efebe6"; g.font = "12px sans-serif"; g.textAlign = "center"; g.textBaseline = "bottom";
    g.fillText((v * 100).toFixed(0) + "%", x + bw * 0.32, H - m.b - bh - 2);
    g.fillStyle = "#a09a93"; g.textBaseline = "top";
    g.fillText(tr(labels[i] || ""), x + bw * 0.32, H - m.b + 4);
  });
}
