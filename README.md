# Cursor mesh

Multi-machine Cursor usage sync. Each machine writes only its own folder. GitHub Actions builds the public page from those folders, so two checkouts cannot overwrite each other's numbers.

**Agents: read [`AGENT.md`](AGENT.md) and follow it.**

## Setup

```bash
git clone https://github.com/AliNikkhah2001/Cursor.git ~/src/Cursor
cd ~/src/Cursor
uv tool install -e .
cursor-mesh init
# edit ~/.config/cursor-mesh/config.yaml — hostname, account match_email, public_dir
```

Linux token decrypt needs a graphical session (the login keyring). On macOS the first sample needs the Keychain prompt for `Cursor Safe Storage`; the account is `Cursor Key`.

## What to run

On each machine, while the Cursor account you want to record is signed in:

```bash
cursor-mesh doctor
cursor-mesh tick
```

`doctor` prints whether the access token and the cached Cursor email are the same account, the HTTP status and response shape of each usage endpoint, and the computed percent and spend. It does not print tokens or full email addresses.

`tick` fetches usage, writes `data/<account>/<machine>/`, commits that folder, rebases, and pushes. If a push race keeps failing it pushes `machine/<machine-id>` and prints a warning.

Hourly and automatic: see **Automatic sync** below (`cursor-mesh install-timer`).

## Automatic sync (hourly, hands-off)

`cursor-mesh run` is the whole cycle, built to be called by a timer:

1. `tick`: usage, local stats, chat export, push the public and private repos (Cursor may stay open).
2. Pull what other machines and accounts merged into the private repo.
3. Import it, **only when that is safe**:
   - **Cursor closed**: imports straight away (backup first, add-only, newer wins, the older copy is kept).
   - **Cursor open, nothing pending**: does nothing, never prompts.
   - **Cursor open, N chats pending**: a dialog asks *"Cursor Mesh has N new chats to import. Close Cursor to sync?"* with **[Close Cursor & Sync]** and **[Later]**.
     - *Close Cursor & Sync*: Cursor is asked to quit politely (macOS: `tell application "Cursor" to quit`; Linux: SIGTERM). The tool waits up to `import_quit_timeout_seconds` and **never** force-kills. Then it imports and reopens Cursor. If Cursor will not quit, nothing is imported and the next run tries again.
     - *Later*: skipped; no new prompt for `import_prompt_backoff_hours` (default 3).
     - *No answer* within `import_prompt_timeout_seconds` (default 120): skipped; the next run asks again.
   - **Linux**: `zenity --question` if installed, else `notify-send` (a notice only, import waits), else the run logs it and skips.
4. `status.json` records `pendingImport`, `importState` and the totals; the page shows them.

Only one `run` at a time (lock file). Failures never block the export.

Install the hourly job (writes the file, backs up an old one, loads it):

```bash
cursor-mesh install-timer          # macOS: ~/Library/LaunchAgents/com.cursor-mesh.tick.plist (launchd)
                                   # Ubuntu: ~/.config/systemd/user/cursor-mesh.{service,timer}
cursor-mesh run --no-import        # one cycle by hand, export only
```

macOS: logs go to `~/Library/Logs/cursor-mesh.log` and `.err`; the job is limited to the GUI session so the dialog can appear. Check with `launchctl print gui/$(id -u)/com.cursor-mesh.tick`, fire once with `launchctl kickstart gui/$(id -u)/com.cursor-mesh.tick`.

Ubuntu: needs a desktop session for the keyring and the prompt. The unit sets `DISPLAY=:0` and the user D-Bus address; on Wayland-only setups edit it to `WAYLAND_DISPLAY`. Install `zenity` (`sudo apt install zenity`) for the two-button prompt. Run `loginctl enable-linger $USER` only if you want export (not prompts) when logged out. Check with `systemctl --user list-timers cursor-mesh.timer` and `journalctl --user -u cursor-mesh`.

Config (all optional) in `~/.config/cursor-mesh/config.yaml`:

```yaml
auto_import: true                   # false: never import automatically, only report pending
import_prompt_backoff_hours: 3      # quiet time after Later
import_prompt_timeout_seconds: 120  # dialog gives up (and retries next run)
import_quit_timeout_seconds: 60     # wait for Cursor to quit
reopen_cursor: true                 # reopen Cursor after an import it closed
```

### The page

Colors are per name: an account or machine has the same color everywhere (rings, tags, charts); models get one color each in the stacked charts; status uses green (ok), amber (warn: pending import, deferred), red (failed). Light and dark follow the system setting.

## Folder layout

Machines write only:

