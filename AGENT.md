# Agent runbook — cursor-mesh

You are on a machine with Cursor installed, working in this public repo. Do not invent a second sync system. Do not commit tokens, `state.vscdb`, chat titles, or message text.

Repo: https://github.com/AliNikkhah2001/Cursor.git

The public page is built by GitHub Actions from `data/`, not by committing `docs/` or `site/`. The owner switches Pages to **Settings → Pages → Build and deployment → Source: GitHub Actions**.

---

## Accounts and machines

Handles stay in `~/.config/cursor-mesh/config.yaml` only. Folder names are the ids, never an email.

| id | handle | role | match_email |
|----|--------|------|-------------|
| work-shared | meysamaghili | work | fill after logging into that account |
| personal-a | alinkkh9 | personal | `alinkkh9@gmail.com` (known on the Ubuntu box) |
| personal-b | alinikkhahiyan | personal | fill after logging into that account |

| hostname | id | label |
|----------|----|-------|
| `ali-LOQ-16IRH8` | `ubuntu-work` | Ubuntu work |
| `Ali-Nikkhah-10.local` | `mac-personal` | Mac personal |

One tick records the account that owns the **access token**. If `cursor-mesh doctor` says `no match`, the token and the cached email are different accounts. The sample is labeled from the token. It is not written if that token matches no `match_email`.

---

## First time on a machine

```bash
mkdir -p ~/src
git clone https://github.com/AliNikkhah2001/Cursor.git ~/src/Cursor
cd ~/src/Cursor && git checkout main && git pull --rebase origin main
curl -LsSf https://astral.sh/uv/install.sh | sh
export PATH="$HOME/.local/bin:$PATH"
uv tool install -e ~/src/Cursor
cursor-mesh init
```

Edit `~/.config/cursor-mesh/config.yaml`:

- `machines.<hostname>.id` is `ubuntu-work` or `mac-personal`
- `public_dir` is `~/src/Cursor`
- `public_pages_remote` is `https://github.com/AliNikkhah2001/Cursor.git`
- `match_email` for the signed-in account

`cursor-mesh init --force` wipes that file. Do not use it on a machine that already has a config.

Linux decrypt needs a graphical login. macOS needs the user to approve Keychain item `Cursor Safe Storage` (account `Cursor Key`). Do not read that key from an agent.

---

## Every sample

```bash
cd ~/src/Cursor && git pull --rebase origin main
cursor-mesh doctor
cursor-mesh tick
```

`doctor` prints only non-secret fields: token vs cached email (`match` or `no match`), HTTP status and response shape of each usage endpoint, and the computed percent and spend.

`tick` writes **only** `data/<account>/<machine>/`, then commits, rebases, and pushes `main`. On a race it retries. If main still cannot be updated it pushes `machine/<id>` and warns. Do not commit `site/`, `docs/`, or another machine's folder. Do not hand-edit `usage.json` to force a zero.

`usage-summary` returning `totalPercentUsed: 0` with a premium plan is a stale reading. The tool asks `get-current-period-usage` and the usage-event endpoints and will not publish that 0 unless the current-period endpoint also says 0. If doctor still shows `no data` for spend, fill `~/.cursor-mesh/manual-usage.json` using [`examples/cursor-manual-usage.mdc`](examples/cursor-manual-usage.mdc) and tick again. Do not invent a percent.

---

## What each file is

| File | Contents |
|------|----------|
| `usage.json` | Latest plan sample. Null means not measured. |
| `usage-history.jsonl` | One line per attempt, including failed measurements. |
| `events.json` | Model, token, and spend totals. No user ids. |
| `local-stats.json` | AI-code rows per model per day, scored commits, from the local DB. |
| `chats.json` | Counts and metadata from global `composerData` rows. No titles, no message text. |
| `projects.json` | Workspace folder basenames only. |

Local databases are opened read-only (immutable, or a temp copy). Do not copy `state.vscdb` or `ai-code-tracking.db` into the repo.

Chat sync and skills still go to the private store (`~/.cursor-mesh/private`, cursaves). `private_remote` stays empty until the user creates a **private** repo. Never put those files in this public repo.

---

## Commands

| Command | Effect |
|---------|--------|
| `cursor-mesh doctor` | Identity check and endpoint shapes. No secrets. |
| `cursor-mesh tick` | Sample, write this machine's folder, rebase, push. |
| `cursor-mesh sample --no-push` | Write the folder and do not push. |
| `cursor-mesh build` | Local `site/` preview from `data/`. Not committed. |
| `cursor-mesh scan` | Fail if `data/` contains an email, token, or secret. |
| `cursor-mesh run` | Whole cycle: tick, pull, import when Cursor is closed (prompt if open and N pending). `--no-import` to skip. |
| `cursor-mesh install-timer` | Install the hourly launchd job (macOS) or systemd user timer (Linux). |
| `cursor-mesh watch` | `tick` every `poll_interval_minutes`. |

---

## Privacy

- No access tokens, refresh tokens, session cookies, or `cursor-safe-storage` blobs.
- No email addresses in `data/`.
- No chat titles, message bodies, file contents, or home-directory paths.
- `publish` refuses to commit the built page. CI fails the secret scan before deploy.

---

## Done checklist

- [ ] `cursor-mesh doctor` shows `match` or an explained `no match`, plus a status line per endpoint
- [ ] `cursor-mesh tick` exits 0 (or warns and names the `machine/<id>` branch)
- [ ] `data/<account>/<machine>/` is the only public path this tick changed
- [ ] Pages source is GitHub Actions
