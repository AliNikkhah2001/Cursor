(function () {
  const boot = document.getElementById("boot");
  const out = document.getElementById("out");

  function esc(s) {
    return String(s ?? "").replace(/[&<>"']/g, (c) => ({
      "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"
    }[c]));
  }

  function bar(pct, cls) {
    const w = Math.max(0, Math.min(100, Number(pct) || 0));
    const width = Math.round(w * 1.6);
    return `<span class="bar ${cls || ""}" style="width:${width}px"></span><span class="dim">${w.toFixed(1)}%</span>`;
  }

  function statusClass(s) {
    if (s === "over") return "bad";
    if (s === "on_pace") return "warn";
    return "ok";
  }

  function ago(iso) {
    if (!iso) return "never";
    const t = Date.parse(iso);
    if (Number.isNaN(t)) return esc(iso);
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

  function render(m) {
    const show = new Set(m.show || ["accounts", "machines", "categories", "models", "pace"]);
    let html = "";

    html += `<div class="panel"><h2>// dashboard clock</h2>`;
    html += `<div class="row">pages built   ${stamp(m.lastUpdated || m.generatedAt)}</div>`;
    html += `<div class="dim">auto-refresh when machines run cursor-mesh tick / watch</div></div>`;

    if (show.has("pace") && m.pace) {
      const p = m.pace;
      html += `<div class="panel"><h2>// combined weekly pace</h2>`;
      html += `<div class="row">days left     ${esc(p.daysLeft)}</div>`;
      html += `<div class="row">combined rem  ${esc(p.combinedRemaining)} / ${esc(p.combinedCapacity)} pct-pts</div>`;
      html += `<div class="row">daily allow   ${esc(p.dailyAllowance)} pct-pts/day</div>`;
      html += `<div class="dim">cycle end     ${esc(p.cycleEnd)}</div></div>`;
    }

    if (show.has("accounts")) {
      html += `<div class="panel"><h2>// accounts</h2>`;
      (m.accounts || []).forEach((a) => {
        const used = a.plan?.totalPercentUsed ?? a.plan?.autoPercentUsed ?? 0;
        const stale = a.stale || !a.lastUpdated;
        html += `<div class="row">${bar(used)} <span class="ok">${esc(a.handle)}</span> ` +
          `<span class="dim">[${esc(a.role)}]</span>` +
          (stale ? ` <span class="bad">no sample yet</span>` : ` <span class="dim">@ ${esc(a.machineId)}</span>`) +
          `</div>`;
        html += `<div class="dim">    last updated  ${stamp(a.lastUpdated || a.sampledAt)}</div>`;
        if (!stale) {
          html += `<div class="dim">    auto=${esc(a.plan?.autoPercentUsed)}  api=${esc(a.plan?.apiPercentUsed)}  ` +
            `cycle=${esc(a.plan?.billingCycleEnd)}</div>`;
        }
      });
      if (!(m.accounts || []).length) html += `<div class="dim">(no samples yet — run cursor-mesh sample)</div>`;
      html += `</div>`;
    }

    if (show.has("machines")) {
      html += `<div class="panel"><h2>// machines</h2>`;
      (m.machines || []).forEach((mach) => {
        html += `<div class="row"><span class="ok">${esc(mach.machineId)}</span> ` +
          `<span class="dim">${esc(mach.label)}</span></div>`;
        html += `<div class="dim">    last updated  ${stamp(mach.lastUpdated)}</div>`;
        html += `<div class="dim">    accounts=${esc((mach.accounts || []).join(","))}  samples=${esc(mach.samples)}</div>`;
        const by = mach.byAccount || {};
        Object.keys(by).sort().forEach((handle) => {
          html += `<div class="dim">      · ${esc(handle)}  ${stamp(by[handle])}</div>`;
        });
      });
      if (!(m.machines || []).length) html += `<div class="dim">(none)</div>`;
      html += `</div>`;
    }

    if ((m.lastSeen || []).length) {
      html += `<div class="panel"><h2>// last seen (account × machine)</h2>`;
      m.lastSeen.forEach((row) => {
        html += `<div class="row"><span class="ok">${esc(row.handle)}</span> ` +
          `<span class="dim">on ${esc(row.machineId)}</span>  ${stamp(row.lastUpdated)}</div>`;
      });
      html += `</div>`;
    }

    if (show.has("categories") && m.pace?.categories) {
      html += `<div class="panel"><h2>// categories</h2>`;
      Object.entries(m.pace.categories).forEach(([name, c]) => {
        html += `<div class="row"><span class="${statusClass(c.status)}">${esc(name)}</span> ` +
          `share=${(c.share * 100).toFixed(0)}% allow/day=${esc(c.dailyAllowance)} ` +
          `burned=${esc(c.burnedToday)} <span class="${statusClass(c.status)}">[${esc(c.status)}]</span></div>`;
      });
      html += `</div>`;
    }

    if (show.has("models")) {
      html += `<div class="panel"><h2>// models</h2>`;
      (m.models || []).slice(0, 12).forEach((mod) => {
        html += `<div class="row">${esc(mod.model)}  cents=${esc(mod.cents)}  tokens=${esc(mod.tokens)}</div>`;
      });
      if (!(m.models || []).length) html += `<div class="dim">(no model breakdown yet)</div>`;
      html += `</div>`;
    }

    if (m.recent && m.recent.length) {
      html += `<div class="panel"><h2>// recent chats (titles only)</h2>`;
      m.recent.slice(0, 12).forEach((r) => {
        html += `<div class="row">[${esc(r.category)}] ${esc(r.title)} ` +
          `<span class="dim">${esc(r.projectId)} ${esc(r.exportedAt)}</span></div>`;
      });
      html += `</div>`;
    }

    html += `<footer class="meta">generated ${esc(m.generatedAt)} · public aggregates only · no chat bodies · reload page to refresh</footer>`;
    out.innerHTML = html;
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
      boot.textContent =
        "$ cursor-mesh status --public\n" +
        "error: could not load metrics.json (" + err.message + ")\n" +
        "hint: run `cursor-mesh tick` on a machine, then enable GitHub Pages on /docs or root.";
    });
})();
