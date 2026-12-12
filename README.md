# Cursor mesh (AliNikkhah2001/Cursor)

Multi-account / multi-machine Cursor helper: usage sampling, chat sync (via [cursaves](https://github.com/Callum-Ward/cursaves)), skills/rules sync, and a public ASCII GitHub Pages dashboard.

**Agents: read [`AGENT.md`](AGENT.md) first and follow it end-to-end.** That file is the source of truth for setup on every machine and every Cursor login.

## Humans (short)

```bash
uv tool install -e .
uv tool install git+https://github.com/Callum-Ward/cursaves.git
cursor-mesh init
# edit ~/.config/cursor-mesh/config.yaml  (see AGENT.md)
cursor-mesh tick
cursor-mesh watch   # or enable examples/*.timer / launchd
```

- **Public Pages repo:** this repository (`docs/` → GitHub Pages).
- **Private data repo:** create a separate **private** empty repo and set `private_remote` (chats, skills, raw usage). Never put those in this public repo.

Dashboard shows quota/pace plus **last updated** per account, per machine, and account×machine.

## Layout

| Path | Role |
|------|------|
| [`AGENT.md`](AGENT.md) | **Instructions for Cursor agents** |
| `cursor_mesh/` | Python package |
| `pages/` | Dashboard source (copied into `docs/` on publish) |
| `docs/` | GitHub Pages output (`metrics.json` + static site) |
| `examples/` | Sample config, systemd, launchd |

## License

Tooling here is for personal multi-account ops. cursaves remains AGPL-3.0 upstream.
