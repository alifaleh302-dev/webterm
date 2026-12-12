# AGENTS.md

## Project
`webterm` — browser terminal + container control panel (FastAPI + xterm.js).
UI is Arabic/RTL; terminal and technical values are LTR.

## Run
Requirements: `python3` (3.10+), **`tmux` (required)**, `zsh` (preferred, `bash` fallback), `openssl`.
```bash
sudo apt-get install -y tmux zsh python3 python3-venv openssl

printf 'WEBTERM_PASSWORD=%s\n' "$(openssl rand -base64 18 | tr -d '/+=' | cut -c1-24)" > .env
chmod 600 .env
./run.sh            # port 12000, creates .venv and installs requirements.txt
nohup ./run.sh > logs/server.log 2>&1 &
```
Verify before reporting success: `curl -s 127.0.0.1:12000/health` → `{"status":"ok"}`, and a login
POST returns 303. Public URL maps to port 12000 (`work-1`), 12001 (`work-2`).

Full agent runbook: [`docs/AGENT-GUIDE.md`](docs/AGENT-GUIDE.md) · operations: [`docs/RUN.md`](docs/RUN.md).

Do not confuse this project with the unrelated `bin/webterm` binary (Go/ghostty-web, `--landing-manifest`).

## Layout
- `server.py` — WebSocket `/ws/term` (pty ↔ xterm) + REST `/api/*` (sessions, system, processes, fs, docker).
- `shellrc` — bash rc for sessions; sources `~/.bashrc` then resets the prompt.
- `shellrc.d/.zshrc` — zsh rc, loaded via `ZDOTDIR` (per-session `tmux -e`); keep it tiny.
- The `rashed@kali` prompt/branding is cosmetic (shell rc + `#hostname` in the sidebar); the real
  OS user stays `openhands` so file ownership and sudo keep working.
- `static/js/terminal.js` — TermManager (one xterm + one tmux attach per tab).
- `static/js/panels.js` — files / processes / system / docker views.

## Gotchas
- tmux runs on its own socket (`-L webterm`), separate from the agent runtime's socket.
- The runtime exports `PROMPT_COMMAND`/`PS1` that print JSON; sessions are created with
  `-e PROMPT_COMMAND= -e PS1= -e PS2=` and `default-command` pointing at `shellrc`.
- tmux escapes control chars in `-F` output (`\037`), so `tmux_sessions()` uses `|`.
- Closing a WebSocket kills only the tmux *client*; the session keeps running.
- Assets are versioned with `?v=N` in `index.html` and cached for 30 days — bump the version
  when changing CSS/JS.
- Keep the page light: no external fonts/CDNs, and polling must stay view-scoped.

## Prompt / branding

- Prompt is cosmetic (`rashed@kali` + Kali box layout) and lives in `shellrc` (bash `PS1`) and
  `shellrc.d/.zshrc` (`PROMPT`). The real OS user stays `openhands`.
- `㉿` (U+327F) is not in most monospace fonts, so `static/fonts/kali-sym.woff2` is a 1.2KB subset
  (source: UnBatang, glyph squeezed to a 0.6em advance) loaded via `@font-face` with
  `unicode-range: U+327F` and appended to the xterm `fontFamily` list.

## Desktop view (AdaptixClient in-browser)

- Stack: `Xvfb :99` (1440x900) → `x11vnc -nopw -localhost` (5900) → `websockify` (6080) →
  `/ws/vnc` bridge in `server.py` → noVNC in `static/novnc` (embedded in the «Adaptix» tab).
- `matchbox-window-manager` is started with the desktop; without a WM Qt windows land at odd
  positions and `xdotool windowfocus` fails with BadMatch.
- The bridge must accept a subprotocol **only if the client offered one**: noVNC's UI opens the
  socket without `binary`, while its `RFB` class offers it. Accepting unconditionally makes
  uvicorn reject the handshake ("Failed to connect to server").
- noVNC's `path=` query is resolved relative to the page URL, hence `path=../../ws/vnc`
  from `/static/novnc/vnc.html`.
- Login profile lives in `~/.adaptix/storage-v1.db` (table `Projects`, JSON per row); a row
  named `local` is pre-seeded with host `127.0.0.1`, port `4321`, endpoint `/endpoint`.
  The client refuses to connect if `projectDir` already exists — keep it absent.