```
data/<account>/<machine>/
  usage.json           latest plan sample (percent, cents, billing cycle)
  usage-history.jsonl  one JSON line per sample
  events.json          model, token, and spend totals from the API
  local-stats.json     AI-written code per model per day, commits, chat counts
  chats.json           chat counts and metadata (no titles, no message text)
  projects.json
```

Missing measurements are stored as null. The page shows **no data** for those. A stored `0` is a real zero from that source. Every number is tagged `api`, `local`, or `manual`.

`cursor-mesh build` reads every `data/*/*/` folder and writes a local `site/` preview. Machines do not commit `site/` or an aggregate. Actions runs the same build on pushes to `data/**` and on a schedule, then deploys with the GitHub Pages actions.

## Usage numbers

`GET /api/usage-summary` can report `used: 0` and `totalPercentUsed: 0` on a premium plan while the dashboard shows real usage. The collector prefers `POST /api/dashboard/get-current-period-usage` (and the Connect `GetCurrentPeriodUsage` call), then aggregated and filtered usage events for model spend. Summary zeros are not displayed unless the current-period endpoint also reports zero. Endpoint errors are stored and printed; they are not replaced with an empty success.

If spend still cannot be read, put the figures you can see in Settings → Usage into `~/.cursor-mesh/manual-usage.json`. The collector tags those fields `manual` and does not overwrite an API value. See [`examples/cursor-manual-usage.mdc`](examples/cursor-manual-usage.mdc).

User API keys (`crsr_…`) cannot read plan usage. Headless events returned by the dashboard are included when that call works. Otherwise set `apiKeySpendCents` in the manual file.

## Pages setting

Repository **Settings → Pages → Build and deployment → Source: GitHub Actions**. The workflow is `.github/workflows/pages.yml`.

## Privacy

This repo is public. `cursor-mesh scan` (and CI) fails if `data/` contains an email address, a token, or a secret-like string. Do not commit chat titles, message text, raw API bodies, or file contents.


## Chat and project sync (two-way, private)

