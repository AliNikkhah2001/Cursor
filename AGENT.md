# Agent runbook — cursor-mesh

You are setting up or maintaining **this repo** on a machine that has Cursor installed. Follow every step in order. Do not invent a second sync system. Do not commit tokens, `state.vscdb`, or chat bodies.

Public site (already enabled, `/docs` on `main`): https://alinikkhah2001.github.io/Cursor/  
Repo: https://github.com/AliNikkhah2001/Cursor.git

---

## What “0%” means (read this before debugging the dashboard)

The page shows two different zeros. Do not treat them as the same bug.

| What you see | Meaning |
|--------------|---------|
| **no sample** next to `meysamaghili` or `alinikkhahiyan` | That Cursor login has never run `cursor-mesh tick` on any machine. The tool only reads the account **currently signed into Cursor** on **this OS user**. Switch accounts, then tick. |
| **0%** on `alinkkh9` with a last-updated time and the line “You've used 0% of your included total usage” | Cursor’s own `GET https://cursor.com/api/usage-summary` returned `totalPercentUsed: 0`, `used: 0`, `remaining` equal to `limit`. The dashboard is repeating the API. It is not a failed bar. |
| Category / project / model bars empty or flat | No spend has been attributed yet. Project bars are chat message counts, not dollars. Model bars need aggregated usage events; an empty event list leaves the catalog only. |

Confirm with:

```bash
cursor-mesh status
cursor-mesh sample --no-push
# look for total=…% auto=…% api=…%
```

If the API says 0% while the Cursor Settings usage UI shows usage, say so — the endpoint or field may have changed. Do not hardcode a fake percent.

---

## Accounts and machines (config, not code)

Three Cursor logins, same OS-user pattern on each computer. Handles stay in `~/.config/cursor-mesh/config.yaml` only.

| id | handle | role | match_email |
|----|--------|------|-------------|
| work-shared | meysamaghili | work | fill after logging into that account |
| personal-a | alinkkh9 | personal | `alinkkh9@gmail.com` (known on the Ubuntu box) |
| personal-b | alinikkhahiyan | personal | fill after logging into that account |

Known machine so far:

| hostname | id | label |
|----------|----|-------|
| `ali-LOQ-16IRH8` | `ubuntu-work` | Ubuntu work |
| `Ali-Nikkhah-10.local` | `mac-personal` | Mac personal |

`id` values `ubuntu-work` and `mac-personal` are what the dashboard shows.

---

## One-time setup on a new machine

### 1. Clone the public repo (tool + Pages)

```bash
mkdir -p ~/src
git clone https://github.com/AliNikkhah2001/Cursor.git ~/src/Cursor
cd ~/src/Cursor
git checkout main
git pull --rebase origin main
```

If `git pull` / `git push` asks for a password, stop and ask the user for a GitHub PAT (repo scope) or `gh auth login`. Never write the token into a file in this repo. SSH to `github.com:22` may time out; HTTPS is the path that has worked.

### 2. Install the CLIs

```bash
curl -LsSf https://astral.sh/uv/install.sh | sh
export PATH="$HOME/.local/bin:$PATH"
# login shells already add ~/.local/bin via ~/.profile
uv tool install -e ~/src/Cursor
uv tool install git+https://github.com/Callum-Ward/cursaves.git
cursor-mesh --version
cursaves --help | head -2
```

Linux token decrypt uses the session keyring (D-Bus). Run these commands from a **graphical login**, not a headless SSH session without `DBUS_SESSION_BUS_ADDRESS`. Optional: `sudo apt install libsecret-tools`. macOS reads the Keychain item `Cursor Safe Storage` (account `Cursor Key` on current builds; `v10` blobs, 1003 PBKDF2 iterations). The user runs the first `cursor-mesh sample`/`tick` themselves and clicks **Always Allow** on the Keychain prompt; agents must not read that key.

### 3. Config

```bash
cursor-mesh init          # writes ~/.config/cursor-mesh/config.yaml if missing
hostname                  # this exact string is the machines: key
```

Edit `~/.config/cursor-mesh/config.yaml` so it contains at least:

