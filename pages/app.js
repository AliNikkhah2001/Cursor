(function () {
  const boot = document.getElementById("boot");
  const out = document.getElementById("out");

  /* Editorial catalog. Prices: grok.com models docs + costgoat Dec 2026 ($ / 1M tokens).
     Quality is a 0-10 synthesis, not a lab we ran:
     SitePoint 2026: Cursor 73% first-pass vs Claude Code 78% (complex gap larger).
     Adamakis: Auto/Composer for routine; frontier models ~20x more expensive than flash-class.
     Typical turn used for $ estimate: 20k input + 2k output tokens. */
  const CATALOG = [
    { name: "Auto", pool: "router", inM: null, outM: null, turn: 0.02, q: 7.6, note: "routes cheap included models; best on simple tasks" },
    { name: "Composer 2.5", pool: "weekly", inM: 0.5, outM: 2.5, q: 8.4, note: "first-party coding model; agentic multi-file" },
    { name: "Grok 4.5", pool: "weekly", inM: 2, outM: 6, q: 8.2, note: "included pool" },
    { name: "Grok 4.6", pool: "weekly", inM: 2, outM: 6, q: 8.5, note: "included pool" },
    { name: "Grok 4.7", pool: "weekly", inM: 2, outM: 6, q: 8.9, note: "included; Fast / >256k is 2x" },
    { name: "Claude Haiku 5.5", pool: "api", inM: 0.1, outM: 0.5, q: 6.6, note: "cheapest third-party; >100k input is 5x" },
    { name: "Gemini 3.8 Flash", pool: "api", inM: 0.75, outM: 3.75, q: 7.2, note: "API credit from Premium up" },
    { name: "Claude Sonnet 5.5", pool: "api", inM: 2, outM: 10, q: 8.7, note: "strong coding; SitePoint used Sonnet-class" },
    { name: "Gemini 4 Carbon", pool: "api", inM: 4, outM: 20, q: 8.6, note: "API list price" },
    { name: "Claude Opus 5.5", pool: "api", inM: 4, outM: 20, q: 9.2, note: "high reasoning; burns pool ~20x vs flash" },
    { name: "Claude Fable 5.2", pool: "api", inM: 8, outM: 40, q: 9.5, note: "top cost; reserve for hard problems" },
  ];

  const PICKS = [
    { task: "research", pick: "Grok 4.7", alt: "Claude Opus 5.5", why: "Reasoning-heavy, short-to-medium output. Stay on the weekly pool first; Opus only when the question needs a different model family." },
    { task: "cheap work", pick: "Auto / Composer 2.5", alt: "Haiku 5.5", why: "Adamakis: Auto and Composer drain the generous included pool. Haiku if you must leave the pool." },
    { task: "coding", pick: "Composer 2.5", alt: "Grok 4.7", why: "Composer is the coding-priced included model ($0.50/$2.50). SitePoint: Cursor is strongest on Python/TS routine edits." },
    { task: "high-perf work", pick: "Claude Opus 5.5", alt: "Grok 4.7 Fast", why: "SitePoint full-feature first-pass favored the stronger agent loop (68% vs 54%). Pay API rates only for that tier. Fast Grok is 2x but stays in-pool." },
    { task: "planning", pick: "Grok 4.7", alt: "Sonnet 5.5 → Composer", why: "Adamakis: plan with a stronger model (little output), then execute on a cheaper model. Planning tokens are mostly input." },
    { task: "vs Auto", pick: "Auto for simple", alt: "manual model when multi-file", why: "SitePoint: Cursor ~12% faster on simple tasks; Claude-class agents ~18% faster on full features and cheaper there ($0.87 vs Cursor $1.14/task in that study). Auto loses on hard multi-file work." },
  ];

  CATALOG.forEach((m) => {
    if (m.turn == null && m.inM != null) {
      m.turn = (20000 / 1e6) * m.inM + (2000 / 1e6) * m.outM;
    }
    m.score = m.turn > 0 ? m.q / m.turn : m.q / 0.02;
  });

  function esc(s) {
    return String(s ?? "").replace(/[&<>"']/g, (c) => ({
      "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"
    }[c]));
  }

  function clampPct(n) {
    const x = Number(n);
    if (!Number.isFinite(x)) return 0;
    return Math.max(0, Math.min(100, x));
  }

  function tone(pct) {
    if (pct >= 90) return "bad";
    if (pct >= 70) return "warn";
    return "";
  }

  function tqdm(pct, width) {
    const w = width || 24;
    const p = clampPct(pct);
    const n = Math.round((w * p) / 100);
    const bar = "█".repeat(n) + "░".repeat(w - n);
    return `<span class="tqdm ${tone(p)}">${bar}</span> <span class="dim">${p.toFixed(1)}%</span>`;
  }

  function ring(pct, label) {
    const p = clampPct(pct);
    const cls = tone(p);
    return `<div class="ring-card">
      <svg viewBox="0 0 36 36" aria-hidden="true">
        <circle class="ring-bg" cx="18" cy="18" r="15.5"></circle>
        <circle class="ring-fg ${cls}" cx="18" cy="18" r="15.5"
          stroke-dasharray="${p} ${100 - p}" pathLength="100"
          transform="rotate(-90 18 18)"></circle>
      </svg>
      <div class="ring-pct">${p.toFixed(0)}%</div>
      <div class="ring-label">${esc(label)}</div>
    </div>`;
  }

  function ago(iso) {
    if (!iso) return "never";
    const t = Date.parse(iso);
    if (Number.isNaN(t)) return String(iso);
    const sec = Math.max(0, (Date.now() - t) / 1000);
    if (sec < 60) return Math.floor(sec) + "s ago";
    if (sec < 3600) return Math.floor(sec / 60) + "m ago";
    if (sec < 86400) return Math.floor(sec / 3600) + "h ago";
    return Math.floor(sec / 86400) + "d ago";
  }

  function stamp(iso) {
    if (!iso) return `<span class="bad">never</span>`;
    return `<span class="ok">${ago(iso)}</span> <span class="dim">${esc(iso)}</span>`;
  }

  function rowsFromMap(pairs) {
    const max = Math.max(1, ...pairs.map((p) => p.value));
    return pairs.map((p) => {
      const pct = (p.value / max) * 100;
      return `<div class="row">${tqdm(pct, 18)} <span class="ok">${esc(p.label)}</span> <span class="dim">${esc(p.detail || "")}</span></div>`;
    }).join("") || `<div class="dim">(no samples yet)</div>`;
  }

  function render(m) {
    const accounts = m.accounts || [];
    const live = accounts.filter((a) => !a.stale && a.plan);
    const html = [];

    html.push(`<div class="panel"><h2>// dashboard clock</h2>`);
    html.push(`<div class="row">pages built   ${stamp(m.lastUpdated || m.generatedAt)}</div>`);
    html.push(`<div class="dim">reload to refresh · machines update via cursor-mesh tick / watch</div></div>`);

    html.push(`<div class="panel"><h2>// usage rings</h2>`);
    html.push(`<div class="dim">A ring is drawn only after that account has been sampled on some machine. 0% means Cursor's usage-summary API reported zero included usage — not a missing chart. Unsampled accounts are listed as "no sample".</div>`);
    html.push(`<div class="rings">`);
    live.forEach((a) => {
      const used = a.plan.totalPercentUsed ?? a.plan.autoPercentUsed ?? 0;
      html.push(ring(used, a.handle + " used"));
    });
    if (m.pace) html.push(ring(Math.min(100, (m.pace.combinedUsed / Math.max(m.pace.combinedCapacity, 1)) * 100), "combined"));
    (m.pace && m.pace.categories ? Object.entries(m.pace.categories) : []).forEach(([name, c]) => {
      const allow = Number(c.dailyAllowance) || 1;
      html.push(ring(Math.min(100, (Number(c.burnedToday) / allow) * 100), name));
    });
    if (!live.length) html.push(`<div class="dim">no live account samples</div>`);
    html.push(`</div></div>`);

    html.push(`<div class="panel"><h2>// tqdm · pool type (auto vs api)</h2>`);
    live.forEach((a) => {
      html.push(`<div class="dim">${esc(a.handle)}</div>`);
      html.push(`<div class="row">auto  ${tqdm(a.plan.autoPercentUsed || 0)}</div>`);
      html.push(`<div class="row">api   ${tqdm(a.plan.apiPercentUsed || 0)}</div>`);
      html.push(`<div class="row">total ${tqdm(a.plan.totalPercentUsed || 0)}</div>`);
      const usedC = a.plan.planUsedCents;
      const limC = a.plan.planLimitCents;
      html.push(`<div class="dim">    included cents ${esc(usedC)} / ${esc(limC)} remaining ${esc(a.plan.planRemainingCents)}</div>`);
      if (a.plan.displayAuto) html.push(`<div class="dim">    ${esc(a.plan.displayAuto)}</div>`);
      if (a.plan.displayApi) html.push(`<div class="dim">    ${esc(a.plan.displayApi)}</div>`);
    });
    if (!live.length) html.push(`<div class="dim">waiting for cursor-mesh sample</div>`);
    html.push(`</div>`);

    html.push(`<div class="panel"><h2>// work · personal · research</h2>`);
    const cats = m.pace && m.pace.categories ? m.pace.categories : {};
    html.push(rowsFromMap(Object.entries(cats).map(([name, c]) => ({
      label: name,
      value: Number(c.burnedToday) || 0.0001,
      detail: `share ${(c.share * 100).toFixed(0)}%  allow/day ${c.dailyAllowance}  [${c.status}]`,
    }))));
    html.push(`</div>`);

    html.push(`<div class="panel"><h2>// machines</h2>`);
    html.push(rowsFromMap((m.machines || []).map((mach) => ({
      label: mach.machineId,
      value: Number(mach.samples) || 0,
      detail: `${mach.label || ""}  last ${ago(mach.lastUpdated)}`,
    }))));
    html.push(`</div>`);

    const byProject = {};
    (m.recent || []).forEach((r) => {
      const id = r.projectId || "unknown";
      byProject[id] = byProject[id] || { n: 0, cat: r.category };
      byProject[id].n += Number(r.messageCount) || 1;
    });
    html.push(`<div class="panel"><h2>// projects (chat volume, not billed $)</h2>`);
    html.push(`<div class="dim">Cursor's usage API does not split spend by repo. Bars are exported message counts.</div>`);
    html.push(rowsFromMap(Object.entries(byProject).map(([id, v]) => ({
      label: id, value: v.n, detail: v.cat || "",
    }))));
    html.push(`</div>`);

    html.push(`<div class="panel"><h2>// models · your samples</h2>`);
    const modelMap = {};
    (m.models || []).forEach((mod) => {
      modelMap[mod.model] = (modelMap[mod.model] || 0) + Number(mod.cents || mod.tokens || 0);
    });
    const modelPairs = Object.entries(modelMap);
    if (!modelPairs.length) html.push(`<div class="dim">aggregated events empty on last sample — catalog below still applies</div>`);
    else html.push(rowsFromMap(modelPairs.map(([name, v]) => ({ label: name, value: v, detail: "cents/tokens" }))));
    html.push(`</div>`);

    if (m.pace) {
      const p = m.pace;
      html.push(`<div class="panel"><h2>// weekly pace</h2>`);
      html.push(`<div class="row">${tqdm((p.combinedUsed / Math.max(p.combinedCapacity, 1)) * 100)}</div>`);
      html.push(`<div class="dim">rem ${esc(p.combinedRemaining)} / ${esc(p.combinedCapacity)} pct-pts · daily allow ${esc(p.dailyAllowance)} · ${esc(p.daysLeft)} days left</div></div>`);
    }

    html.push(`<div class="panel"><h2>// accounts</h2>`);
    accounts.forEach((a) => {
      const used = a.plan && (a.plan.totalPercentUsed ?? a.plan.autoPercentUsed) || 0;
      html.push(`<div class="row">${a.stale ? `<span class="bad">no sample</span>` : tqdm(used, 16)} <span class="ok">${esc(a.handle)}</span> <span class="dim">[${esc(a.role)}] ${a.stale ? "log into this account and run tick" : "@ " + (a.machineId || "")}</span></div>`);
      html.push(`<div class="dim">    last ${stamp(a.lastUpdated || a.sampledAt)}</div>`);
    });
    html.push(`</div>`);

    if ((m.lastSeen || []).length) {
      html.push(`<div class="panel"><h2>// last seen</h2>`);
      m.lastSeen.forEach((row) => {
        html.push(`<div class="row"><span class="ok">${esc(row.handle)}</span> <span class="dim">on ${esc(row.machineId)}</span>  ${stamp(row.lastUpdated)}</div>`);
      });
      html.push(`</div>`);
    }

    const ranked = CATALOG.slice().sort((a, b) => b.score - a.score);
    html.push(`<div class="panel"><h2>// cost × performance (cited, not measured here)</h2>`);
    html.push(`<div class="src">Index = quality / $ per typical turn (20k in + 2k out). Higher is more quality per dollar. Quality is a synthesis of SitePoint 2026 (Cursor 73% vs Claude Code 78% first-pass; Cursor cheaper on simple tasks, Claude-class cheaper on full features) and Adamakis (Auto/Composer vs ~20× Opus-class). Prices from Grok Build model docs / CostGoat, Dec 2026.</div>`);
    html.push(`<table class="grid"><thead><tr><th>model</th><th>pool</th><th>$/turn</th><th>q</th><th>q/$</th><th>tqdm</th></tr></thead><tbody>`);
    const maxScore = Math.max(...ranked.map((x) => x.score));
    ranked.forEach((row) => {
      html.push(`<tr><td>${esc(row.name)}</td><td class="dim">${esc(row.pool)}</td><td>${row.turn.toFixed(3)}</td><td>${row.q.toFixed(1)}</td><td>${row.score.toFixed(0)}</td><td>${tqdm((row.score / maxScore) * 100, 12)}</td></tr>`);
    });
    html.push(`</tbody></table></div>`);

    html.push(`<div class="panel"><h2>// optimum list</h2>`);
    html.push(`<table class="grid"><thead><tr><th>job</th><th>use</th><th>instead of</th><th>why</th></tr></thead><tbody>`);
    PICKS.forEach((p) => {
      html.push(`<tr><td class="pick">${esc(p.task)}</td><td>${esc(p.pick)}</td><td class="dim">${esc(p.alt)}</td><td class="dim">${esc(p.why)}</td></tr>`);
    });
    html.push(`</tbody></table>`);
    html.push(`<div class="src">Sources: <a href="https://costgoat.com/pricing/cursor">CostGoat Cursor pricing</a> · <a href="https://docs.grok.com/build/agents-window/models-and-pricing">Grok models &amp; pricing</a> · <a href="https://fadamakis.medium.com/understanding-cursor-pricing-2ce7a6fd7930">Adamakis on Auto vs API</a> · <a href="https://www.sitepoint.com/claude-code-vs-cursor-developer-benchmark-2026/">SitePoint 2026 benchmark</a>. SitePoint still has unpublished placeholders in its methodology; treat those percentages as reported figures, not a re-run.</div></div>`);

    html.push(`<footer class="meta">generated ${esc(m.generatedAt)} · public aggregates only · no chat bodies</footer>`);
    out.innerHTML = html.join("");
    out.hidden = false;
    boot.hidden = true;
  }

  fetch("metrics.json", { cache: "no-store" })
    .then((r) => {
      if (!r.ok) throw new Error("HTTP " + r.status);
      return r.json();
    })
    .then(render)
    .catch((err) => {
      boot.textContent = "$ cursor-mesh\nerror: " + err.message;
    });
})();
