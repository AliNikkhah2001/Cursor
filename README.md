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

Hourly: `cursor-mesh watch`, or the systemd / launchd examples.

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

### Set up the Ubuntu box

Run these in a **graphical** session on the Ubuntu machine (the token decrypt needs the desktop keyring):

```bash
mkdir -p ~/src && cd ~/src
git clone https://github.com/AliNikkhah2001/Cursor.git || (cd Cursor && git pull --ff-only)
curl -LsSf https://astral.sh/uv/install.sh | sh && export PATH="$HOME/.local/bin:$PATH"
uv tool install --force -e ~/src/Cursor
uv tool install --force git+https://github.com/Callum-Ward/cursaves.git
gh auth status || gh auth login        # needs access to the private repo
```

Edit `~/.config/cursor-mesh/config.yaml` (keep the existing accounts):

```yaml
private_remote: "https://github.com/AliNikkhah2001/cursor-mesh-private.git"
public_dir: ~/src/Cursor
private_dir: ~/.cursor-mesh/private
holding_dir: ~/CursorMesh/holding          # where chats of projects missing here go
machines:
  ali-LOQ-16IRH8:                          # output of: hostname
    id: ubuntu-work
    label: "Ubuntu work"
project_paths:                             # optional: project key or name -> folder on THIS machine
  "git:github.com/alinikkhah2001/imperium": /home/UBUNTU_USER/PATH/TO/IMPERIUM
  "Intro": /home/UBUNTU_USER/PATH/TO/RIML/Intro
```

Then:

```bash
cursor-mesh doctor                 # must say: token vs cached email: match
cursor-mesh tick                   # usage + export this box's chats + push
cursor-mesh chats status           # what would come in from the Mac
# quit Cursor completely, then:
cursor-mesh chats import --apply   # backup first, add-only, refuses if Cursor runs
systemctl --user enable --now cursor-mesh.timer   # hourly tick (examples/)
```

If the private repo already holds `~/.cursor-mesh/private` from an older setup, move that folder aside first (do not delete it), then run `cursor-mesh tick` to clone the private repo there.