```yaml
poll_interval_minutes: 60
private_remote: ""    # set when the user gives a PRIVATE repo URL
public_pages_remote: "https://github.com/AliNikkhah2001/Cursor.git"
pages_subdir: docs
private_dir: ~/.cursor-mesh/private
public_dir: ~/src/Cursor
cursaves_home: ~/.cursaves

machines:
  THIS_HOSTNAME:
    id: ubuntu-work          # or mac-personal
    label: "Ubuntu work"     # or "Mac personal"
  # keep previously known hosts; do not delete ali-LOQ-16IRH8 if you copy a config

accounts:
  - id: work-shared
    handle: meysamaghili
    role: work
    match_email: ""
  - id: personal-a
    handle: alinkkh9
    role: personal
    match_email: "alinkkh9@gmail.com"
  - id: personal-b
    handle: alinikkhahiyan
    role: personal
    match_email: ""

categories:
  work: { share: 0.50 }
  personal: { share: 0.30 }
  research: { share: 0.20 }
```

`cursor-mesh init` on a machine that already has a config must **not** be re-run with `--force` (that wipes emails and remotes).

### 4. Prove identity before the first tick

```bash
cursor-mesh status
```

Required output:

- `machine:` is `ubuntu-work` or `mac-personal`, not `(unconfigured)`
- `account:` is a handle, not `(unmatched)`
- `email:` matches that account’s `match_email`

If unmatched, read the email only (do not print tokens):

```bash
python3 - << 'PY'
import sqlite3
from pathlib import Path
import platform
home = Path.home()
base = home / "Library/Application Support/Cursor/User" if platform.system()=="Darwin" else home / ".config/Cursor/User"
db = base / "globalStorage/state.vscdb"
con = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
row = con.execute("SELECT value FROM ItemTable WHERE key='cursorAuth/cachedEmail'").fetchone()
print(row[0] if row else "NO EMAIL")
PY
```

Put that string in the matching account’s `match_email`, then `cursor-mesh status` again.

### 5. First cycle and push

```bash
cd ~/src/Cursor && git pull --rebase origin main
cursor-mesh tick
cd ~/src/Cursor && git status && git push origin main
```

`tick` samples the **current** login, syncs chats/skills into the private store, and writes `~/src/Cursor/docs/` (`metrics.json` + the static page). Push updates GitHub Pages. Pages is already set to branch `main`, folder `/docs`. Do not turn that off.

### 6. Hourly updates (each machine, desktop session)

Pick one:

```bash
# foreground
cursor-mesh watch
```

```bash
# Linux
mkdir -p ~/.config/systemd/user
cp ~/src/Cursor/examples/cursor-mesh.service ~/src/Cursor/examples/cursor-mesh.timer ~/.config/systemd/user/
systemctl --user daemon-reload
systemctl --user enable --now cursor-mesh.timer
systemctl --user list-timers | grep cursor-mesh
```

```bash
# macOS — edit the ProgramArguments path in the plist first
cp ~/src/Cursor/examples/macos-launchd.plist ~/Library/LaunchAgents/com.cursor-mesh.tick.plist
launchctl load ~/Library/LaunchAgents/com.cursor-mesh.tick.plist
```

The systemd unit runs `cursor-mesh tick`. That only publishes if `public_dir` is `~/src/Cursor` and git can push. If push fails, the local `docs/` still updates; fix credentials and push.

---

## Switching Cursor account on the same machine

No reinstall and no new clone.

1. User signs into the other Cursor account in the app and waits until the window is usable (so `cursorAuth/cachedEmail` updates).
2. `cursor-mesh status` must show the new handle. If not, set `match_email` from the snippet above.
3. `cursor-mesh tick` then `git -C ~/src/Cursor push origin main`.

Each account appears on the dashboard only after a successful tick **while that account is logged in**. One tick never fills all three.

---

## Private data vs this public repo

| Data | Where |
|------|--------|
| Dashboard, `metrics.json`, this code | Public: `AliNikkhah2001/Cursor`, folder `docs/` |
| Usage report JSON (includes email), skills, rules, chat snapshots | `~/.cursor-mesh/private` and `~/.cursaves` — **private remote only** |

`private_remote` is still empty until the user creates a **private** empty GitHub repo and pastes the URL into config. Until then, do not push `~/.cursor-mesh` or `~/.cursaves` anywhere. Never copy chat snapshots or `state.vscdb` into `~/src/Cursor`.

