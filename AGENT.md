# Agent runbook — cursor-mesh

Follow this file when the user opens this repo in Cursor and asks you to set up, sync, or maintain multi-account Cursor history / usage / Pages.

Do **not** invent second architectures. This repo is the tool + public dashboard. Chat bodies and raw usage stay in a **separate private** remote (or local `~/.cursor-mesh/private` until that remote exists).

---

## Goals

1. Detect current Cursor account + machine from config (never hardcode handles in code).
2. Sample usage for the logged-in account; sync chats (cursaves) + allowlisted skills/rules.
3. Publish sanitized metrics to GitHub Pages from this repo.
4. Keep hourly auto-update running on each machine the user cares about.

Accounts (config only): `meysamaghili` (work), `alinkkh9`, `alinikkhahiyan`.  
Machines (config only): e.g. `ubuntu-work`, `mac-personal`.

---

## One-time: this machine

```bash
# 0) Clone (if not already)
git clone https://github.com/AliNikkhah2001/Cursor.git ~/src/Cursor
cd ~/src/Cursor

# 1) Tooling
curl -LsSf https://astral.sh/uv/install.sh | sh
export PATH="$HOME/.local/bin:$PATH"
uv tool install -e .
uv tool install git+https://github.com/Callum-Ward/cursaves.git

# 2) Config
cursor-mesh init
# Edit ~/.config/cursor-mesh/config.yaml:
#   - machines.<hostname>  (run: hostname)
#   - accounts[].match_email for EACH Cursor login
#   - public_pages_remote: https://github.com/AliNikkhah2001/Cursor.git
#   - public_dir: ~/src/Cursor
#   - pages_subdir: docs
#   - private_remote: <PRIVATE empty repo URL>   # REQUIRED before putting chat/skills in git

# 3) First cycle
cursor-mesh status
cursor-mesh tick
```

### Push auth for this public repo

HTTPS push needs a GitHub credential (SSH to github.com:22 may be blocked on some networks).

```bash
# Option A — personal access token (repo scope), once:
git -C ~/src/Cursor push -u origin main
# username: <github username>
# password: <PAT>

# Option B — gh
# install gh, then: gh auth login
# gh auth setup-git
# git -C ~/src/Cursor push -u origin main
```

After the first successful push, enable **Settings → Pages → Deploy from branch `main` → folder `/docs`**.

### Config remotes (required shape)

```yaml
public_pages_remote: https://github.com/AliNikkhah2001/Cursor.git
# Pages are published into the local public_dir then pushed to this repo's `docs/`
# (see `cursor-mesh publish`).

private_remote: git@github.com:YOU/cursor-mesh-private.git   # must be PRIVATE
```

If `private_remote` is empty, keep using local `~/.cursor-mesh/private` only — never push chat snapshots to this public repo.

---

## Every Cursor account switch (same OS user)

No re-clone. User signs into the other Cursor account, then:

```bash
cursor-mesh status    # must show the new handle via match_email
cursor-mesh tick      # or wait for watch/timer
```

If status shows `(unmatched)`, set `match_email` for that account in config (email from `cursorAuth/cachedEmail`).

---

## New machine (Mac or another Ubuntu)

1. Clone **this** repo (tool + Pages source).
2. Install uv, `uv tool install -e .`, install cursaves.
3. `cursor-mesh init` — add **this** hostname under `machines:`.
4. Set the same `public_pages_remote` / `private_remote` as other machines.
5. `cursor-mesh tick` then enable hourly auto-update (below).

---

## Hourly auto-update (do this on each machine)

Prefer a logged-in desktop session (keyring/D-Bus needed to decrypt Cursor tokens).

**Option A — foreground**

```bash
cursor-mesh watch
# uses poll_interval_minutes from config (default 60)
```

**Option B — Linux systemd --user**

```bash
mkdir -p ~/.config/systemd/user
cp examples/cursor-mesh.service examples/cursor-mesh.timer ~/.config/systemd/user/
systemctl --user daemon-reload
systemctl --user enable --now cursor-mesh.timer
systemctl --user list-timers | grep cursor-mesh
```

**Option C — macOS launchd**

Edit `examples/macos-launchd.plist` paths, then:

```bash
cp examples/macos-launchd.plist ~/Library/LaunchAgents/com.cursor-mesh.tick.plist
launchctl load ~/Library/LaunchAgents/com.cursor-mesh.tick.plist
```

Each successful tick should refresh Pages `lastUpdated` for that account × machine.

---

## GitHub Pages

- Site content lives in `docs/` at repo root after publish (static `index.html`, `app.js`, `style.css`, `metrics.json`).
- On GitHub: Settings → Pages → Deploy from branch `main` → folder `/docs`.
- Public metrics only: handles, percents, models, last-updated. No chat bodies, emails, or tokens.
- Dashboard must show: dashboard clock, last updated per account, per machine, and account×machine last-seen.

Publish command the agent should run after sampling:

```bash
cursor-mesh publish
# or full: cursor-mesh tick
```

If push fails (auth), ask the user for HTTPS token or SSH key — do not put secrets in the repo.

---

## Commands cheat-sheet

| Command | When |
|--------|------|
| `cursor-mesh status` | Verify hostname + logged-in account match config |
| `cursor-mesh sample` | Usage only for current login |
| `cursor-mesh pace` | Weekly combined quota / category shares |
| `cursor-mesh sync` | Chats + skills/rules |
| `cursor-mesh publish` | Build/push public `docs/` metrics |
| `cursor-mesh tick` | sample + sync + publish once |
| `cursor-mesh watch` | Repeat tick on interval |

---

## Privacy / safety (non-negotiable)

- Never commit `~/.config/Cursor/**/state.vscdb`, access tokens, or MCP OAuth secrets.
- Never push chat JSON / raw usage to `AliNikkhah2001/Cursor` (public).
- `publish` must fail if secret-shaped strings appear in `metrics.json`.
- Prefer private remote for: `usage/reports`, `dotcursor/`, cursaves snapshots.

---

## Troubleshooting

| Symptom | Fix |
|--------|-----|
| Hostname unconfigured | Add `machines.<hostname>` from `hostname` |
| Account unmatched | Fill `match_email` for that Cursor login |
| Token decrypt fails (Linux) | Unlock session keyring; optional `libsecret-tools`; run from GUI session |
| Pages stale | Run `tick` on a machine; confirm Pages source is `/docs` on `main` |
| No chats exported | cursaves only sees classic composer DB chats; usage/skills still sync |
| Push rejected | Configure git credentials for github.com/AliNikkhah2001/Cursor.git |

---

## Agent checklist (copy when finishing a setup)

- [ ] `uv tool install -e .` and `cursaves` installed  
- [ ] Config has this hostname + all three accounts’ `match_email` as known  
- [ ] `public_pages_remote` → `https://github.com/AliNikkhah2001/Cursor.git`  
- [ ] `private_remote` set to a **private** repo (or user accepted local-only)  
- [ ] `cursor-mesh status` shows known machine + account  
- [ ] `cursor-mesh tick` succeeded  
- [ ] Hourly timer/watch enabled  
- [ ] GitHub Pages set to `/docs` on `main`  
- [ ] Dashboard shows last-updated for this account/machine  
