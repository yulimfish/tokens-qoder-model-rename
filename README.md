# tokens-qoder-model-rename

English | [中文](README.zh-CN.md)

Upload-time model renaming for Qoder routing slots in
[tokens](https://github.com/missuo/tokens).

A tiny local proxy that rewrites Qoder's routing-slot model ids
(`dfmodel`, `mmodel_latest`, `auto`, …) into Qoder's product display labels
(`DeepSeek-Flash`, `MiniMax-M4`, `Auto`, …) **before** `tokens submit` uploads
them. No fork, no patch, no rebuild of the tokens CLI.

> Not affiliated with Qoder or with the tokens project.

## The problem

Qoder's managed models are recorded in local transcripts under routing-slot ids,
not vendor model ids. The tokens CLI keeps those ids verbatim on purpose: a slot
does not name a fixed vendor or a fixed price, so it is never mapped onto a
price table and its cost stays unknown (`$0.00`). The uploaded profile therefore
shows `dfmodel` instead of `DeepSeek-Flash`.

Qoder's desktop app ships a catalog that maps each slot to a display label.
This project applies that catalog at upload time, on your machine only.

## How it works

```
tokens submit / tokens serve
        │  TOKENS_API_URL=http://127.0.0.1:8787
        ▼
tokens-model-rename.py  (local proxy)
        │  rewrites client=="qoder" modelId + pins providerId=qoder
        ▼
https://tokens.ci/api/submit
```

- Only `POST /api/submit` bodies are inspected.
- Only entries whose `client` is `qoder` and whose `modelId` matches the rename
  map are changed. Their `providerId` is pinned to `qoder`.
- Everything else is forwarded byte-for-byte, including the `Authorization`
  header and other clients' entries.
- The global `summary.models` list is deliberately left alone: renaming a slot
  there could corrupt another harness that happens to use a generic id such as
  `auto`, `fast` or `lite`.

## What it does not do

- It does not recompute tokens or cost. Cost remains whatever the CLI reported
  (usually `$0.00` for Qoder's managed slots).
- It does not backfill history. Only later uploads use the new names.
- It does not change local reports, caches or dedup keys. `tokens` still shows
  the slot ids locally.
- The mapped names are **display labels**, not vendor API model ids. Qoder can
  rotate the model behind a slot between app versions.

## Repository layout

| Path | Purpose |
|---|---|
| `tokens-model-rename.py` | The local proxy. Rewrites `POST /api/submit`. |
| `tokens-renamed` | Manual entry point: starts the proxy if needed, then runs `tokens`. |
| `tokens-serve-renamed` | Scheduled entry point: waits for the proxy, then runs `tokens serve`. |
| `config/model-rename.example.json` | Slot → display-name map and the provider id to pin. |
| `launchd/ci.tokens.model-rename.plist.example` | macOS LaunchAgent template for the proxy. |
| `launchd/sh.brew.tokens.plist.example` | macOS LaunchAgent template for the Homebrew `tokens serve` job. |

## Requirements

- [tokens](https://github.com/missuo/tokens) installed and logged in
  (`tokens --version`, `tokens whoami`).
- Python 3.8+.
- `certifi` for HTTPS forwarding (`python3 -m pip install --user certifi`).
  Framework Python on macOS ships without root certificates.
- macOS is only required for the launchd templates; the scripts themselves are
  portable.

## Install

```sh
git clone https://github.com/yulimfish/tokens-qoder-model-rename.git
cd tokens-qoder-model-rename
chmod +x tokens-renamed tokens-serve-renamed tokens-model-rename.py

mkdir -p ~/.config/tokens
cp config/model-rename.example.json ~/.config/tokens/model-rename.json

# Optional: make the wrappers available on PATH
mkdir -p ~/.local/bin
ln -sf "$PWD/tokens-renamed" ~/.local/bin/tokens-renamed
ln -sf "$PWD/tokens-serve-renamed" ~/.local/bin/tokens-serve-renamed
```

## Manual use

Preview what would be uploaded (no network):

```sh
tokens submit --dry-run --json -c qoder > /tmp/p.json
python3 tokens-model-rename.py --check /tmp/p.json
```

The preview must show renamed qoder entries and an untouched `summary.models`.

Submit through the proxy:

```sh
tokens-renamed submit -c qoder --since 2026-12-11 --replace
```

`--replace` is important: it tells the server to replace qoder rows in that date
range. Without it, previously uploaded slot rows can coexist with the new names
and double-count.

## Scheduled use (macOS, Homebrew service)

Install the proxy as a `KeepAlive` LaunchAgent:

```sh
PY=$(command -v python3)
LOG="$HOME/Library/Logs/tokens-model-rename.log"
mkdir -p "$(dirname "$LOG")" ~/Library/LaunchAgents

sed -e "s#__PYTHON3__#$PY#" \
    -e "s#__SCRIPT_DIR__#$PWD#" \
    -e "s#__LOG__#$LOG#" \
    launchd/ci.tokens.model-rename.plist.example \
  > ~/Library/LaunchAgents/ci.tokens.model-rename.plist

launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/ci.tokens.model-rename.plist
```

Point the `tokens serve` job at the wrapper:

```sh
sed -e "s#__SCRIPT_DIR__#$PWD#" \
    launchd/sh.brew.tokens.plist.example \
  > ~/Library/LaunchAgents/sh.brew.tokens.plist

launchctl bootout gui/$(id -u) ~/Library/LaunchAgents/sh.brew.tokens.plist 2>/dev/null || true
launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/sh.brew.tokens.plist
```

> `brew services restart tokens` and `brew upgrade tokens` regenerate
> `sh.brew.tokens.plist` from the formula, which restores the original
> `tokens serve` command. Re-run the last two commands after that happens.

If you use `tokens autosubmit enable` instead of the Homebrew service, its
`ci.tokens.autosubmit` job also needs `TOKENS_API_URL` in its environment, or a
wrapper that sets it.

## Configuration

`~/.config/tokens/model-rename.json`:

```json
{
  "providerId": "qoder",
  "rename": {
    "dfmodel": "DeepSeek-Flash",
    "mmodel_latest": "MiniMax-M4"
  }
}
```

- Matching is exact and case-insensitive on the whole model id.
- `providerId` is written onto every renamed row. Keep `qoder` to match the
  official Qoder client rows.
- Unknown slots are left untouched; add a row when Qoder introduces a new one.
- The full slot table that ships with Qoder CN 0.6.8 is in the example config.

## Verification

```sh
curl -fsS http://127.0.0.1:8787/health        # {"ok":true}
tail -5 ~/Library/Logs/tokens-model-rename.log
tail -5 /opt/homebrew/var/log/tokens.log      # brew service log
```

Expected proxy log for a submit:

```
rewrote 2 model refs: dfmodel->DeepSeek-Flash, dfmodel->DeepSeek-Flash
127.0.0.1 - "POST /api/submit HTTP/1.1" 200 -
```

Check what the server stored:

```sh
curl -sS https://tokens.ci/api/users/<username> \
  | python3 -c 'import json,sys; d=json.load(sys.stdin); print(d["models"])'
```

## Troubleshooting

- **`upstream unreachable` / `CERTIFICATE_VERIFY_FAILED`** — Python cannot find
  CA roots. Install `certifi` in the interpreter used by the proxy (the launchd
  template uses an absolute `python3` path).
- **Scheduled submissions bypass the proxy** — check the `tokens serve` process
  environment: `ps eww -p <pid> | tr ' ' '\n' | grep TOKENS_API_URL`. If empty,
  the plist was regenerated; reapply the wrapper.
- **New mapping not visible** — resubmit the affected date range with
  `--replace`. The scheduled service does incremental merges only.
- **Port already in use** — `lsof -ti :8787`, stop the stale process, then
  `launchctl kickstart -k gui/$(id -u)/ci.tokens.model-rename`.
- **A model was not renamed** — the map has no exact entry for that slot. Run
  `--check` on a dry-run payload and compare.

## Uninstall

```sh
launchctl bootout gui/$(id -u) ~/Library/LaunchAgents/ci.tokens.model-rename.plist
rm ~/Library/LaunchAgents/ci.tokens.model-rename.plist
```

Restore `sh.brew.tokens.plist` to the original command
(`/opt/homebrew/opt/tokens/bin/tokens serve`) and reload it, or let
`brew services restart tokens` regenerate it.

Already uploaded renamed rows stay on the server. To go back to slot ids,
resubmit the same date range with `--replace` using an empty or reverted map.