When a private remote exists:

```yaml
private_remote: https://github.com/YOU/cursor-mesh-private.git
```

On every machine, before `tick`, pull that private repo so usage reports from other machines are not dropped when this machine publishes. Today `tick` writes reports locally and publishes whatever is in `usage/latest` on **this** disk. A second machine that publishes without those files will replace the public metrics with only its own sample. After the private remote exists, merge `usage/latest` from it before `cursor-mesh publish`.

---

## Multi-machine sync (conflict-free)

- Each machine writes **only** `docs/reports/<machineId>__<accountId>.json` (sanitized). Two machines never edit the same report file.
- `docs/metrics.json` is generated from **all** files in `docs/reports/` (plus this disk's private latest). It is never hand-merged.
- `cursor-mesh publish` / `tick`: fetch, drop local generated-only commits (`docs/` only), `reset --keep origin/main`, write own report, rebuild `metrics.json`, commit, push. Retries 3x on a push race.
- If main can't be updated cleanly (real local code commits, dirty tree, offline), it pushes to `machine/<machineId>` and prints a warning. Merge that via PR; if `docs/metrics.json` conflicts, take either side and run `cursor-mesh publish`, which regenerates it.
- Code changes go through PRs, never straight to `main`. Publishing only pushes when the checkout is on `main`.
- Old samples are no longer lost when another machine/account publishes: they stay in `docs/reports/` until that pair samples again.

---

## Commands

| Command | Effect |
|---------|--------|
| `cursor-mesh status` | Hostname, email, matched account. Safe to run anytime. |
| `cursor-mesh sample` | One usage-summary call for the logged-in account. |
| `cursor-mesh pace` | Weekly allowance from samples on disk. |
| `cursor-mesh sync chats` | cursaves push/pull. |
| `cursor-mesh sync dotcursor` | Allowlisted skills/rules into the private store. |
| `cursor-mesh publish` | Rebuild `docs/` and push if `public_pages_remote` is set. |
| `cursor-mesh tick` | sample + chat sync + skills + publish. |
| `cursor-mesh watch` | `tick` every `poll_interval_minutes`. |

---

## Privacy

- Do not commit access tokens, refresh tokens, `cursor-safe-storage` blobs, or `state.vscdb`.
- Do not put chat message bodies in `docs/` or this public repo.
- `publish` refuses `metrics.json` if it contains emails, home paths, or JWT-shaped strings.
- If the user pastes a GitHub PAT in chat, use it only for that push and tell them to revoke it.

---

## Troubleshooting

| Symptom | What to do |
|---------|------------|
| `(unconfigured)` machine | Add `machines.<output of hostname>` |
| `(unmatched)` account | Set `match_email` to `cursorAuth/cachedEmail` |
| `no sample` on the site | That login has not ticked yet |
| `0%` with a timestamp and “You've used 0%…” | API result, not a UI bug |
| Token decrypt error | GUI session, unlocked keyring / Keychain |
| `could not read Username` on push | Ask for a PAT or `gh auth login`; do not store it in the repo |
| Pages not updating | Confirm commit is on `main` and Pages source is `/docs` |
| No chats in cursaves | This Cursor build may store agent threads outside the composer DB cursaves reads. Usage sampling still works. |
| Second machine wiped other accounts from the chart | It published before it had their report files. Restore from the previous `metrics.json` commit, then only publish after merging `usage/latest`. |

---

## Done checklist

- [ ] `~/src/Cursor` on `main`, clean `git pull`
- [ ] `cursor-mesh` and `cursaves` on `PATH`
- [ ] `~/.config/cursor-mesh/config.yaml` has this hostname, all three accounts, `public_dir: ~/src/Cursor`, `pages_subdir: docs`, `public_pages_remote` set
- [ ] `cursor-mesh status` shows a known machine and the logged-in handle
- [ ] `cursor-mesh tick` exits 0
- [ ] `git push origin main` succeeded
- [ ] https://alinikkhah2001.github.io/Cursor/ shows this account’s **last updated** time (0% is OK if the API says 0%)
- [ ] Hourly `watch` or systemd/launchd is enabled in a desktop session
- [ ] User told that the other two accounts stay “no sample” until each is logged in and ticked