- Driving the Qt window headlessly: `DISPLAY=:99 xdotool mousemove X Y click 1` + `xdotool type`.
  Coordinates are display pixels of the 1440x900 framebuffer, not browser pixels.

## Adaptix work (archived 2026-12-10)

- Full archive: `/workspace/archive/adaptix-2026-12-10/` (+ `adaptix-2026-12-10.tar.gz`,
  220 files, `MANIFEST.txt` with sha256, git history in `/workspace/archive`).
- Restore runbook: `RESTORE.md` inside it. Long-form doc:
  `/workspace/AdaptixC2/docs/REPRODUCE-agent-mut1-ar.md`.
- Beacon mutation lives in `/workspace/beacon-mut` (`build_mut.sh` + `gen_junk.py`), installed
  objects in `dist/extenders/beacon_agent/objects_http` with stock copies in `objects_http.orig`.
- `WEBTERM_PASSWORD` is now set in `/workspace/project/.env` (loaded by `run.sh`). Before that
  the app had no auth at all, so `/api/fs/download?path=...` served any file on the box.
- Container restarts wipe apt packages (mingw-w64, nasm) and all processes; `/workspace` survives.
  After a restart: reinstall the toolchain, start `adaptixserver`, `tools/edge_up.sh`, `run.sh`.
- Listeners persist in `dist/data/adaptixserver.db` (table `Listeners`, column `ListenerConfig`,
  JSON incl. `encrypt_key`), so a restart keeps deployed agents working. Recreate from a saved
  config with `scripts/recreate_listener.py` rather than `mk_listener.py` (which rotates the key).
- `LazyDLLSideload` (Rust) is installed at `/workspace/tools/LazyDLLSideload`; `build_dll.sh`
  wraps generate → payload injection → `cargo build --target x86_64-pc-windows-gnu`.
  Sideload mode verified end to end; proxy mode links but GNU ld ignores the MSVC-style
  `.def` forwarding, so it needs MSVC or manual stubs.
- `DLLProxyFramework` (Python) at `/workspace/tools/DLLProxyFramework`; `.venv` + `make_proxy.sh`
  generate → inject shellcode → mingw build. Its assembly trampolines mirror exports, so proxy
  mode works with GNU ld (unlike LazyDLLSideload, whose MSVC `.def` forwarding is ignored).
- `msimg32.dll` for FoxitPDFReader: genuine x64 copy pulled from
  `mcr.microsoft.com/windows/servercore:ltsc2022` layer (System32/msimg32.dll), staged at
  `/workspace/tools/msimg32-foxit/genuine/`. `FoxitPDFReader.exe` statically imports
  `MSIMG32.dll` (`TransparentBlt`, `AlphaBlend`) and ships no local copy, so the sideload is
  viable (see `.../ANALYSIS.md`). Final drop-in: `.../package/msimg32.dll` + `README-AR.md`.
- Agents are generated over REST, not the Qt client: `tools/gen_agent.py` posts to
  `/endpoint/agent/generate` with `{"agent": "<module>", "config": "<json string>",
  "listener_name": ["<listener>"]}`. `agent` is the *module* name (`beacon`), `listener_name` is a
  list; a string there makes the handler 404 with `invalid agent config`. Login is
  `POST /endpoint/login {"password": ...}` over **https** 4321 → `access_token` (bearer).
- Signature mutation: `SEED=n bash /workspace/beacon-mut/build_mut.sh` writes 29 mutated x64
  objects into `src_beacon/mut_http/` (24 junk funcs + 3 junk arrays generated into
  `beacon/mut_junk.inc`, `#include`d from `AgentInfo.cpp`). Copy them over
  `dist/extenders/beacon_agent/objects_http/`; the extender links from disk per build, no
  restart needed. `objects_http.orig` = stock, `objects_http.mut` = last mutated set.
  Verify junk reached the payload by slicing a junk function's bytes out of `AgentInfo.x64.o`
  (`objcopy -O binary --only-section=.text`) and searching for them in the built agent.
- `DLLProxyFramework/inject_payload.py` now XORs the shellcode with a per-build 16-byte key and
  flips the page to `PAGE_EXECUTE_READ`, so the beacon bytes are not in `.rdata` and there is no
  RWX allocation. `make_proxy.sh` runs it automatically.
