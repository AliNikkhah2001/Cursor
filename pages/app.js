(function () {
  const boot = document.getElementById("boot");
  const out = document.getElementById("out");

  /* Editorial catalog. Prices: grok.com models docs + costgoat Dec 2026 ($ / 1M tokens).
     Quality is a 0-10 synthesis, not a lab we ran. Not the user's measured usage. */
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
    { task: "research", pick: "Grok 4.7", alt: "Claude Opus 5.5", why: "Reasoning-heavy, short-to-medium output. Stay on the weekly pool first." },
    { task: "cheap work", pick: "Auto / Composer 2.5", alt: "Haiku 5.5", why: "Auto and Composer drain the included pool." },
    { task: "coding", pick: "Composer 2.5", alt: "Grok 4.7", why: "Composer is the coding-priced included model ($0.50/$2.50)." },
    { task: "high-perf work", pick: "Claude Opus 5.5", alt: "Grok 4.7 Fast", why: "Pay API rates only for that tier." },
    { task: "planning", pick: "Grok 4.7", alt: "Sonnet 5.5 → Composer", why: "Plan with a stronger model, then execute on a cheaper one." },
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

  function hasNum(v) {
    return typeof v === "number" && Number.isFinite(v);
  }

  function kindOf(src) {
    const s = String(src || "");
    if (s.indexOf("local") === 0) return "local";
    if (s.indexOf("manual") === 0) return "manual";
    if (!s) return "";
    return "api";
  }

  function tag(src) {
    const kind = kindOf(src);
    if (!kind) return "";
    return ` <span class="tag t-${esc(kind)}">${esc(kind)}</span>`;
  }

  /* Stable palette index from a name, so an account, machine or model keeps its color everywhere. */
  function hue(name) {
    let h = 2166136261;
    const t = String(name == null ? "" : name);
    for (let i = 0; i < t.length; i++) { h ^= t.charCodeAt(i); h = Math.imul(h, 16777619); }
    return (h >>> 0) % 8;
  }
  function who(name) {
    const n = name == null || name === "" ? "?" : name;
    return `<span class="who c${hue(n)}">${esc(n)}</span>`;
  }
  function pill(kind, text) {
    return `<span class="pill ${kind}">${esc(text)}</span>`;
  }

  function nodata() {
    return `<span class="nodata">no data</span>`;
  }

  function clampPct(n) {
    return Math.max(0, Math.min(100, n));
  }

  function tone(pct) {
    if (pct >= 90) return "bad";
    if (pct >= 70) return "warn";
    return "";
  }

  function tqdm(pct, width, whoName) {
    const w = width || 24;
    const p = clampPct(pct);
    const n = Math.round((w * p) / 100);
    const bar = "█".repeat(n) + "░".repeat(w - n);
    const label = p > 0 && p < 1 ? p.toFixed(2) : p.toFixed(1);
    return `<span class="tqdm ${tone(p) || (whoName != null ? "c" + hue(whoName) : "")}">${bar}</span> <span class="dim">${label}%</span>`;
  }

  function showPct(v, src, whoName) {
    if (!hasNum(v)) return nodata();
    return tqdm(v, 24, whoName) + tag(src);
  }

  function showCents(v, src) {
    if (!hasNum(v)) return nodata();
    const dollars = (v / 100).toFixed(2);
    return `$${dollars}${tag(src)}`;
  }

  function showCount(v, src, unit) {
    if (!hasNum(v)) return nodata();
    return `${esc(v)} ${esc(unit || "")}${tag(src)}`;
  }

  function ring(pct, label, whoName) {
    const p = clampPct(pct);
    const cls = tone(p) || (whoName != null ? "st-c" + hue(whoName) : "");
    const text = p > 0 && p < 1 ? p.toFixed(2) : p.toFixed(0);
    return `<div class="ring-card">
      <svg viewBox="0 0 36 36" aria-hidden="true">
        <circle class="ring-bg" cx="18" cy="18" r="15.5"></circle>
        <circle class="ring-fg ${cls}" cx="18" cy="18" r="15.5"
          stroke-dasharray="${p} ${100 - p}" pathLength="100"
          transform="rotate(-90 18 18)"></circle>
      </svg>
      <div class="ring-pct">${text}%</div>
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
    if (!iso) return nodata();
    return `<span class="ok">${ago(iso)}</span> <span class="dim">${esc(iso)}</span>`;
  }

  function render(m) {
    const accounts = m.accounts || [];
    const html = [];

    html.push(`<div class="panel pa-dashboard"><h2>// dashboard</h2>`);
    html.push(`<div class="row">pages built ${stamp(m.generatedAt)}</div>`);
    html.push(`<div class="dim">A number is shown only when a source measured it. Missing measurements stay "no data". A shown 0 was reported by that source. Each number is tagged api, local, or manual.</div></div>`);

    html.push(`<div class="panel pa-usage"><h2>// usage</h2><div class="rings">`);
    let rings = 0;
    accounts.forEach((a) => {
      if (!hasNum(a.percent)) return;
      rings += 1;
      html.push(ring(a.percent, (a.handle || a.accountId) + " " + kindOf(a.percentSource), a.handle || a.accountId));
    });
    if (!rings) html.push(`<div class="dim">no measured percents yet</div>`);
    html.push(`</div>`);
    accounts.forEach((a) => {
      html.push(`<div class="row">${who(a.handle || a.accountId)} <span class="dim">[${esc(a.role || "")}] ${esc(a.membershipType || "")}</span></div>`);
      html.push(`<div class="row">total ${showPct(a.percent, a.percentSource, a.handle || a.accountId)}</div>`);
      html.push(`<div class="row">auto  ${showPct(a.autoPercent, a.autoPercentSource)}</div>`);
      html.push(`<div class="row">api   ${showPct(a.apiPercent, a.apiPercentSource)}</div>`);
      html.push(`<div class="dim">    included ${showCents(a.includedSpendCents, a.includedSpendSource)} / limit ${showCents(a.limitCents, a.limitSource)}</div>`);
      html.push(`<div class="dim">    on-demand ${showCents(a.onDemandSpendCents, a.onDemandSpendSource)} · model ${showCents(a.modelSpendCents, a.modelSpendSource)} · api keys ${showCents(a.apiKeySpendCents, a.apiKeySpendSource)}</div>`);
      html.push(`<div class="dim">    cycle ${a.billingCycleStart ? esc(a.billingCycleStart) : "no data"} → ${a.billingCycleEnd ? esc(a.billingCycleEnd) : "no data"}${tag(a.billingCycleSource)}</div>`);
      html.push(`<div class="dim">    measured ${stamp(a.percentMeasuredAt || a.lastUpdated)}</div>`);
    });
    if (!accounts.length) html.push(`<div class="dim">no account folders in data/ yet</div>`);
    html.push(`</div>`);

    html.push(`<div class="panel pa-spend"><h2>// spend</h2>`);
    const spendRows = (m.spend && m.spend.byAccount) || [];
    if (!spendRows.length) html.push(nodata());
    spendRows.forEach((s) => {
      html.push(`<div class="row">${who(s.handle || s.accountId)} included ${showCents(s.includedSpendCents, s.includedSpendSource)} model ${showCents(s.modelSpendCents, s.modelSpendSource)} on-demand ${showCents(s.onDemandSpendCents, s.onDemandSpendSource)}</div>`);
    });
    html.push(`</div>`);

    html.push(`<div class="panel pa-machines"><h2>// machines</h2>`);
    (m.machines || []).forEach((mach) => {
      html.push(`<div class="row">${who(mach.machineId)} <span class="dim">${esc(mach.label || "")} ${(mach.accounts || []).join(", ")}</span></div>`);
      html.push(`<div class="dim">    chats ${showCount(mach.chats, mach.chatsSource, "")} · ai chunks ${showCount(mach.aiCodeRecords, mach.aiCodeSource, "")} · commits ${showCount(mach.commits, mach.commitsSource, "")}</div>`);
      html.push(`<div class="dim">    last ${stamp(mach.lastUpdated)}</div>`);
    });
    if (!(m.machines || []).length) html.push(nodata());
    html.push(`</div>`);

    html.push(`<div class="panel pa-projects"><h2>// projects</h2>`);
    html.push(`<div class="dim">Local chat counts by workspace folder name. No chat titles.</div>`);
    const projects = m.projects || [];
    if (!projects.length) html.push(nodata());
    projects.forEach((p) => {
      html.push(`<div class="row">${who(p.project)} ${who(p.machineId || "")} ${showCount(p.chats, p.source, "chats")}</div>`);
    });
    html.push(`</div>`);

    html.push(`<div class="panel pa-sync-status"><h2>// sync status</h2>`);
    const sync = m.syncStatus || [];
    if (!sync.length) html.push(nodata());
    sync.forEach((r) => {
      const state = r.ok === true ? pill("ok", "ok") : r.ok === false ? pill("bad", "failed" + (r.stage ? " · " + r.stage : "")) : pill("idle", "never ticked");
      let chats = "";
      if (hasNum(r.chatsExportedTotal)) {
        const changed = hasNum(r.chatsChanged) ? r.chatsChanged : r.chatsExported;
        chats = hasNum(changed) && changed > 0 ? ` · +${esc(changed)} changed · ${esc(r.chatsExportedTotal)} chats exported` : ` · no changes · ${esc(r.chatsExportedTotal)} chats exported`;
      } else if (hasNum(r.chatsExported)) {
        chats = r.chatsExported > 0 ? ` · +${esc(r.chatsExported)} exported` : " · no changes";
      }
      let imp = "";
      const pend = hasNum(r.chatsPendingImport) ? r.chatsPendingImport : null;
      if (pend > 0) imp = " " + pill("warn", pend + " pending import" + (r.importState ? " · " + String(r.importState).replace(/_/g, " ") : ""));
      else if (r.importState === "imported" && hasNum(r.importedCount)) imp = " " + pill("ok", "imported " + r.importedCount);
      else if (r.importState === "up_to_date") imp = " " + pill("ok", "nothing to import");
      html.push(`<div class="row">${who(r.handle || r.accountId)} <span class="dim">@</span> ${who(r.machineId)} ${state}${imp} <span class="dim">tried ${esc(r.attemptedAt || "never")} · last sample ${esc(r.lastSampleAt || "none")}${chats}</span></div>`);
      if (r.importDeferredUntil) html.push(`<div class="row dim">  import asked later, retries after ${esc(r.importDeferredUntil)}</div>`);
      if (r.error) html.push(`<div class="row bad">  error: ${esc(r.error)}</div>`);
      if (r.importError) html.push(`<div class="row warn">  import: ${esc(r.importError)}</div>`);
      if (r.chatSyncError) html.push(`<div class="row warn">  chat sync: ${esc(r.chatSyncError)}</div>`);
    });
    html.push(`</div>`);

    html.push(`<div class="panel pa-models-spend"><h2>// models · spend</h2>`);
    const spendModels = m.modelSpend || [];
    if (!spendModels.length) html.push(nodata());
    spendModels.forEach((mod) => {
      const cents = hasNum(mod.chargedCents) ? mod.chargedCents : mod.totalCents;
      html.push(`<div class="row">${who(mod.model)} ${who(mod.accountId || "")} ${showCents(cents, mod.source)}</div>`);
    });
    html.push(`</div>`);

    html.push(`<div class="panel pa-models-local-ai-code"><h2>// models · local ai code</h2>`);
    const ai = m.aiCode || [];
    if (!ai.length) html.push(nodata());
    const byModel = {};
    ai.forEach((row) => {
      const key = row.model || "unknown";
      if (!byModel[key]) byModel[key] = { records: 0, source: row.source };
      if (hasNum(row.records)) byModel[key].records += row.records;
    });
    const names = Object.keys(byModel).sort((a, b) => byModel[b].records - byModel[a].records);
    const totalAi = names.reduce((t, n) => t + byModel[n].records, 0);
    if (totalAi > 0) {
      html.push(`<div class="stack">${names.map((n) => `<span class="bg-c${hue(n)}" style="width:${(byModel[n].records / totalAi * 100).toFixed(2)}%" title="${esc(n)}"></span>`).join("")}</div>`);
    }
    names.forEach((name) => {
      const share = totalAi > 0 ? Math.max(1, Math.round(byModel[name].records / totalAi * 30)) : 0;
      html.push(`<div class="row">${who(name)} <span class="bar bg-c${hue(name)}" style="width:${share * 6}px"></span>${showCount(byModel[name].records, byModel[name].source, "chunks")}</div>`);
    });
    html.push(`</div>`);

    html.push(`<div class="panel pa-days"><h2>// days</h2>`);
    html.push(`<div class="dim">Days with no row were not measured. They are not zero.</div>`);
    const days = (m.days || []).slice().sort((a, b) => String(a.day).localeCompare(String(b.day)));
    if (!days.length) html.push(nodata());
    days.slice(-40).forEach((d) => {
      let detail = nodata();
      if (d.kind === "spend") detail = showCents(d.chargedCents, d.source);
      else if (d.kind === "commits") detail = showCount(d.commits, d.source, "commits");
      else if (d.kind === "chat") detail = showCount(d.chats, d.source, "chats");
      html.push(`<div class="row"><span class="dim">${esc(d.day)}</span> ${who(d.model || d.kind)} ${detail}</div>`);
    });
    html.push(`</div>`);

    if (m.pace && hasNum(m.pace.combinedUsedPercentPoints)) {
      const p = m.pace;
      html.push(`<div class="panel pa-pace"><h2>// pace</h2>`);
      html.push(`<div class="row">${showPct(p.combinedUsedPercentPoints, p.source)} <span class="dim">of ${esc(p.combinedCapacityPercentPoints)} percent-points across ${esc(p.accountsWithPercent)} measured account(s)</span></div>`);
      html.push(`<div class="dim">cycle end ${p.cycleEnd ? esc(p.cycleEnd) : "no data"}</div></div>`);
    } else {
      html.push(`<div class="panel pa-pace"><h2>// pace</h2>${nodata()}</div>`);
    }

    const ranked = CATALOG.slice().sort((a, b) => b.score - a.score);
    html.push(`<div class="panel pa-cost-performance"><h2>// cost × performance (catalog, not your usage)</h2>`);
    html.push(`<div class="src">Index = quality / $ per typical turn (20k in + 2k out). This table is a published price catalog. It is not a measurement from your account.</div>`);
    html.push(`<table class="grid"><thead><tr><th>model</th><th>pool</th><th>$/turn</th><th>q</th><th>q/$</th><th>tqdm</th></tr></thead><tbody>`);
    const maxScore = Math.max(...ranked.map((x) => x.score));
    ranked.forEach((row) => {
      html.push(`<tr><td>${esc(row.name)}</td><td class="dim">${esc(row.pool)}</td><td>${row.turn.toFixed(3)}</td><td>${row.q.toFixed(1)}</td><td>${row.score.toFixed(0)}</td><td>${tqdm((row.score / maxScore) * 100, 12)}</td></tr>`);
    });
    html.push(`</tbody></table></div>`);

    html.push(`<div class="panel pa-optimum-list"><h2>// optimum list</h2>`);
    html.push(`<table class="grid"><thead><tr><th>job</th><th>use</th><th>instead of</th><th>why</th></tr></thead><tbody>`);
    PICKS.forEach((p) => {
      html.push(`<tr><td class="pick">${esc(p.task)}</td><td>${esc(p.pick)}</td><td class="dim">${esc(p.alt)}</td><td class="dim">${esc(p.why)}</td></tr>`);
    });
    html.push(`</tbody></table></div>`);

    html.push(`<footer class="meta">generated ${esc(m.generatedAt)} · public aggregates only · no chat titles, message text, or emails</footer>`);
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
      boot.textContent = "$ cursor-mesh build\nerror: " + err.message;
    });
})();
