/* Clinician Experience Analytics - prototype app. Reads window.DATA (built by build_site.py). */
(function () {
  const D = window.DATA;
  const M = D.meta;
  const C = window.Charts;
  const $ = sel => document.querySelector(sel);
  const css = name => getComputedStyle(document.documentElement).getPropertyValue(name).trim();
  const esc = s => String(s).replace(/[&<>"]/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
  const money = v => "$" + Math.round(v).toLocaleString();
  const causeById = Object.fromEntries(D.causes.map(c => [c.id, c]));
  const NW = D.weeks.length, LAST = NW - 1;
  const SEG = D.segments;

  const SHORT = {
    format: "Account format", wan_riverside: "Slow site WAN", client_2203: "Old Citrix client", drift: "Profile drift",
    offnet: "Off-network", win11: "Win 11 GPO", profile: "Large profile", roaming: "Mixed devices", shiftload: "Shift-change load",
  };
  const shortName = id => SHORT[id] || (causeById[id] ? causeById[id].title : id);
  // How each role's peer group reads in the clinician discussion document
  const PEERS = { "RN": "other nurses", "Physician/APP": "other physicians and advanced practice providers",
    "Other clinical": "colleagues in similar clinical roles" };
  const IN_YOUR_CONTROL = {
    offnet: "When you can, connect from hospital Wi-Fi or a wired workstation. Home and phone-hotspot connections add delay we cannot remove.",
    roaming: "Try to stay on one type of device during a shift (desktop or tap-in thin client). Switching types starts a new session instead of picking up where you left off.",
    profile: "Your sign-in profile has grown very large. IT will tidy it up with you; it should not change anything you see.",
  };

  // ================= WEEKS AND PERIODS =================
  const wkDate = i => new Date(D.weeks[i] + "T12:00");
  const dShort = d => d.toLocaleDateString(undefined, { day: "numeric", month: "short" });
  const wkLabel = i => dShort(wkDate(i));                                    // "2 Nov"
  const wkRange = i => `${dShort(wkDate(i))} – ${dShort(new Date(wkDate(i).getTime() + 6 * 864e5))}`;
  const periodLabel = idxs => idxs.length === 1 ? `week of ${wkRange(idxs[0])}` :
    `${dShort(wkDate(idxs[0]))} – ${dShort(new Date(wkDate(idxs[idxs.length - 1]).getTime() + 6 * 864e5))} (${idxs.length} weeks)`;
  const range = (a, b) => { const r = []; for (let i = Math.max(0, a); i <= Math.min(LAST, b); i++) r.push(i); return r; };
  const weekOfDate = ds => D.weeks.findIndex((w, i) => ds >= w && (i === LAST || ds < D.weeks[i + 1]));

  const P = { mode: "baseline", change: weekOfDate("2026-11-02"), a: LAST, b: LAST - 1 };
  try { const saved = JSON.parse(localStorage.getItem("cea-period") || "null"); if (saved) Object.assign(P, saved); } catch (e) {}

  function periods() {
    const B = M.baseline_weeks;
    if (P.mode === "recent2") return { cur: [LAST], cmp: [LAST - 1], curName: "this week", cmpName: "last week" };
    if (P.mode === "beforeafter") {
      const k = Math.max(1, P.change);
      return { cur: range(k, k + B - 1), cmp: range(k - B, k - 1), curName: "after", cmpName: "before" };
    }
    if (P.mode === "custom") return { cur: [P.a], cmp: [P.b], curName: "week A", cmpName: "week B" };
    return { cur: [LAST], cmp: range(LAST - B, LAST - 1), curName: "this week", cmpName: `${B}-week baseline` };
  }

  // A period of several weeks = median of the weekly values (sums for counts).
  const median = arr => { const a = arr.filter(v => v != null).sort((x, y) => x - y); if (!a.length) return null;
    const h = Math.floor(a.length / 2); return a.length % 2 ? a[h] : (a[h - 1] + a[h]) / 2; };
  const round1 = v => (v == null ? null : Math.round(v * 10) / 10);
  function combine(weeks, idxs) {
    const ws = idxs.map(i => weeks[i]).filter(Boolean);
    if (!ws.length) return null;
    const out = { n: ws.reduce((a, w) => a + w.n, 0), rcn: ws.reduce((a, w) => a + w.rcn, 0) };
    for (const k of ["med", "p90", "win", "rc", "rcw", "eue", "score", "users"]) out[k] = round1(median(ws.map(w => w[k])));
    out.users = Math.round(out.users);
    return out;
  }
  const seg = (key, idxs) => (SEG[key] ? combine(SEG[key].weeks, idxs) : null);
  const roi = idxs => { const ws = idxs.map(i => D.roi_weeks[i]); const k = f => median(ws.map(w => w[f]));
    return { hours: k("hours"), dollars: k("dollars"), fte: k("fte"), min_shift: k("min_shift") }; };
  const gradeOf = x => (x >= 90 ? "A" : x >= 80 ? "B" : x >= 70 ? "C" : x >= 60 ? "D" : "F");

  // ================= SMALL UI HELPERS =================
  function delta(d, unit, goodWhenDown = true, digits = 1, vs = "") {
    if (d == null || isNaN(d)) return "";
    if (Math.abs(d) < 0.05) return `<span class="delta flat">no change ${vs}</span>`;
    const good = goodWhenDown ? d < 0 : d > 0;
    return `<span class="delta ${good ? "good" : "bad"}">${d > 0 ? "▲" : "▼"} ${Math.abs(d).toFixed(digits)}${unit} ${vs}</span>`;
  }
  const diff = (a, b) => (a == null || b == null ? null : a - b);
  const signed = (v, unit = " s") => (v == null ? "–" : (v > 0 ? "+" : "") + v.toFixed(1) + unit);
  function tile(label, value, sub, extra = "") {
    return `<div class="card tile"><div class="label">${label}</div><div class="value">${value}</div>${extra}<div class="sub">${sub}</div></div>`;
  }
  function statusChip(st) {
    const map = { "Escalated": ["var(--critical)", "!"], "In progress": ["var(--warning)", "◐"], "Quote requested": ["var(--serious)", "…"],
      "Not started": ["var(--axis)", "○"], "Done": ["var(--good)", "✓"] };
    const [col, ic] = map[st] || ["var(--axis)", "○"];
    return `<span class="status"><span class="dot" style="background:${col}"></span>${ic} ${st}</span>`;
  }
  const icons = {
    up: `<svg class="icon" viewBox="0 0 18 18"><circle cx="9" cy="9" r="8" fill="var(--critical)"/><path d="M9 13V5M5.5 8.5 9 5l3.5 3.5" stroke="#fff" stroke-width="1.8" fill="none"/></svg>`,
    down: `<svg class="icon" viewBox="0 0 18 18"><circle cx="9" cy="9" r="8" fill="var(--good)"/><path d="M9 5v8M5.5 9.5 9 13l3.5-3.5" stroke="#fff" stroke-width="1.8" fill="none"/></svg>`,
    alert: `<svg class="icon" viewBox="0 0 18 18"><path d="M9 1.5 17 16H1z" fill="var(--critical)"/><path d="M9 6.5v4.5M9 13h.01" stroke="#fff" stroke-width="1.8"/></svg>`,
    trend: `<svg class="icon" viewBox="0 0 18 18"><circle cx="9" cy="9" r="8" fill="var(--serious)"/><path d="M4.5 12 8 8.5l2 2 3.5-4M11 6.5h2.5V9" stroke="#fff" stroke-width="1.6" fill="none"/></svg>`,
    ok: `<svg class="icon" viewBox="0 0 18 18"><circle cx="9" cy="9" r="8" fill="var(--axis)"/><path d="M5.5 9.2 8 11.5l4.5-5" stroke="#fff" stroke-width="1.8" fill="none"/></svg>`,
  };
  const head = (title, sub) => `<div class="page-head"><h1>${title}</h1><p class="muted">${sub}</p></div>`;
  const recentPill = `<span class="pill">Based on the most recent ${M.recent_weeks} weeks: ${M.recent_label}</span>`;
  const monthTick = (i) => { const d = wkDate(i), p = i > 0 ? wkDate(i - 1) : null;
    return !p || p.getMonth() !== d.getMonth() ? d.toLocaleDateString(undefined, { month: "short" }) : null; };

  // ================= COMPARISON SELECTOR (top bar) =================
  function renderSelector() {
    const opt = (v, t, sel) => `<option value="${v}" ${sel ? "selected" : ""}>${t}</option>`;
    const weekOpts = sel => D.weeks.map((_, i) => opt(i, wkRange(i), i === sel)).reverse().join("");
    const changeOpts = D.weeks.map((_, i) => { const ev = D.change_log.find(e => weekOfDate(e.date) === i);
      return opt(i, wkLabel(i) + (ev ? " — " + ev.label : ""), i === P.change); }).slice(1).reverse().join("");
    let extra = "";
    if (P.mode === "beforeafter") extra = `<label class="small">Change made week of <select id="pChange">${changeOpts}</select></label>`;
    if (P.mode === "custom") extra = `<label class="small">Week A <select id="pA">${weekOpts(P.a)}</select></label><label class="small">vs week B <select id="pB">${weekOpts(P.b)}</select></label>`;
    const p = periods();
    $("#selector").innerHTML = `<label class="small">Compare <select id="pMode">
        ${opt("baseline", `This week vs ${M.baseline_weeks}-week baseline`, P.mode === "baseline")}
        ${opt("recent2", "Compare most recent 2 weeks", P.mode === "recent2")}
        ${opt("beforeafter", "Before vs after a change", P.mode === "beforeafter")}
        ${opt("custom", "Pick any two weeks", P.mode === "custom")}</select></label>${extra}
      <span class="small muted">${periodLabel(p.cur)} vs ${periodLabel(p.cmp)}</span>`;
    const save = () => { try { localStorage.setItem("cea-period", JSON.stringify(P)); } catch (e) {} renderSelector(); route(true); };
    $("#pMode").onchange = e => { P.mode = e.target.value; save(); };
    if ($("#pChange")) $("#pChange").onchange = e => { P.change = +e.target.value; save(); };
    if ($("#pA")) $("#pA").onchange = e => { P.a = +e.target.value; save(); };
    if ($("#pB")) $("#pB").onchange = e => { P.b = +e.target.value; save(); };
  }

  // ================= "WHAT CHANGED" =================
  function computeChanges(p) {
    const out = [];
    for (const [key, sg] of Object.entries(SEG)) {
      if (key === "all" || sg.kind === "Server") continue;
      const a = combine(sg.weeks, p.cmp), b = combine(sg.weeks, p.cur);
      if (!a || !b || a.n < M.min_logons || b.n < M.min_logons) continue;
      const dl = b.med - a.med, de = b.eue - a.eue;
      out.push({ key, kind: sg.kind, name: sg.name, a, b, dl, de,
        flagged: Math.abs(dl) >= M.min_change_logon || Math.abs(de) >= M.min_change_eue });
    }
    return out;
  }
  function changesList() {
    const p = periods(), ch = computeChanges(p), items = [];
    D.incidents.filter(i => p.cur.includes(i.week)).forEach(i => items.push(
      `<li>${icons.alert}<div><b>${M.ehr_vendor} back-end slowdown, ${i.start}–${i.end}.</b>
       Server response peaked at ${i.peak_ms.toLocaleString()} ms (typical ${i.typical_ms} ms). ${i.users} clinicians affected;
       experience score fell from ${i.eue_usual} to ${i.eue_during}. Citrix logon time was normal (${i.logon_during} s vs ${i.logon_usual} s),
       so <b>only the vendor feed explains this</b>. <a href="#fixes">Escalated to vendor</a>.</div></li>`));
    ch.filter(c => c.flagged).sort((x, y) => Math.abs(y.dl) - Math.abs(x.dl)).forEach(c => {
      let note = "";
      if (c.name === "Moved to Windows 11") {
        const st = ch.find(x => x.name === "Stayed on Windows 10");
        if (st && !st.flagged) note = " Windows 10 users on the same VDI were unchanged, so the move is the likely cause (group-policy phase). In-session experience improved.";
      }
      const ev = D.change_log.find(e => e.site === c.name && p.cur.includes(weekOfDate(e.date)) || (e.site === c.name && P.mode === "beforeafter" && weekOfDate(e.date) === P.change));
      if (ev) note = ` Matches the change log: <b>${esc(ev.label)}</b> (${dShort(new Date(ev.date + "T12:00"))}).`;
      items.push(`<li>${c.dl > 0 ? icons.up : icons.down}<div><b>${esc(c.kind)}: ${esc(c.name)}</b> — median logon ${c.a.med} s → ${c.b.med} s
        (${signed(c.dl)}). Experience score ${c.a.eue} → ${c.b.eue}.${note}</div></li>`);
    });
    const span = Math.abs(D.drift.slope_per_week) * NW;
    if (span >= M.min_change_logon) items.push(`<li>${icons.trend}<div><b>Slow trend: profile load rising ${D.drift.slope_per_week > 0 ? "+" : ""}${D.drift.slope_per_week} s per week</b>
      for ${NW} weeks (about ${span.toFixed(1)} s in total). Too gradual to show up in any weekly comparison. <a href="#trends">See Trends</a>.</div></li>`);
    const quiet = ch.filter(c => !c.flagged).length;
    items.push(`<li>${icons.ok}<div class="muted">No change of ${M.min_change_logon} s or ${M.min_change_eue} score points in the other ${quiet} segments checked (sites, environments, account formats, Citrix client versions, VDI groups). Segments with fewer than ${M.min_logons.toLocaleString()} logons in a period are not judged (too noisy).</div></li>`);
    return `<div class="card changes"><h2>What changed: ${periodLabel(p.cur)} vs ${p.cmpName === "4-week baseline" ? "the " + p.cmpName : periodLabel(p.cmp)}</h2><ul>${items.join("")}</ul></div>`;
  }

  // ================= PAGES =================
  const pages = {};

  pages.overview = () => {
    const p = periods(), a = seg("all", p.cmp), b = seg("all", p.cur), ra = roi(p.cmp), rb = roi(p.cur);
    const vs = `vs ${p.cmpName}`;
    const top = D.causes.slice(0, 5);
    const excludedRows = D.excluded.filter(e => !e.reason.startsWith("Network latency")).reduce((s, e) => s + e.rows, 0);
    const envKeys = Object.keys(SEG).filter(k => k.startsWith("env:"));
    $("#page").innerHTML = head("Overview", `${M.system} · ${periodLabel(p.cur)} · for CIO, CFO, CNO · <a href="#plain">Read this week in plain English →</a>`) + changesList() + `
      <div class="grid kpis">
        ${tile("Experience Score", `${b.score}<span class="grade ${gradeOf(b.score)}">${gradeOf(b.score)}</span>`, "average of EUE, logons and reconnects within target", delta(diff(b.score, a.score), " pts", false, 1, vs))}
        ${tile("System median logon", `${b.med}<small> s</small>`, "typical clinician", delta(diff(b.med, a.med), " s", true, 1, vs))}
        ${tile("P90 logon", `${b.p90}<small> s</small>`, "worst-off 10% wait at least this", delta(diff(b.p90, a.p90), " s", true, 1, vs))}
        ${tile(`Logons within ${M.logon_target} s`, `${b.win}<small>%</small>`, `target ${M.logon_target} s`, delta(diff(b.win, a.win), " pts", false, 1, vs))}
        ${tile("Median reconnect", `${b.rc}<small> s</small>`, `${b.rcw}% within ${M.reconnect_target} s`, delta(diff(b.rc, a.rc), " s", true, 1, vs))}
        ${tile("Clinician time lost", `${Math.round(rb.hours)}<small> h/week</small>`, `${money(rb.dollars)} · ${rb.fte.toFixed(1)} FTE · ${rb.min_shift.toFixed(1)} min per clinician-shift`, delta(diff(rb.hours, ra.hours), " h", true, 0, vs))}
      </div>
      <div class="grid g2">
        <div class="card"><h2>${NW}-week trend</h2><p class="small muted">System median and P90 logon by week. Shaded: the two periods being compared. <a href="#trends">More trends</a></p><div id="miniTrend"></div></div>
        <div class="card"><h2>Environment scorecards</h2>
          <div class="table-wrap"><table><thead><tr><th>Environment</th><th class="num">Users</th><th class="num">Env. median</th><th class="num">Change</th><th class="num">P90</th><th class="num">Within ${M.logon_target} s</th><th class="num">Score</th></tr></thead><tbody>
          ${envKeys.map(k => { const e = seg(k, p.cur), o = seg(k, p.cmp), name = SEG[k].name; return `<tr><td>${esc(D.env_desc[name])}<br><span class="muted small">${D.env_hosting[name]}</span></td><td class="num">${e.users.toLocaleString()}</td><td class="num">${e.med} s</td><td class="num">${signed(diff(e.med, o.med))}</td><td class="num">${e.p90} s</td><td class="num">${e.win}%</td><td class="num">${e.score}<span class="grade ${gradeOf(e.score)}" style="width:22px;height:22px;font-size:12px">${gradeOf(e.score)}</span></td></tr>`; }).join("")}
          </tbody></table></div>
          <p class="note">System score is the user-weighted average of environment scores. ${D.empty_envs.length ? `Configured but unused: ${D.empty_envs.join(", ")} (no sessions).` : ""}</p>
        </div>
      </div>
      <div class="card"><h2>Decisions and top fixes</h2> ${recentPill}
        <div class="table-wrap" style="margin-top:8px"><table><thead><tr><th>Cause</th><th class="num">Clinicians</th><th class="num">Est. time / week</th><th>Owner</th><th>Due</th><th>Status</th></tr></thead><tbody>
        ${top.map(c => `<tr><td>${esc(c.title)}</td><td class="num">${c.clinicians ? c.clinicians.toLocaleString() : "all"}</td><td class="num">${hoursText(c)}</td><td>${esc(c.owner)}</td><td>${c.due}</td><td>${statusChip(c.status)}</td></tr>`).join("")}
        </tbody></table></div>
        ${completedTable()}
        <p class="note">Annualised cost of time above target: <b>${money(rb.dollars * 52)}</b> at an assumed ${money(M.cost_per_hour)}/hour loaded clinician cost
        (clinicians = RN, physician/APP, other clinical; role from an assumed roster). ${excludedRows.toLocaleString()} records excluded as measurement errors over ${NW} weeks — <a href="#quality">details</a>.</p>
      </div>
      <div class="card"><h2>What this data cannot see</h2>
        <p class="small">Delays inside the EHR after sign-in (typing lag, chart load) are not measured by Citrix monitoring; the ${M.ehr_vendor} feed shown here is
        <b>simulated</b> to illustrate what a vendor API could add. Department, role and help-desk tickets are not in the monitoring data.
        Badge-tap and single-sign-on time before the Citrix logon starts is not included.</p></div>`;
    trendChart($("#miniTrend"), { spans: true, height: 200 });
  };

  const hoursText = c => (c.hours_per_week == null ? "not timed" : c.hours_per_week < 1 ? "< 1 h" : c.hours_per_week + " h");
  function completedTable() {
    if (!D.completed.length) return "";
    return `<h3 style="margin-top:14px">Completed actions: did they work?</h3><div class="table-wrap"><table><thead><tr><th>Action</th><th>Done</th><th>Owner</th>
      <th class="num">Median logon, 8 weeks before → after</th><th class="num">Within ${M.logon_target} s</th><th class="num">Speed (Mbps)</th><th>Status</th></tr></thead><tbody>
      ${D.completed.map(c => `<tr><td>${esc(c.action)}</td><td>${c.date}</td><td>${esc(c.owner)}</td><td class="num">${c.before} s → ${c.after} s (${signed(c.after - c.before)})</td>
      <td class="num">${c.within_before}% → ${c.within_after}%</td><td class="num">${c.speed_before} → ${c.speed_after}</td><td>${statusChip("Done")}</td></tr>`).join("")}</tbody></table></div>`;
  }

  // ---------- reusable weekly trend chart ----------
  function trendChart(el, o = {}) {
    const p = periods();
    const spans = o.spans ? [{ from: p.cmp[0], to: p.cmp[p.cmp.length - 1], label: p.cmpName, fill: "var(--surface-2)" }, { from: p.cur[0], to: p.cur[p.cur.length - 1], label: p.curName, fill: "var(--grid)" }] : [];
    C.line(el, {
      labels: D.weeks, height: o.height || 240,
      series: [{ name: "Median", values: SEG.all.weeks.map(w => w && w.med), color: css("--s1") },
               { name: "P90", values: SEG.all.weeks.map(w => w && w.p90), color: css("--s2") }],
      unit: "s", ref: { value: M.logon_target, label: `${M.logon_target} s target` }, spans,
      events: o.events ? eventMarks() : [], band: o.band ? bandFor(SEG.all.weeks.map(w => w && w.med), css("--s1")) : null,
      xTick: monthTick, tipLabel: i => "Week of " + wkRange(i),
    });
  }
  const eventMarks = (filterSite) => D.change_log.filter(e => filterSite === undefined || !e.site || e.site === filterSite || filterSite === "*")
    .map(e => ({ i: weekOfDate(e.date), label: e.label }))
    .concat(D.incidents.map(i => ({ i: i.week, label: "EHR incident" })));
  // Normal range = lowest to highest of the previous 8 weekly values
  function bandFor(values, color, k = 8) {
    const lo = values.map((_, i) => (i < k ? null : Math.min(...values.slice(i - k, i).filter(v => v != null))));
    const hi = values.map((_, i) => (i < k ? null : Math.max(...values.slice(i - k, i).filter(v => v != null))));
    return { lo, hi, color };
  }

  // ---------- Plain English summaries ----------
  let audience = "cnio";
  try { audience = localStorage.getItem("cea-audience") || "cnio"; } catch (e) {}
  const N = D.narratives, F = D.facts;
  const PAGE_NAMES = { overview: "Overview", trends: "Trends", fixes: "Fix list", clinicians: "Clinicians", it: "IT detail", live: "Live", quality: "Data quality", methods: "Methods" };
  const fmtFact = v => (typeof v === "number" ? (Math.abs(v) >= 100 ? Math.round(v).toLocaleString() : (+v.toFixed(2)).toString()) : v);
  // [[text|key]] or [[text|key|claimed]] -> underlined link to the page that shows the number
  const renderText = s => esc(s).replace(/\[\[([^|\]]+)\|([^|\]]+)(?:\|([^\]]+))?\]\]/g, (_, txt, key) => {
    const f = F[key]; if (!f) return txt;
    return `<a class="fact" href="#${f.page}" data-tip="${esc(f.label)}: <b>${esc(String(fmtFact(f.value)))}</b><br><span class='muted'>Checked against the data · shown on ${PAGE_NAMES[f.page] || f.page}</span>">${txt}</a>`;
  });
  const plainText = s => s.replace(/\[\[([^|\]]+)\|[^\]]+\]\]/g, "$1");
  pages.plain = () => {
    const a = N.audiences.find(x => x.id === audience) || N.audiences[0];
    const isDefault = P.mode === "baseline";
    const body = a.sections.map(sec => (sec.h ? `<h2>${esc(sec.h)}</h2>` : "") +
      (sec.p || []).map(x => `<p>${renderText(x)}</p>`).join("") +
      (sec.ul ? `<ul>${sec.ul.map(x => `<li>${renderText(x)}</li>`).join("")}</ul>` : "") +
      (sec.ol ? `<ol>${sec.ol.map(x => `<li>${renderText(x)}</li>`).join("")}</ol>` : "")).join("");
    $("#page").innerHTML = head("In plain English", `This week's numbers, explained for each audience. Week of ${wkRange(LAST)} compared with the ${N.written_for.comparison}.`) + `
      <div class="filters" role="tablist">${N.audiences.map(x => `<button type="button" class="${x.id === a.id ? "primary" : ""}" data-aud="${x.id}" role="tab" aria-selected="${x.id === a.id}">${esc(x.label)}</button>`).join("")}
        <span class="spacer"></span><button type="button" id="copyBtn">Copy text</button></div>
      ${isDefault ? "" : `<div class="card changes" style="margin-bottom:12px"><p class="small" style="margin:0">This summary was written for <b>week of ${wkRange(LAST)} vs the 4-week baseline</b>. Your Compare setting is different, so the other pages now show different numbers from this text.</p></div>`}
      <div class="grid g-plain">
        <article class="card plain"><h1>${esc(a.title)}</h1>${body}</article>
        <aside class="card small"><h3>How this was written</h3>
          <p>${esc(N.author)}</p>
          <p><span class="fact-sample">Underlined numbers</span> are checked against the data every time the site is built; the build stops if any is wrong. Hover to see the source, click to go to the page that shows it.</p>
          <p>Python computes every number. The text only puts them into words.</p>
          <h3 style="margin-top:12px">Review</h3><p>${statusChip("Not started").replace("Not started", "Not yet reviewed")}</p>
          <p class="muted">In the product, a named reviewer would approve each summary before it is sent.</p></aside>
      </div>`;
    document.querySelectorAll("[data-aud]").forEach(b => b.onclick = () => { audience = b.dataset.aud; try { localStorage.setItem("cea-audience", audience); } catch (e) {} pages.plain(); });
    $("#copyBtn").onclick = () => {
      const txt = a.title + "\n\n" + a.sections.map(sec => (sec.h ? sec.h + "\n" : "") + (sec.p || []).map(plainText).join("\n") +
        (sec.ul || sec.ol || []).map((x, i) => (sec.ol ? `${i + 1}. ` : "• ") + plainText(x)).join("\n")).join("\n\n");
      try { navigator.clipboard.writeText(txt).then(() => { $("#copyBtn").textContent = "Copied"; }); } catch (e) { $("#copyBtn").textContent = "Copy failed"; }
    };
    document.querySelectorAll(".fact").forEach(el => {
      el.addEventListener("pointermove", ev => { const t = $("#tooltip"); t.innerHTML = el.dataset.tip; t.style.display = "block";
        t.style.left = Math.min(ev.clientX + 14, innerWidth - t.offsetWidth - 8) + "px"; t.style.top = Math.min(ev.clientY + 14, innerHeight - t.offsetHeight - 8) + "px"; });
      el.addEventListener("pointerleave", () => { $("#tooltip").style.display = "none"; });
      el.addEventListener("focus", () => { const t = $("#tooltip"), r = el.getBoundingClientRect(); t.innerHTML = el.dataset.tip; t.style.display = "block"; t.style.left = r.left + "px"; t.style.top = (r.bottom + 6) + "px"; });
      el.addEventListener("blur", () => { $("#tooltip").style.display = "none"; });
    });
  };

  // ---------- Trends ----------
  pages.trends = () => {
    const sp = D.system_phase_weeks, names = ["Brokering", "VM start", "Profile load", "Group policy", "Logon scripts", "Desktop ready"];
    const first = names.map((_, k) => median(sp.slice(0, 4).map(w => w[k]))), last = names.map((_, k) => median(sp.slice(-4).map(w => w[k])));
    const slope = k => { const ys = sp.map(w => w[k]), n = ys.length, mx = (n - 1) / 2, my = ys.reduce((a, b) => a + b, 0) / n;
      let num = 0, den = 0; ys.forEach((y, i) => { num += (i - mx) * (y - my); den += (i - mx) ** 2; }); return num / den; };
    const siteKeys = ["Main Campus", "North Hospital", "Riverside Clinic", "Westfield Outpatient"];
    $("#page").innerHTML = head("Trends", `${NW} weeks, ${M.period}. Week-to-week comparisons catch sudden changes; this page catches slow drift and shows whether fixes held.`) + `
      <div class="card"><h2>Logon time by week</h2><p class="small muted">Shaded band: the normal range (lowest to highest weekly median of the previous 8 weeks). A week outside the band is worth a look. Dashed lines: change log and vendor-feed incidents.</p><div id="tLogon"></div></div>
      <div class="grid g2">
        <div class="card"><h2>Logons within ${M.logon_target} s</h2><div id="tWithin"></div></div>
        <div class="card"><h2>Experience Score</h2><div id="tScore"></div></div>
      </div>
      <div class="card"><h2>Slow drift: which logon phase is growing?</h2>
        <p class="small muted">Median seconds per phase, first 4 weeks vs most recent 4 weeks, and the average change per week (straight-line fit over ${NW} weeks).</p>
        <div class="table-wrap"><table><thead><tr><th>Phase</th><th class="num">First 4 weeks</th><th class="num">Most recent 4 weeks</th><th class="num">Change</th><th class="num">Per week</th></tr></thead><tbody>
        ${names.map((n, k) => { const s = slope(k), flag = Math.abs(s * NW) >= M.min_change_logon;
          return `<tr><td>${flag ? "<b>" + n + "</b> " + statusChip("Escalated").replace("Escalated", "Drifting") : n}</td><td class="num">${first[k].toFixed(1)} s</td><td class="num">${last[k].toFixed(1)} s</td><td class="num">${signed(last[k] - first[k])}</td><td class="num">${(s >= 0 ? "+" : "") + s.toFixed(2)} s</td></tr>`; }).join("")}
        </tbody></table></div>
        <p class="note">No single week moves enough to be flagged, but six months adds up. This is now the largest item on the <a href="#fixes">fix list</a>.</p></div>
      <div class="grid g2">
        <div class="card"><h2>Median logon by site (on network)</h2><p class="small muted">Westfield's WAN upgrade in August brought it in line with the main sites. Riverside has not been fixed.</p><div id="tSites"></div></div>
        <div class="card"><h2>Median logon by environment</h2><div id="tEnvs"></div></div>
      </div>
      <div class="card"><h2>${M.ehr_vendor} server response, daily peak (simulated feed)</h2><p class="small muted">Highest 5-minute average each day. Two incidents above 2× typical.</p><div id="tFeed"></div></div>
      <p class="small muted">The weekly numbers behind these charts are in <code>output/data/weekly_summary.csv</code>.</p>`;
    trendChart($("#tLogon"), { events: true, band: true, height: 260 });
    C.line($("#tWithin"), { labels: D.weeks, series: [{ name: `% within ${M.logon_target} s`, values: SEG.all.weeks.map(w => w.win), color: css("--s1") }],
      unit: "%", yMax: 100, xTick: monthTick, tipLabel: i => "Week of " + wkRange(i), directLabels: false, band: bandFor(SEG.all.weeks.map(w => w.win), css("--s1")) });
    C.line($("#tScore"), { labels: D.weeks, series: [{ name: "Score", values: SEG.all.weeks.map(w => w.score), color: css("--s1") }],
      yMax: 100, ref: { value: 70, label: "C / D boundary" }, xTick: monthTick, tipLabel: i => "Week of " + wkRange(i), directLabels: false });
    C.line($("#tSites"), { labels: D.weeks, series: siteKeys.map((k, i) => ({ name: k.split(" ")[0], values: SEG["loc:" + k].weeks.map(w => w && w.med), color: css(["--s1", "--s2", "--s3", "--s4"][i]) })),
      unit: "s", xTick: monthTick, tipLabel: i => "Week of " + wkRange(i), events: D.change_log.filter(e => e.site).map(e => ({ i: weekOfDate(e.date), label: e.label })) });
    const envKeys = Object.keys(SEG).filter(k => k.startsWith("env:"));
    C.line($("#tEnvs"), { labels: D.weeks, series: envKeys.map((k, i) => ({ name: SEG[k].name, values: SEG[k].weeks.map(w => w && w.med), color: css(["--s1", "--s2", "--s3"][i]) })),
      unit: "s", xTick: monthTick, tipLabel: i => "Week of " + wkRange(i), events: [{ i: weekOfDate("2026-11-02"), label: "Win 11" }] });
    C.line($("#tFeed"), { labels: D.feed_daily.map(f => f.d), series: [{ name: "Daily peak", values: D.feed_daily.map(f => f.ms), color: css("--s1") }],
      unit: "ms", ref: { value: D.incidents.length ? D.incidents[0].typical_ms * 2 : 700, label: "2× typical" }, directLabels: false,
      xTick: (i, l) => (l.endsWith("-01") ? new Date(l + "T12:00").toLocaleDateString(undefined, { month: "short" }) : null), tipLabel: i => D.feed_daily[i].d });
  };

  pages.fixes = () => {
    const timed = D.causes.filter(c => c.hours_per_week != null);
    $("#page").innerHTML = head("Fix list", "Why clinicians wait, what would fix it, who owns it. For IT leadership and the Citrix team.") + recentPill + `
      <div class="card" style="margin-top:12px"><h2>Estimated clinician time recoverable per week, by cause</h2>
        <p class="small muted">(median of affected sessions − median of comparison sessions) × affected clinician sessions ÷ weeks. Causes overlap, so do not add the bars together.</p>
        <div id="causeChart"></div></div>
      <div class="card"><h2>Open causes</h2><div class="table-wrap"><table>
        <thead><tr><th>Cause</th><th>Evidence</th><th class="num">Clinicians</th><th class="num">Affected / comparison median</th><th class="num">Time / week</th><th>Fix</th><th>Owner</th><th>Due</th><th>Status</th></tr></thead><tbody>
        ${D.causes.map(c => `<tr><td><b>${esc(c.title)}</b><br><span class="chip">${esc(c.category)}</span></td>
          <td class="small">${esc(c.evidence)}</td><td class="num">${c.clinicians ? c.clinicians.toLocaleString() : "all"}</td>
          <td class="num">${c.affected_median} / ${c.comparison_median} ${c.metric === "eue_score" ? "EUE" : "s"}<br><span class="muted small">${c.metric.replace("_s", "").replace(/_/g, " ")}</span></td>
          <td class="num">${hoursText(c)}${c.dollars_per_week ? `<br><span class="muted small">${money(c.dollars_per_week)}</span>` : ""}</td>
          <td class="small">${esc(c.fix)}</td><td class="small">${esc(c.owner)}</td><td class="small">${c.due}</td><td>${statusChip(c.status)}</td></tr>`).join("")}
      </tbody></table></div>
      <p class="note">Owners, due dates and statuses are examples. Profile drift compares the most recent 4 weeks with the first 4 weeks of the 26-week history.</p></div>
      <div class="card">${completedTable()}<p class="note">Each completed action is checked against the data: 8 weeks before vs 8 weeks after, same site.</p></div>`;
    C.barH($("#causeChart"), timed.map(c => ({ label: shortName(c.id), value: c.hours_per_week,
      valueLabel: c.hours_per_week < 1 ? "< 1 h" : c.hours_per_week + " h", note: c.title })), { unit: "h", labelWidth: 150 });
  };

  // ---------- Clinicians ----------
  const cState = { poorOnly: true, role: "", site: "", q: "", sel: null };
  pages.clinicians = () => {
    const roles = [...new Set(D.clinicians.map(u => u.role))].sort();
    const sites = [...new Set(D.clinicians.map(u => u.site))].sort();
    const nPoor = D.clinicians.filter(u => u.poor).length;
    $("#page").innerHTML = head("Clinicians", `Report cards for clinical informaticists. "Struggling" = personal median logon over ${M.poor_logon} s or average experience score under ${M.poor_eue}. ${nPoor} of ${D.clinicians.length.toLocaleString()} clinicians.`) + recentPill + `
      <div class="filters" style="margin-top:12px">
        <label><input type="checkbox" id="fPoor" ${cState.poorOnly ? "checked" : ""}> Struggling only</label>
        <label>Role <select id="fRole"><option value="">All</option>${roles.map(r => `<option ${r === cState.role ? "selected" : ""}>${r}</option>`).join("")}</select></label>
        <label>Home site <select id="fSite"><option value="">All</option>${sites.map(r => `<option ${r === cState.site ? "selected" : ""}>${r}</option>`).join("")}</select></label>
        <input type="search" id="fQ" placeholder="Search user ID" value="${esc(cState.q)}">
        <span class="muted small" id="fCount"></span>
      </div>
      <div class="split"><div class="card"><div class="table-wrap"><table>
        <thead><tr><th>User (synthetic)</th><th>Role · home site</th><th class="num">Median</th><th class="num">P90</th><th class="num">EUE</th><th class="num">Min lost / shift</th><th>Likely causes</th></tr></thead>
        <tbody id="cBody"></tbody></table></div></div>
        <div class="card doc" id="doc"></div></div>`;
    const render = () => {
      const q = cState.q.toLowerCase();
      const rows = D.clinicians.filter(u => (!cState.poorOnly || u.poor) && (!cState.role || u.role === cState.role)
        && (!cState.site || u.site === cState.site) && (!q || u.id.toLowerCase().includes(q)));
      $("#fCount").textContent = `${rows.length.toLocaleString()} shown${rows.length > 200 ? " (first 200)" : ""}`;
      $("#cBody").innerHTML = rows.slice(0, 200).map(u => `<tr class="clickable ${u.id === cState.sel ? "selected" : ""}" data-id="${esc(u.id)}">
        <td>${esc(u.id)}</td><td>${u.role}<br><span class="muted small">${u.site}</span></td><td class="num">${u.median} s</td><td class="num">${u.p90} s</td><td class="num">${u.eue}</td><td class="num">${u.min_day}</td>
        <td>${u.causes.length ? u.causes.map(c => `<span class="chip">${shortName(c)}</span>`).join("") : `<span class="muted small">none identified</span>`}</td></tr>`).join("");
      if (!cState.sel && rows.length) cState.sel = rows[0].id;
      showDoc(D.clinicians.find(u => u.id === cState.sel));
    };
    $("#fPoor").onchange = e => { cState.poorOnly = e.target.checked; render(); };
    $("#fRole").onchange = e => { cState.role = e.target.value; render(); };
    $("#fSite").onchange = e => { cState.site = e.target.value; render(); };
    $("#fQ").oninput = e => { cState.q = e.target.value; render(); };
    $("#cBody").onclick = e => { const tr = e.target.closest("tr"); if (!tr) return; cState.sel = tr.dataset.id; render(); };
    render();
  };

  function showDoc(u) {
    if (!u) { $("#doc").innerHTML = `<p class="muted">Select a clinician.</p>`; return; }
    const control = u.causes.filter(c => IN_YOUR_CONTROL[c]).map(c => `<li>${IN_YOUR_CONTROL[c]}</li>`);
    const it = u.causes.filter(c => causeById[c]).map(c => { const k = causeById[c]; return `<li>${esc(k.fix)} <span class="muted">(${esc(k.owner)}, due ${k.due})</span></li>`; });
    const phases = [["Brokering", "brokering_s"], ["VM start", "vm_start_s"], ["Profile load", "profile_load_s"], ["Group policy", "gpo_s"], ["Logon scripts", "logon_scripts_s"], ["Desktop ready", "interactive_s"]];
    $("#doc").innerHTML = `<h3>Clinician discussion document</h3><h2>${esc(u.id)} · ${u.role}, ${u.site}</h2>
      <p class="lead small">Your sign-in times over the last ${M.recent_weeks} weeks, compared with ${PEERS[u.role] || "colleagues in similar roles"}.</p>
      <div class="compare"><div><span class="small muted">Your typical sign-in</span><b>${u.median} s</b></div>
        <div><span class="small muted">Typical for your role</span><b>${u.peer_median} s</b></div>
        <div><span class="small muted">Time lost per shift</span><b>${u.min_day} min</b></div></div>
      <p class="small">${u.logons} sign-ins, ${u.within}% within ${M.logon_target} seconds. Slowest 10%: ${u.p90} s or longer. ${u.offnet > 0 ? `${u.offnet}% from outside the hospital network.` : ""}</p>
      <h3>Where the time goes (median seconds)</h3><div id="docPhases"></div>
      <h3>What is in your control</h3>${control.length ? `<ul class="small">${control.join("")}</ul>` : `<p class="small">Nothing — these causes are on our side.</p>`}
      <h3>What IT is doing</h3>${it.length ? `<ul class="small">${it.join("")}</ul>` : `<p class="small">No specific cause found yet. We will look at your sessions in more detail.</p>`}
      <p class="note">Short, non-technical, and designed to be shared with the clinician. Your feedback helps even if you have stopped filing tickets.</p>`;
    C.barH($("#docPhases"), phases.filter(([, k]) => u.phases[k] > 0).map(([n, k]) => ({ label: n, value: u.phases[k] })), { unit: "s", labelWidth: 110 });
  }

  // ---------- IT detail ----------
  pages.it = () => {
    const p = periods();
    const keys = ["Brokering", "VM start", "Profile load", "Group policy", "Logon scripts", "Desktop ready"];
    const colors = ["--s1", "--s2", "--s3", "--s4", "--s5", "--s6"].map(css);
    const phaseRows = Object.entries(D.phase_weeks).map(([env, wks]) => ({ label: env, parts: keys.map((_, k) => round1(median(p.cur.map(i => wks[i] && wks[i][k])))) }));
    const net = (loc, idxs) => { const ws = idxs.map(i => D.net_weeks[loc] && D.net_weeks[loc][i]).filter(Boolean); const k = f => round1(median(ws.map(w => w[f]))); return { speed: k("speed"), lat: k("lat"), rtt: k("rtt") }; };
    const locs = Object.keys(SEG).filter(k => k.startsWith("loc:"));
    const row = (k, label) => { const c = seg(k, p.cur), o = seg(k, p.cmp); if (!c) return ""; const nt = net(SEG[k].name, p.cur);
      return `<tr><td>${esc(label)}</td><td class="num">${c.n.toLocaleString()}</td><td class="num">${c.med} s</td><td class="num">${signed(diff(c.med, o && o.med))}</td><td class="num">${c.p90} s</td><td class="num">${c.win}%</td><td class="num">${nt.speed}</td><td class="num">${nt.lat} ms</td><td class="num">${nt.rtt} ms</td><td class="num">${c.eue}</td></tr>`; };
    const servers = Object.keys(SEG).filter(k => k.startsWith("server:")).map(k => ({ k, name: SEG[k].name, c: seg(k, p.cur), o: seg(k, p.cmp), info: D.server_info[SEG[k].name] }))
      .filter(r => r.c || r.o).sort((x, y) => ((y.c && y.c.med) || 0) - ((x.c && x.c.med) || 0));
    const clients = Object.keys(SEG).filter(k => k.startsWith("client:"));
    $("#page").innerHTML = head("IT detail", `Phase-level, site and server detail for the Citrix and network teams · ${periodLabel(p.cur)} vs ${p.cmpName}.`) + changesList() + `
      <div class="card"><h2>Where logon time goes, by environment</h2><p class="small muted">Median of each phase, ${periodLabel(p.cur)}. Medians of phases do not add exactly to the median total; the bar end shows their sum.</p><div id="phaseChart"></div></div>
      <div class="grid g2">
        <div class="card"><h2>Median logon by hour of day</h2><p class="small muted">Most recent ${M.recent_weeks} weeks. Shift changes at 7 AM and 7 PM create logon storms on shared servers.</p><div id="hourChart"></div></div>
        <div class="card"><h2>Logons per hour (daily average)</h2><p class="small muted">Most recent ${M.recent_weeks} weeks. Volume that drives the shift-change slowdown.</p><div id="volChart"></div></div>
      </div>
      <div class="card"><h2>Sites and connection types</h2><p class="small muted">On-network and off-network shown separately; compare like with like. Change = vs ${p.cmpName}.</p><div class="table-wrap"><table>
        <thead><tr><th>Location</th><th class="num">Logons</th><th class="num">Median</th><th class="num">Change</th><th class="num">P90</th><th class="num">Within ${M.logon_target} s</th><th class="num">Speed (Mbps)</th><th class="num">Network latency</th><th class="num">ICA RTT</th><th class="num">EUE</th></tr></thead><tbody>
        <tr><td colspan="10" class="small muted"><b>On network</b></td></tr>${locs.filter(k => SEG[k].kind === "Site").map(k => row(k, SEG[k].name)).join("")}
        <tr><td colspan="10" class="small muted"><b>Off network</b></td></tr>${locs.filter(k => SEG[k].kind === "Off-network").map(k => row(k, SEG[k].name)).join("")}
      </tbody></table></div></div>
      <div class="card"><h2>Citrix Workspace app versions</h2><div class="table-wrap"><table>
        <thead><tr><th>Version</th><th class="num">Endpoints (recent 4 wks)</th><th class="num">Median reconnect</th><th class="num">Within ${M.reconnect_target} s</th><th class="num">EUE</th><th class="num">Change in EUE</th></tr></thead><tbody>
        ${clients.map(k => { const c = seg(k, p.cur), o = seg(k, p.cmp), v = SEG[k].name; return `<tr><td>${v}</td><td class="num">${(D.client_endpoints[v] || 0).toLocaleString()}</td><td class="num">${c.rc} s</td><td class="num">${c.rcw}%</td><td class="num">${c.eue}</td><td class="num">${signed(diff(c.eue, o && o.eue), "")}</td></tr>`; }).join("")}
        </tbody></table></div></div>
      <div class="card"><h2>Servers</h2><div class="table-wrap"><table>
        <thead><tr><th>Server</th><th>Environment</th><th>OS</th><th class="num">Logons</th><th class="num">${esc(p.cmpName)} median</th><th class="num">${esc(p.curName)} median</th><th class="num">Change</th><th class="num">P90</th></tr></thead><tbody>
        ${servers.map(r => `<tr><td>${r.name}</td><td>${r.info.env}</td><td>${r.info.os}</td><td class="num">${r.c ? r.c.n.toLocaleString() : "–"}</td>
          <td class="num">${r.o ? r.o.med + " s" : "–"}</td><td class="num">${r.c ? r.c.med + " s" : "–"}</td>
          <td class="num">${r.c && r.o ? signed(r.c.med - r.o.med) : r.c ? "new" : "no logons"}</td><td class="num">${r.c ? r.c.p90 + " s" : "–"}</td></tr>`).join("")}
      </tbody></table></div></div>`;
    C.stackedH($("#phaseChart"), phaseRows, keys, colors, { unit: "s" });
    C.line($("#hourChart"), { labels: D.by_hour.map(h => h.hour), series: [{ name: "Median logon", values: D.by_hour.map(h => h.median), color: css("--s1") }],
      unit: "s", ref: { value: M.logon_target, label: "target" }, xTick: (i, l) => (l % 3 === 0 ? String(l).padStart(2, "0") + ":00" : null),
      tipLabel: i => String(D.by_hour[i].hour).padStart(2, "0") + ":00", directLabels: false });
    C.columns($("#volChart"), D.by_hour.map(h => h.hour), D.by_hour.map(h => h.logons), { unit: "logons", xTick: (i, l) => (l % 3 === 0 ? String(l).padStart(2, "0") + ":00" : null),
      tipLabel: i => String(D.by_hour[i].hour).padStart(2, "0") + ":00" });
  };

  // ---------- Live replay ----------
  let timer = null;
  pages.live = () => {
    const start = new Date("2026-11-06T06:30:00");
    const L = D.live, F = D.live_feed, total = 330;
    let t = 0, idx = 0, speed = 2;
    const typical = D.incidents.length ? D.incidents[0].typical_ms : 360;
    $("#page").innerHTML = head("Live (simulated replay)", `Replays Friday 6 Nov, 06:30–12:00 from the synthetic data, as a real-time feed would arrive. Combines Citrix monitoring with the simulated ${M.ehr_vendor} feed.`) + `
      <div class="filters"><button class="primary" id="play">Play</button><button id="reset">Restart</button>
        <label>Speed <select id="speed"><option value="1">1 min / tick</option><option value="2" selected>2 min / tick</option><option value="5">5 min / tick</option></select></label>
        <span class="clock" id="clock">06:30</span></div>
      <div id="alerts"></div>
      <div class="grid kpis">
        <div class="card tile"><div class="label">Logons, last 15 min</div><div class="value" id="kN">0</div><div class="sub">clean sessions</div></div>
        <div class="card tile"><div class="label">Median logon, last 15 min</div><div class="value" id="kMed">–</div><div class="sub">target ${M.logon_target} s</div></div>
        <div class="card tile"><div class="label">Experience score, last 15 min</div><div class="value" id="kEue">–</div><div class="sub">EHR apps farm</div></div>
        <div class="card tile"><div class="label">${M.ehr_vendor} server response</div><div class="value" id="kMs">–</div><div class="sub">typical ${typical} ms (simulated feed)</div></div>
      </div>
      <div class="grid g2">
        <div class="card"><h2>Rolling 15-minute median logon</h2><div id="liveLogon"></div></div>
        <div class="card"><h2>EHR server response (vendor feed)</h2><div id="liveFeed"></div></div>
      </div>
      <div class="card"><h2>Slow or poor sessions as they arrive</h2><p class="small muted">Logons over ${M.poor_logon} s or experience score under ${M.poor_eue}, with the likely cause already attached.</p><div class="stream" id="stream"></div></div>`;
    const steps = []; for (let m = 0; m <= total; m += 5) steps.push(m);
    const clockStr = m => new Date(start.getTime() + m * 60000).toTimeString().slice(0, 5);
    const rolling = [], feedSeries = [];
    const window15 = m => L.filter(r => r.t > m - 15 && r.t <= m);
    function draw() {
      const nPts = Math.floor(t / 5) + 1;
      for (let i = rolling.length; i < nPts; i++) {
        const w = window15(steps[i]).filter(r => r.type === "L").map(r => r.sec).sort((a, b) => a - b);
        rolling.push(w.length ? w[Math.floor(w.length / 2)] : null);
        const f = F.find(x => x.t === steps[i]); feedSeries.push(f ? f.ms : null);
      }
      const fill = arr => steps.map((_, i) => (i < arr.length ? arr[i] : null));
      C.line($("#liveLogon"), { labels: steps, series: [{ name: "Median logon", values: fill(rolling), color: css("--s1") }], unit: "s", yMax: 60,
        ref: { value: M.logon_target, label: "target" }, xTick: (i, l) => (l % 60 === 0 ? clockStr(l) : null), tipLabel: i => clockStr(steps[i]), directLabels: false });
      C.line($("#liveFeed"), { labels: steps, series: [{ name: "Server response", values: fill(feedSeries), color: css("--s2") }], unit: "ms", yMax: 1500,
        ref: { value: typical * 2, label: "2× typical" }, xTick: (i, l) => (l % 60 === 0 ? clockStr(l) : null), tipLabel: i => clockStr(steps[i]), directLabels: false });
    }
    function tick() {
      t = Math.min(total, t + speed);
      $("#clock").textContent = clockStr(t);
      const fresh = [];
      while (idx < L.length && L[idx].t <= t) { fresh.push(L[idx]); idx++; }
      const w = window15(t), lg = w.filter(r => r.type === "L").map(r => r.sec).sort((a, b) => a - b), ehr = w.filter(r => r.env === "EHR_APPS");
      $("#kN").textContent = lg.length;
      $("#kMed").innerHTML = lg.length ? `${lg[Math.floor(lg.length / 2)]}<small> s</small>` : "–";
      $("#kEue").textContent = ehr.length ? Math.round(ehr.reduce((a, r) => a + r.eue, 0) / ehr.length) : "–";
      const f = [...F].reverse().find(x => x.t <= t);
      $("#kMs").innerHTML = f ? `${f.ms.toLocaleString()}<small> ms</small>` : "–";
      $("#alerts").innerHTML = f && f.ms > typical * 2 ? `<div class="alert">${icons.alert}<div><b>${M.ehr_vendor} back end is slow (${f.ms.toLocaleString()} ms, ${(f.ms / typical).toFixed(1)}× typical).</b>
        Citrix logon and network look normal, so the delay is inside the EHR. Suggested action: open a vendor ticket now and notify unit leaders.</div></div>` : "";
      const st = $("#stream");
      fresh.filter(r => (r.type === "L" && r.sec > M.poor_logon) || r.eue < M.poor_eue).forEach(r => {
        const div = document.createElement("div");
        const why = r.c.length ? r.c.map(c => `<span class="chip">${shortName(c)}</span>`).join("") : (r.env === "EHR_APPS" && f && f.ms > typical * 2 ? `<span class="chip">EHR back end</span>` : `<span class="muted">no known cause</span>`);
        div.innerHTML = `<span class="muted">${clockStr(r.t)}</span><span><b>${esc(r.u)}</b> · ${r.site} · ${r.env} · ${r.type === "L" ? "logon " + r.sec + " s" : "reconnect " + r.sec + " s"} · EUE ${r.eue} ${why}</span>`;
        st.prepend(div);
      });
      draw();
      if (t >= total) stop();
    }
    function stop() { clearInterval(timer); timer = null; const b = $("#play"); if (b) b.textContent = "Play"; }
    $("#play").onclick = () => { if (timer) stop(); else { timer = setInterval(tick, 250); $("#play").textContent = "Pause"; } };
    $("#reset").onclick = () => { stop(); t = 0; idx = 0; rolling.length = 0; feedSeries.length = 0; $("#stream").innerHTML = ""; $("#alerts").innerHTML = ""; $("#clock").textContent = "06:30"; draw(); };
    $("#speed").onchange = e => { speed = +e.target.value; };
    draw();
  };

  // ---------- Data quality ----------
  pages.quality = () => {
    const lm = D.latency_mean;
    $("#page").innerHTML = head("Data quality", `Every record set aside before any number is shown, and why. All ${NW} weeks.`) + `
      <div class="grid kpis">
        ${tile("Raw rows received", M.raw_rows.toLocaleString(), "sessions.csv")}
        ${tile("Rows used", M.clean_rows.toLocaleString(), `${(100 * M.clean_rows / M.raw_rows).toFixed(1)}% of raw`)}
        ${tile("Mean network latency", `${lm.before}<small> ms</small>`, `raw; ${lm.after} ms after removing contradictions`)}
        ${tile("Median ICA RTT", `${lm.ica_rtt_median}<small> ms</small>`, "Citrix round trip, for comparison")}
      </div>
      <div class="card"><h2>Exclusions and flags</h2><div class="table-wrap"><table>
        <thead><tr><th>Reason</th><th class="num">Rows</th><th>Rule</th><th>Detail</th></tr></thead><tbody>
        ${D.excluded.map(e => `<tr><td><b>${esc(e.reason)}</b></td><td class="num">${e.rows.toLocaleString()}</td><td class="small">${esc(e.rule)}</td><td class="small">${esc(e.detail)}</td></tr>`).join("")}
        ${D.empty_envs.map(e => `<tr><td><b>Environment with zero users</b></td><td class="num">0</td><td class="small">Configured in environments.csv but no sessions</td><td class="small">${e}</td></tr>`).join("")}
      </tbody></table></div>
      <p class="note">Measurement errors are excluded and counted. Genuinely slow logons (true outliers) stay in and appear in the P90 tail.
      A raw mean latency of ${lm.before} ms against a ${lm.ica_rtt_median} ms ICA round trip is the kind of contradiction that should be resolved before a headline is published.</p></div>`;
  };

  // ---------- Methods ----------
  pages.methods = () => {
    $("#page").innerHTML = head("Methods", "How every number on this site is calculated. Thresholds are settings in build_site.py.") + `
      <div class="grid g2">
      <div class="card"><h2>Standard measures</h2><ul class="small">
        <li><b>Median</b>: the middle logon time — the typical clinician's experience.</li>
        <li><b>P90</b>: 90% of logons are faster than this; the worst-off 10% wait at least this long.</li>
        <li><b>% within target</b>: share of logons ≤ ${M.logon_target} s (reconnects ≤ ${M.reconnect_target} s).</li>
        <li><b>System median</b> uses all clean logons; <b>environment median</b> uses one environment's.</li>
        <li>Means are used only for the experience score and cost totals.</li></ul></div>
      <div class="card"><h2>Periods and comparisons</h2><ul class="small">
        <li>Everything is summarised by week (Monday–Sunday). One-week periods use that week's numbers exactly.</li>
        <li>A multi-week period (e.g. the ${M.baseline_weeks}-week baseline) uses the <b>median of the weekly values</b>; counts are summed. Example: baseline median logon = median of the four weekly medians.</li>
        <li><b>This week vs ${M.baseline_weeks}-week baseline</b> (default) is steadier than week vs week, so fewer false alarms.</li>
        <li><b>Before vs after a change</b>: ${M.baseline_weeks} weeks before the chosen week vs that week and the ${M.baseline_weeks - 1} after it.</li>
        <li>Fix list and clinician report cards always use the most recent ${M.recent_weeks} weeks.</li></ul></div>
      <div class="card"><h2>What changed</h2><p class="small">Every site, environment, account format, Citrix client version and VDI group is compared between the two periods.
        Flagged when the median logon moves by ≥ ${M.min_change_logon} s or the experience score by ≥ ${M.min_change_eue} points, with at least ${M.min_logons} logons in each period.
        Vendor-feed intervals slower than 2× typical are reported as incidents. A slow trend is reported when the straight-line change over all weeks reaches ${M.min_change_logon} s.</p></div>
      <div class="card"><h2>Trends</h2><p class="small">Weekly values for ${NW} weeks. The shaded normal range for each week is the lowest to highest weekly value of the previous 8 weeks.
        Drift per week is the slope of a straight line fitted through the weekly medians. Change-log events are simulated; in the product they would come from the customer's change tickets.</p></div>
      <div class="card"><h2>Experience Score</h2><p class="small">Score = (average EUE score + % of logons within ${M.logon_target} s + % of reconnects within ${M.reconnect_target} s) ÷ 3.
        System score = environment scores weighted by number of users. Grades: A 90+, B 80–89, C 70–79, D 60–69, F under 60.</p>
        <p class="note">Equal weights are a deliberate, simple design choice; a customer's or vendor's own formula can replace it in one place.</p></div>
      <div class="card"><h2>Cost of lost time</h2><p class="small">For clinicians only: sum over sessions of (logon − ${M.logon_target} s, if positive) and (reconnect − ${M.reconnect_target} s, if positive),
        in hours per week. × ${money(M.cost_per_hour)}/hour assumed loaded cost. FTE = hours ÷ ${M.fte_hours}. Minutes per clinician-shift = total excess minutes ÷ clinician shift-days. Annualised = weekly × 52.</p></div>
      <div class="card"><h2>Root causes</h2><p class="small">For each cause: compare the median of affected sessions with a fair comparison group (e.g. same environment, other account formats).
        Recoverable time = difference × affected clinician sessions ÷ weeks. Causes can overlap, so they are not summed. Completed actions are checked 8 weeks before vs 8 weeks after.</p></div>
      <div class="card"><h2>Open questions for a real deployment</h2><ul class="small">
        <li>Actual data schema and export format; how current reports are built.</li>
        <li>Standard thresholds, and whether they are set per customer.</li>
        <li>Whether data is pooled across customers and contracts allow anonymised benchmarking.</li>
        <li>Which ${M.ehr_vendor} / Epic feeds exist, their format, and how access is granted (the feed here is invented).</li>
        <li>How much history is retained (this mockup assumes ${NW} weeks).</li></ul></div>
      </div>`;
  };

  // ================= ROUTER + THEME =================
  function route(keepScroll) {
    if (timer) { clearInterval(timer); timer = null; }
    $("#tooltip").style.display = "none";  // never leave a tooltip from the previous page
    const page = (location.hash || "#overview").slice(1);
    const fn = pages[page] || pages.overview;
    document.querySelectorAll("#nav a").forEach(a => a.classList.toggle("active", a.dataset.page === page || (!pages[page] && a.dataset.page === "overview")));
    fn();
    if (keepScroll !== true) window.scrollTo(0, 0);
  }
  $("#sysName").textContent = M.system;
  try { const t = localStorage.getItem("cea-theme"); if (t) document.documentElement.dataset.theme = t; } catch (e) {}
  $("#themeBtn").onclick = () => {
    const cur = document.documentElement.dataset.theme || (matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light");
    const next = cur === "dark" ? "light" : "dark";
    document.documentElement.dataset.theme = next;
    try { localStorage.setItem("cea-theme", next); } catch (e) {}
    route(true);
  };
  window.addEventListener("hashchange", () => route());
  let rz; window.addEventListener("resize", () => { clearTimeout(rz); rz = setTimeout(() => { if (!timer) route(true); }, 200); });
  renderSelector();
  route();
})();