Full chats never go to this public repo. They go to the **private** repo
[`AliNikkhah2001/cursor-mesh-private`](https://github.com/AliNikkhah2001/cursor-mesh-private):

| Path in the private repo | What |
|---|---|
| `chats/<account>/<composerId>.json.gz` | one chat: composerData, messages (bubbles), header pages, checkpoints, content blobs |
| `chats/<account>/<composerId>.meta.json` | title, times, message count, source machine, project key |
| `chats/<account>/<id>.conflict-<machine>-<ms>.json.gz` | the older local copy, kept when a newer copy replaced it |
| `projects.json` | project key (git remote, else folder name) → name, remote, path on each machine |

- `cursor-mesh tick` exports this machine's chats (read-only, Cursor may stay open), pushes the private repo, and reports how many chats from other machines wait to be imported.
- `cursor-mesh chats status` lists what would be imported and where.
- `cursor-mesh chats import --apply` writes them into Cursor. It **refuses while Cursor is running**, checks free disk, copies `state.vscdb` to `~/.cursor-mesh/backups/` first (never pruned), only adds chats or replaces one with a newer copy, rewrites the old project path to the local one, and registers each chat in the local workspace.
- Project mapping order: `project_paths` in config → this machine's path in `projects.json` → a local folder with the same git remote → a local folder with the same name → a holding folder (`holding_dir`, default `~/CursorMesh/holding/<project>`).
- Conflict rule: newest `lastUpdatedAt` wins; the older copy is kept as a `.conflict-` file and in git history. Nothing is deleted.
- Not synced: agent state blobs (`agentKv:blob:*`, 7.6 GB on the Mac). Imported chats show their messages; to continue an imported agent run, send a new message.
- Public page: counts and stats only (no chat titles, no message text, no emails). `cursor-mesh scan` runs in CI.

## Setup — Ubuntu (`ali-LOQ-16IRH8` → `ubuntu-work`)

This section is the machine-specific runbook for the LOQ Ubuntu box. Agents and humans should follow it in order. It records what worked on 2026-12-13 for the **meysamaghili** (`work-shared`) login, including holding-dir mapping, private chat push, hourly timer, and GitHub Pages quota proof.

Public page: https://alinikkhah2001.github.io/Cursor/  
Public data folder written by this machine: `data/work-shared/ubuntu-work/`  
Private chats: [`AliNikkhah2001/cursor-mesh-private`](https://github.com/AliNikkhah2001/cursor-mesh-private)

### Prerequisites

- Graphical desktop session (GNOME/Wayland or X11). Token decrypt uses the login keyring over D-Bus; a headless SSH shell without `DBUS_SESSION_BUS_ADDRESS` will fail.
- Cursor signed in as the account you want to sample (folder label comes from the **access token**, matched via `match_email`).
- `gh` authenticated to an account that can push both the public and private repos (`gh auth login` or a PAT with `repo` scope). Do not store the PAT inside this repo.
- `zenity` for the two-button import prompt (`sudo apt install zenity`). Without it, pending imports are only logged / notified and wait for a later closed-Cursor run.

### One-time install

```bash
mkdir -p ~/src ~/CursorMesh/holding
cd ~/src
git clone https://github.com/AliNikkhah2001/Cursor.git || (cd Cursor && git pull --ff-only)
curl -LsSf https://astral.sh/uv/install.sh | sh
export PATH="$HOME/.local/bin:$PATH"
uv tool install --force -e ~/src/Cursor
uv tool install --force git+https://github.com/Callum-Ward/cursaves.git   # optional legacy helper
sudo apt install -y zenity libsecret-tools
gh auth status || gh auth login
gh auth setup-git
cursor-mesh --version   # expect 0.2.x+
```

If `~/.cursor-mesh/private` already exists from an older empty/local-only init, **move it aside** (do not delete):

```bash
mv ~/.cursor-mesh/private ~/.cursor-mesh/private.bak-$(date +%Y%m%d_%H%M%S)
```

`cursor-mesh run` / `tick` will then clone `private_remote` into `~/.cursor-mesh/private`.

Set a **repo-local** git identity on both checkouts so commits succeed (do not put tokens here):

```bash
git -C ~/src/Cursor config user.name "Your Name"
git -C ~/src/Cursor config user.email "you@example.com"
# After the private clone exists:
git -C ~/.cursor-mesh/private config user.name "Your Name"
git -C ~/.cursor-mesh/private config user.email "you@example.com"
```

### Config map (Ubuntu)

`cursor-mesh init` once if `~/.config/cursor-mesh/config.yaml` is missing. **Never** `init --force` on a machine that already has emails/remotes filled in.

Minimum Ubuntu values:

```yaml
poll_interval_minutes: 60
auto_import: true
import_prompt_backoff_hours: 3
import_prompt_timeout_seconds: 120
import_quit_timeout_seconds: 60
reopen_cursor: true

private_remote: "https://github.com/AliNikkhah2001/cursor-mesh-private.git"
public_pages_remote: "https://github.com/AliNikkhah2001/Cursor.git"
public_dir: ~/src/Cursor
private_dir: ~/.cursor-mesh/private
holding_dir: ~/CursorMesh/holding

machines:
  ali-LOQ-16IRH8:                # exact output of: hostname
    id: ubuntu-work
    label: "Ubuntu work"
  Ali-Nikkhah-10.local:          # keep Mac host so dashboards stay consistent
    id: mac-personal
    label: "Mac personal"

accounts:
  - id: work-shared
    handle: meysamaghili
    role: work
    match_email: "meysamaghili533@gmail.com"   # fill from cursorAuth/cachedEmail
  - id: personal-a
    handle: alinkkh9
    role: personal
    match_email: "alinkkh9@gmail.com"
  - id: personal-b
    handle: alinikkhahiyan
    role: personal
    match_email: ""

# Project name / key → folder on THIS machine.
# Missing projects land under holding_dir/<name> when chats are imported.
project_paths:
  "Intro": /home/ali/CursorMesh/holding/Intro
  "IMPERIUM": /home/ali/CursorMesh/holding/IMPERIUM
  "Chatbot_production_v1": /home/ali/CursorMesh/holding/Chatbot_production_v1
  "git:github.com/alinikkhah2001/imperium": /home/ali/CursorMesh/holding/IMPERIUM
  "MSc_Fall_2026": /home/ali/Documents/university
  "SPML_40816": /home/ali/Documents/university/courses/SPML_40816
  "MLT_40718": /home/ali/Documents/university/courses/MLT_40718
  "DGM-HW1": /home/ali/Documents/university/courses/DGM_25855
  "DGM_25855": /home/ali/Documents/university/courses/DGM_25855
  "MSc University Archive": /home/ali/Documents/AI_MSc
  "Fall 2026": /home/ali/Documents/AI_MSc/semesters/MSc_Fall_2026
```

Holding dir purpose: Mac-only trees (Intro, IMPERIUM, Chatbot, …) are not cloned on Ubuntu. Imported chats for those keys are rewritten to `~/CursorMesh/holding/<project>` so nothing is dropped. Remap a key to a real clone later by editing `project_paths` and re-importing is not required for already-imported chats (path is fixed at import time).

### First cycle and proof

```bash
export PATH="$HOME/.local/bin:$PATH"
export DISPLAY="${DISPLAY:-:0}"
export DBUS_SESSION_BUS_ADDRESS="${DBUS_SESSION_BUS_ADDRESS:-unix:path=/run/user/$(id -u)/bus}"

cd ~/src/Cursor && git pull --rebase origin main
cursor-mesh doctor                 # must print: token vs cached email: match
cursor-mesh run                    # tick + private pull/push + import-when-safe
cursor-mesh chats status           # lists Mac chats that would import
cursor-mesh install-timer          # systemd --user hourly unit
cursor-mesh scan                   # must be clean on data/
```

Proof checklist used on this box:

| Check | Expected |
|-------|----------|
| `cursor-mesh doctor` | `match`, account `meysamaghili`, endpoints HTTP 200 |
| `data/work-shared/ubuntu-work/` | `usage.json`, `usage-history.jsonl`, `events.json`, `local-stats.json`, `chats.json`, `projects.json`, `status.json` |
| Public push | commit message like `data: data/work-shared/ubuntu-work …` on `main` |
| Pages workflow | `.github/workflows/pages.yml` run **success** after the data push |
| Live metrics | https://alinikkhah2001.github.io/Cursor/metrics.json includes `meysamaghili` with a fresh `sampledAt` |
| Quota | Prefer `percent` / `percentSource=api:current-period`. A premium `0` (or ~0.3%) is a real API reading for a new billing cycle — do not invent a number |
| Private push | `cursor-mesh chats status` / run log says private repo pushed; `chats/work-shared/` on the private remote |
| Timer | `systemctl --user list-timers cursor-mesh.timer` active; unit runs `cursor-mesh run` with `DISPLAY=:0` and user D-Bus |
| Zenity | When Cursor is open and N chats are pending, a dialog offers **Close Cursor & Sync** / **Later** |

Hourly timer:

```bash
systemctl --user list-timers cursor-mesh.timer
journalctl --user -u cursor-mesh -n 50 --no-pager
# optional one-shot:
systemctl --user start cursor-mesh.service
```

Import Mac chats (only when you are ready to quit Cursor):

```bash
cursor-mesh chats status
# quit Cursor completely, then:
cursor-mesh chats import --apply
```

Or let `cursor-mesh run` / the timer prompt via zenity and quit Cursor for you (never force-killed).

### Maintaining

- Before a manual sample: `cd ~/src/Cursor && git pull --rebase origin main`.
- After switching Cursor account: wait until the UI is usable, confirm `cursor-mesh doctor` shows `match` for that handle, then `cursor-mesh run`.
- After pulling tool updates: `uv tool install --force -e ~/src/Cursor`.
- Re-run `cursor-mesh install-timer` after unit template changes in `examples/`.
- Watch Pages: `gh run list --repo AliNikkhah2001/Cursor --workflow=pages.yml --limit 5`.
- Large chat blobs may warn on GitHub’s 50 MB soft limit; they still push. Prefer not to force-add huge agent state (`agentKv` blobs are intentionally not synced).

### TODOs (Ubuntu)

- [ ] Keep `project_paths` updated when you clone Intro / IMPERIUM / Chatbot onto this disk (point them out of `holding_dir`).
- [ ] Fill `match_email` for `alinikkhahiyan` the first time that account is used here.
- [ ] Import the pending Mac chats when you can quit Cursor (`cursor-mesh chats import --apply` or accept the zenity prompt).
- [ ] If Settings → Usage disagrees with doctor spend fields, fill `~/.cursor-mesh/manual-usage.json` (see `examples/cursor-manual-usage.mdc`) and tick again.
- [ ] On Wayland-only sessions, edit `~/.config/systemd/user/cursor-mesh.service` to set `WAYLAND_DISPLAY` if zenity cannot open.
- [ ] Optionally `loginctl enable-linger $USER` if you want **export-only** ticks while logged out (prompts still need a desktop session).
- [ ] Revoke any GitHub PAT pasted into chat after `gh auth login` / push is done.

### NOT-TOs (Ubuntu)

- Do **not** commit tokens, `state.vscdb`, chat titles, message bodies, or home-directory paths into the public repo.
- Do **not** hand-edit `data/*/usage.json` to force a fake percent.
- Do **not** commit `site/` or revive writing aggregate `docs/metrics.json` from the laptop — GitHub Actions builds the page from `data/**`.
- Do **not** push another machine’s `data/<account>/<machine>/` folder from this checkout.
- Do **not** run `cursor-mesh init --force` (wipes remotes and emails).
- Do **not** delete an old `~/.cursor-mesh/private` — move it aside.
- Do **not** import chats while Cursor is running (`import --apply` refuses; the timer will prompt instead).
- Do **not** treat “0% with a timestamp” as a failed bar when `percentSource` is `api:current-period` and doctor endpoints are 200.
- Do **not** store PATs in the repo, in `config.yaml`, or in committed shell history snippets.
