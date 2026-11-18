/* Small SVG chart helpers: line, horizontal bar, stacked bar, columns.
   Thin marks, recessive grid, hover tooltips, no dual axes. */
(function () {
  const NS = "http://www.w3.org/2000/svg";
  const tip = () => document.getElementById("tooltip");

  function el(tag, attrs, parent) {
    const n = document.createElementNS(NS, tag);
    for (const k in attrs) n.setAttribute(k, attrs[k]);
    if (parent) parent.appendChild(n);
    return n;
  }
  function showTip(evt, html) {
    const t = tip();
    t.innerHTML = html;
    t.style.display = "block";
    const x = Math.min(evt.clientX + 14, window.innerWidth - t.offsetWidth - 8);
    const y = Math.min(evt.clientY + 14, window.innerHeight - t.offsetHeight - 8);
    t.style.left = x + "px";
    t.style.top = y + "px";
  }
  function hideTip() { tip().style.display = "none"; }
  function niceMax(v) {
    if (v <= 0) return 1;
    const p = Math.pow(10, Math.floor(Math.log10(v)));
    for (const m of [1, 1.2, 1.5, 2, 2.5, 3, 4, 5, 6, 8, 10]) if (m * p >= v) return m * p;
    return 10 * p;
  }
  function ticks(max, n = 4) { const out = []; for (let i = 0; i <= n; i++) out.push((max * i) / n); return out; }
  function fmt(v, unit) {
    if (v == null) return "–";
    const s = Math.abs(v) >= 100 ? Math.round(v).toLocaleString() : (+v.toFixed(1)).toLocaleString();
    return unit ? s + " " + unit : s;
  }
  function legend(container, items) {
    const lg = document.createElement("div");
    lg.className = "legend";
    lg.innerHTML = items.map(i => `<span><i class="${i.line ? "line" : ""}" style="background:${i.color}"></i>${i.name}</span>`).join("");
    container.appendChild(lg);
  }

  /* Line chart. opts: labels[], series[{name,values,color}], unit, ref{value,label}, height, xTick(i)->label|null, yMax */
  function line(container, opts) {
    container.innerHTML = "";
    container.classList.add("chart");
    if (opts.series.length > 1) legend(container, opts.series.map(s => ({ name: s.name, color: s.color, line: true })));
    const W = Math.max(320, container.clientWidth || 640), H = opts.height || 220, m = { l: 44, r: 78, t: 10, b: 26 };
    const svg = el("svg", { viewBox: `0 0 ${W} ${H}`, role: "img", "aria-label": opts.title || "line chart" }, container);
    const n = opts.labels.length;
    const all = opts.series.flatMap(s => s.values).filter(v => v != null);
    const yMax = opts.yMax || niceMax(Math.max(...all, opts.ref ? opts.ref.value : 0) * 1.08);
    const x = i => m.l + (n === 1 ? 0 : (i * (W - m.l - m.r)) / (n - 1));
    const y = v => H - m.b - (v / yMax) * (H - m.t - m.b);
    ticks(yMax).forEach((tv, i) => {
      el("line", { x1: m.l, x2: W - m.r, y1: y(tv), y2: y(tv), class: i === 0 ? "baseline" : "gridline" }, svg);
      el("text", { x: m.l - 6, y: y(tv) + 4, "text-anchor": "end" }, svg).textContent = fmt(tv) + (i === 4 && opts.unit ? " " + opts.unit : "");
    });
    opts.labels.forEach((lab, i) => {
      const t = opts.xTick ? opts.xTick(i, lab) : lab;
      if (t != null) el("text", { x: x(i), y: H - 8, "text-anchor": "middle" }, svg).textContent = t;
    });
    // shaded spans (e.g. the selected comparison weeks), behind everything
    (opts.spans || []).forEach((sp, si) => {
      const half = n > 1 ? (W - m.l - m.r) / (n - 1) / 2 : 0;
      const x0 = Math.max(m.l, x(sp.from) - half), x1 = Math.min(W - m.r, x(sp.to) + half);
      const r = el("rect", { x: x0, y: m.t, width: Math.max(x1 - x0, 1), height: H - m.t - m.b, fill: sp.fill || "var(--surface-2)" }, svg);
      svg.insertBefore(r, svg.firstChild);
      el("text", { x: x0 + 3, y: m.t + 10 + si * 12, class: "label-ink", style: "font-size:10px" }, svg).textContent = sp.label || "";  // stagger so labels never overlap
    });
    // normal-range band
    if (opts.band) {
      let top = "", bot = "";
      opts.band.hi.forEach((v, i) => { if (v != null && opts.band.lo[i] != null) top += (top ? "L" : "M") + x(i).toFixed(1) + "," + y(v).toFixed(1); });
      for (let i = opts.band.lo.length - 1; i >= 0; i--) { const v = opts.band.lo[i]; if (v != null && opts.band.hi[i] != null) bot += "L" + x(i).toFixed(1) + "," + y(v).toFixed(1); }
      if (top) el("path", { d: top + bot + "Z", fill: opts.band.color, "fill-opacity": 0.14, stroke: "none" }, svg);
    }
    // event markers
    (opts.events || []).forEach((ev, k) => {
      el("line", { x1: x(ev.i), x2: x(ev.i), y1: m.t, y2: H - m.b, class: "ref" }, svg);
      const nearRight = x(ev.i) > W - m.r - 120;
      el("text", { x: x(ev.i) + (nearRight ? -4 : 4), y: m.t + 10 + (k % 3) * 12, "text-anchor": nearRight ? "end" : "start",
        class: "label-ink", style: "font-size:10px" }, svg).textContent = ev.label;
    });
    if (opts.ref) {
      el("line", { x1: m.l, x2: W - m.r, y1: y(opts.ref.value), y2: y(opts.ref.value), class: "ref" }, svg);
      el("text", { x: m.l + 4, y: y(opts.ref.value) - 5, class: "ref-label" }, svg).textContent = opts.ref.label;
    }
    const endLabels = [];
    opts.series.forEach(s => {
      let d = "";
      s.values.forEach((v, i) => { if (v != null) d += (d ? "L" : "M") + x(i).toFixed(1) + "," + y(v).toFixed(1); });
      el("path", { d, fill: "none", stroke: s.color, "stroke-width": 2, "stroke-linejoin": "round", "stroke-linecap": "round" }, svg);
      // direct label at the last point (series count is small)
      const li = s.values.map((v, i) => (v == null ? -1 : i)).filter(i => i >= 0).pop();
      if (li != null && li >= 0 && opts.series.length <= 4 && opts.directLabels !== false) {
        endLabels.push({ x: x(li) + 6, y: y(s.values[li]) + 4, text: s.name });
      }
    });
    endLabels.sort((a, b) => a.y - b.y);
    for (let i = 1; i < endLabels.length; i++) endLabels[i].y = Math.max(endLabels[i].y, endLabels[i - 1].y + 12);
    endLabels.forEach(l => { el("text", { x: l.x, y: l.y, class: "label-ink" }, svg).textContent = l.text; });
    // crosshair + tooltip
    const cross = el("line", { y1: m.t, y2: H - m.b, class: "cross", visibility: "hidden" }, svg);
    const dots = opts.series.map(s => el("circle", { r: 4, fill: s.color, stroke: "var(--surface)", "stroke-width": 2, visibility: "hidden" }, svg));
    const hit = el("rect", { x: m.l, y: m.t, width: W - m.l - m.r, height: H - m.t - m.b, fill: "transparent" }, svg);
    hit.addEventListener("pointermove", evt => {
      const r = svg.getBoundingClientRect();
      const px = ((evt.clientX - r.left) / r.width) * W;
      const i = Math.max(0, Math.min(n - 1, Math.round(((px - m.l) / (W - m.l - m.r)) * (n - 1))));
      cross.setAttribute("x1", x(i)); cross.setAttribute("x2", x(i)); cross.setAttribute("visibility", "visible");
      opts.series.forEach((s, k) => {
        const v = s.values[i];
        if (v == null) { dots[k].setAttribute("visibility", "hidden"); return; }
        dots[k].setAttribute("cx", x(i)); dots[k].setAttribute("cy", y(v)); dots[k].setAttribute("visibility", "visible");
      });
      showTip(evt, `<b>${opts.tipLabel ? opts.tipLabel(i) : opts.labels[i]}</b>` +
        opts.series.map(s => `<div class="row"><span><i style="display:inline-block;width:8px;height:8px;border-radius:50%;background:${s.color};margin-right:5px"></i>${s.name}</span><span>${fmt(s.values[i], opts.unit)}</span></div>`).join(""));
    });
    hit.addEventListener("pointerleave", () => {
      hideTip(); cross.setAttribute("visibility", "hidden"); dots.forEach(d => d.setAttribute("visibility", "hidden"));
    });
  }

  /* Horizontal bars. rows[{label, value, note}] */
  function barH(container, rows, opts = {}) {
    container.innerHTML = "";
    container.classList.add("chart");
    const W = Math.max(280, container.clientWidth || 640), rowH = 30, m = { l: opts.labelWidth || 230, r: 70, t: 4, b: 4 };
    const H = m.t + m.b + rows.length * rowH;
    const svg = el("svg", { viewBox: `0 0 ${W} ${H}`, role: "img", "aria-label": opts.title || "bar chart" }, container);
    const max = niceMax(Math.max(...rows.map(r => r.value || 0)));
    const x = v => (v / max) * (W - m.l - m.r);
    el("line", { x1: m.l, x2: m.l, y1: m.t, y2: H - m.b, class: "baseline" }, svg);
    rows.forEach((r, i) => {
      const yy = m.t + i * rowH;
      el("text", { x: m.l - 8, y: yy + rowH / 2 + 4, "text-anchor": "end", class: "label-ink" }, svg).textContent = r.label;
      const w = Math.max(x(r.value || 0), 0);
      // bar anchored at baseline: square at the axis, 4px rounded at the data end
      const h = 14, y0 = yy + (rowH - h) / 2, rad = Math.min(4, w);
      const d = `M${m.l},${y0} h${w - rad} a${rad},${rad} 0 0 1 ${rad},${rad} v${h - 2 * rad} a${rad},${rad} 0 0 1 -${rad},${rad} h-${w - rad} z`;
      const bar = el("path", { d: w > 0 ? d : `M${m.l},${y0}h0`, fill: opts.color || "var(--s1)", class: "mark" }, svg);
      el("text", { x: m.l + w + 6, y: yy + rowH / 2 + 4, class: "label-ink" }, svg).textContent = r.valueLabel || fmt(r.value, opts.unit);
      const hit = el("rect", { x: 0, y: yy, width: W, height: rowH, fill: "transparent" }, svg);
      hit.addEventListener("pointermove", evt => { bar.classList.add("hover"); showTip(evt, `<b>${r.label}</b>${r.valueLabel || fmt(r.value, opts.unit)}${r.note ? "<br><span class='muted'>" + r.note + "</span>" : ""}`); });
      hit.addEventListener("pointerleave", () => { bar.classList.remove("hover"); hideTip(); });
    });
  }

  /* Stacked horizontal bars. rows[{label, parts[]}], keys[], colors[] */
  function stackedH(container, rows, keys, colors, opts = {}) {
    container.innerHTML = "";
    container.classList.add("chart");
    legend(container, keys.map((k, i) => ({ name: k, color: colors[i] })));
    const W = Math.max(320, container.clientWidth || 640), rowH = 38, m = { l: 110, r: 60, t: 4, b: 22 };
    const H = m.t + m.b + rows.length * rowH;
    const svg = el("svg", { viewBox: `0 0 ${W} ${H}`, role: "img", "aria-label": opts.title || "stacked bar chart" }, container);
    const max = niceMax(Math.max(...rows.map(r => r.parts.reduce((a, b) => a + (b || 0), 0))));
    const x = v => (v / max) * (W - m.l - m.r);
    ticks(max).forEach((tv, i) => {
      el("line", { x1: m.l + x(tv), x2: m.l + x(tv), y1: m.t, y2: H - m.b, class: i === 0 ? "baseline" : "gridline" }, svg);
      el("text", { x: m.l + x(tv), y: H - 6, "text-anchor": "middle" }, svg).textContent = fmt(tv) + (i === 4 && opts.unit ? " " + opts.unit : "");
    });
    rows.forEach((r, i) => {
      const yy = m.t + i * rowH, h = 18, y0 = yy + (rowH - h) / 2;
      el("text", { x: m.l - 8, y: yy + rowH / 2 + 4, "text-anchor": "end", class: "label-ink" }, svg).textContent = r.label;
      let acc = 0;
      const total = r.parts.reduce((a, b) => a + (b || 0), 0);
      r.parts.forEach((v, k) => {
        if (!v) return;
        const x0 = m.l + x(acc), w = Math.max(x(v) - 2, 0.5); // 2px surface gap between segments
        const seg = el("rect", { x: x0, y: y0, width: w, height: h, fill: colors[k], class: "mark", rx: k === r.parts.length - 1 ? 3 : 0 }, svg);
        seg.addEventListener("pointermove", evt => showTip(evt, `<b>${r.label} · ${keys[k]}</b>${fmt(v, "s")} (median)`));
        seg.addEventListener("pointerleave", hideTip);
        acc += v;
      });
      el("text", { x: m.l + x(total) + 6, y: yy + rowH / 2 + 4, class: "label-ink" }, svg).textContent = fmt(total, "s");
    });
  }

  /* Vertical columns. labels[], values[] */
  function columns(container, labels, values, opts = {}) {
    container.innerHTML = "";
    container.classList.add("chart");
    const W = Math.max(320, container.clientWidth || 640), H = opts.height || 160, m = { l: 44, r: 70, t: 10, b: 26 };
    const svg = el("svg", { viewBox: `0 0 ${W} ${H}`, role: "img", "aria-label": opts.title || "column chart" }, container);
    const max = niceMax(Math.max(...values));
    const n = values.length, bw = (W - m.l - m.r) / n;
    const y = v => H - m.b - (v / max) * (H - m.t - m.b);
    ticks(max, 2).forEach((tv, i) => {
      el("line", { x1: m.l, x2: W - m.r, y1: y(tv), y2: y(tv), class: i === 0 ? "baseline" : "gridline" }, svg);
      el("text", { x: m.l - 6, y: y(tv) + 4, "text-anchor": "end" }, svg).textContent = fmt(tv);
    });
    values.forEach((v, i) => {
      const x0 = m.l + i * bw + 1, w = bw - 2, top = y(v), h = H - m.b - top, rad = Math.min(4, w / 2, h);
      const d = `M${x0},${H - m.b} v${-(h - rad)} a${rad},${rad} 0 0 1 ${rad},-${rad} h${w - 2 * rad} a${rad},${rad} 0 0 1 ${rad},${rad} v${h - rad} z`;
      const bar = el("path", { d, fill: opts.color || "var(--s1)", class: "mark" }, svg);
      if (opts.xTick) { const t = opts.xTick(i, labels[i]); if (t != null) el("text", { x: x0 + w / 2, y: H - 8, "text-anchor": "middle" }, svg).textContent = t; }
      const hit = el("rect", { x: x0, y: m.t, width: w, height: H - m.t - m.b, fill: "transparent" }, svg);
      hit.addEventListener("pointermove", evt => { bar.classList.add("hover"); showTip(evt, `<b>${opts.tipLabel ? opts.tipLabel(i) : labels[i]}</b>${fmt(v, opts.unit)}`); });
      hit.addEventListener("pointerleave", () => { bar.classList.remove("hover"); hideTip(); });
    });
  }

  window.Charts = { line, barH, stackedH, columns, fmt };
})();
