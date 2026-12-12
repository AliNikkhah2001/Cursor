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
