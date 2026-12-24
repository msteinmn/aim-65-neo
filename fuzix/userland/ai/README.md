# `/bin/ai` — FUZIX Streaming AI Chat & POSIX Agent (`fuzix/userland/ai/`)

`ai` is a lightweight, single-bank 64 KiB (`0x80A8`) FUZIX 0.5 userland C client for the AIM-65 NEO (W65C816S). It provides interactive and single-shot LLM chat, streaming Markdown/ANSI terminal rendering, and six local POSIX coding-agent tools over NEO-MUX Channel 5 TCP sockets (`/dev/sock0`–`/dev/sock3`).

TLS, HTTPS/SSE parsing, conversation history, and OpenAI-compatible tool-call schema reassembly are offloaded to a host-side Python proxy (`tools/ai_proxy.py`, or the proxy embedded in `tools/neo_term.py`). On the wire between FUZIX and the host proxy, `ai` speaks a compact, flat, single-line NDJSON protocol (`NEO-AI v1`).

---

## Source Layout

| File | Responsibility |
| :--- | :--- |
| `ai.h` | Constants, buffer caps (`AI_MAX_LINE = 2048`, `AI_MAX_TEXT = 1024`), message/config structs (`ai_msg_t`, `ai_cfg_t`), and shared prototypes. |
| `ai_main.c` | CLI option parsing, `AI_PROXY` environment lookup, interactive REPL loop, slash commands (`/model`, `/agent`, `/status`, `/clear`, `/compact`, `/cd`, `/help`, `/quit`), and `SIGINT` handling. |
| `ai_proto.c` | IPv4/DNS socket connection (`libsocket.a` / `neo_resolve()`), zero-`stdio` bounded string builder (`ai_sbuf_t`), direct `fd` I/O helpers, NDJSON frame encoders, and flat streaming NDJSON parser. |
| `ai_render.c` | Word-wrapping terminal stream renderer with lightweight inline Markdown styling (`**bold**`, `` `code` ``, ` ```fenced blocks``` `, `# headings`, dim `[think]` reasoning tokens) and `--plain` bypass. |
| `ai_tools.c` | Local POSIX agent tool dispatcher (`run_shell`, `read_file`, `write_file`, `edit_file`, `list_dir`, `sys_info`) and interactive `[y/n/a/q]` user approval gate. |

---

## 65C816 Single-Bank Architecture & Memory Constraints

Fitting a full TCP chat client, JSON serializer/parser, Markdown renderer, and 6-tool POSIX agent into a single FUZIX 65C816 process bank requires strict discipline:

1. **Single-Bank `0x80A8` Layout (~44.1 KiB text/data + ~8.0 KiB BSS ≈ 52.1 KiB total):**
   * Keeping `/bin/ai` in a single 64 KiB bank avoids `MB81` multi-bank `NEO_MB_RELOC_CAP` (`1,344` cached relocations in `u_page:$0040..$0FFF`), guaranteeing 100% pointer relocation across `fork()` calls in `run_shell` and `sys_info` while consuming only 1 of 31 user SRAM banks.
   * Total `0x1000 + a_text + bss_size` stays below `0xE400` (`~0xDBA0`), preserving >5 KiB of headroom below `PROGTOP` (`0xF000`) for FUZIX `execve()` stack, `argv`, and `envp`.
2. **Zero `stdio` / Bloated `libc` Imports:**
   * All terminal and file I/O uses raw POSIX `read(0)`, `write(1)`, and `write(2)` (`ai_read_line_stdin()`, `ai_write_all()`, `ai_err_line()`).
   * Linking `vfprintf`/`fprintf`, `fgets`/`fread`/`fputs`, `strerror`/`perror`, `ctime`/`localtime`/`asctime`, or `strtol` is deliberately avoided—saving ~15 KiB of code and ~450+ relocations. (`<stdio.h>` is included in `ai_tools.c` solely for the `rename(2)` prototype.)
3. **Tiny Bank-0 Hardware Stack (<200 Bytes):**
   * On the 65C816 port, the hardware C stack lives in Bank 0 (`$0700..$0FFF`). All buffers ≥64 bytes (`g_cfg`, `g_msg`, `g_line_buf`, `g_prompt`, `g_input`, `g_cwd`, `g_ai_tmp`, `g_tool_path`, `g_tool_io`, `g_uts`) are allocated in static BSS rather than on the call stack, and `g_line_buf[2048]` is shared as scratch/sliding-window memory during tool execution when socket TX/RX is idle.

> **Important:** If you add features or buffers to `fuzix/userland/ai/`, re-run `pytest tests/test_fuzix_ai.py`—`test_fuzix_ai_binary_header` enforces the `>= 3 KiB` headroom below `0xF000`.

---

## NEO-AI v1 NDJSON Wire Protocol

Each message is a single UTF-8 JSON object terminated by `\n` (`<= 2048` bytes per line).

### Client → Proxy
* `{"t":"hello","v":1,"mode":"chat|agent","model":"default|<spec>","cols":80,"think":false,"cwd":"/"}`
* `{"t":"user","text":"<prompt>"}`
* `{"t":"cmd","op":"status|clear|compact|model|mode|cwd","arg":"<optional>"}`
* `{"t":"tool_res","id":"<call_id>","ok":true,"rc":0,"out":"<captured output>"}`
* `{"t":"cancel"}` (sent on `SIGINT` or `[q]uit turn` at the approval prompt)
* `{"t":"bye"}`

### Proxy → Client
* `{"t":"ready","provider":"openrouter|ollama","model":"<name>","mode":"chat|agent","key_ok":true}`
* `{"t":"delta","s":"<content chunk>"}`
* `{"t":"think","s":"<reasoning chunk>"}`
* `{"t":"tool","id":"<id>","name":"<tool>", ...flattened args...}`
* `{"t":"done","in_tok":12,"out_tok":34,"ms":420,"model":"<name>"}`
* `{"t":"info","s":"<status text>"}`
* `{"t":"err","code":429,"s":"<error message>"}`

---

## Local POSIX Agent Tools (`ai_tools.c`)

Enabled with `-a` / `--agent` or `/agent on` inside the REPL:

* **`read_file`** (`path`, `start`, `lines`) — Line-numbered reader (up to 200 lines/call); rejects binary files containing NUL bytes in the first 512 bytes. *(Auto-approved, read-only.)*
* **`list_dir`** (`path`, `flags`) — Invokes `/bin/ls` directly (default `-la`, matching `/bin/la`; whitelisted flags `1ACFRSadfghilnortu`). *(Auto-approved, read-only.)*
* **`grep`** (`pattern`, `path`, `flags`, `max`, `context`) — Invokes `/bin/grep` directly (default `-rn -m 40`, whitelisted flags `EFivnclLqsHhRrw`). *(Auto-approved, read-only.)*
* **`find`** (`path`, `name`, `iname`, `type`, `maxdepth`, `empty`, `ls`) — Invokes read-only `/bin/find` directly (no `-exec`/`-delete`). *(Auto-approved, read-only.)*
* **`sed`** (`script`, `path`, `quiet`) — Invokes `/bin/sed` directly in strictly read-only mode (`w`/`W`/`r`/`R`/`e` commands and flags rejected by `ai_proxy.py`). *(Auto-approved, read-only.)*
* **`awk`** (`script`, `path`, `fs`) — Invokes `/bin/awk -S` directly in sandboxed read-only mode (output redirection and `system()` disabled; Math ROM / Teensy FPU math enabled). *(Auto-approved, read-only.)*
* **`sys_info`** — Reports `uname()`, `getcwd()`, and `/bin/date`, `/bin/free`, `/bin/fpu status` output. *(Auto-approved, read-only.)*
* **`write_file`** (`path`, `text`) — Creates/overwrites files (`0644`, up to ~1,000 bytes/call). *(Requires `[y/n/a/q]` approval unless `-y`.)*
* `-N`, `--no-agent-md` -- Skip loading/sending `/etc/Agent.md` on agent startup.
* **`edit_file`** (`path`, `old`, `new`) — Streaming sliding-window single-match patcher via atomic `.ai_edit.tmp` + `rename()`, capable of patching files much larger than available RAM while previewing `- old` / `+ new` on `stderr`. *(Requires `[y/n/a/q]` approval unless `-y`.)*
* **`run_shell`** (`cmd`) — Forks and `execve()`s `/bin/sh -c <cmd>` with `stdin` bound to `/dev/null`, capturing combined `stdout`+`stderr` with head+tail ring-buffer truncation and forwarding `SIGINT` to the child. *(Requires `[y/n/a/q]` approval unless `-y`.)*

---


### Agent Startup Context (`/etc/Agent.md`)

* **Repo source:** `fuzix/userland/ai/Agent.md` (7-bit ASCII for VT100/serial safety).
* **SD image path:** `/etc/Agent.md` (staged automatically by `fuzix/tools/mk_sdcard.py`, mode `0644`).
* **Startup behavior:** Whenever agent mode starts (`-a`/`--agent` in REPL or `-1`, or `/agent on`), `/bin/ai` streams `/etc/Agent.md` in 320-byte chunks using the `ctx_reset`, `ctx_add`, and `ctx_done` NDJSON commands (capped at 16 KiB, zero extra large BSS buffer) and prints:
  `[AI] Loaded & sent /etc/Agent.md (<N>B)` to `stderr`.
* **Inhibit flag:** Pass `-N` or `--no-agent-md` to skip loading and sending `/etc/Agent.md`.
* **Proxy behavior:** `tools/ai_proxy.py` injects the loaded context into the system prompt in agent mode (not chat mode), preserves it across `/clear`, and reports `ctx=/etc/Agent.md(<N>B)` (or `ctx=none`) in `/status`.

## Building & Testing

### 1. Cross-Compile for FUZIX (Calypsi 65C816)
From the repository root:
```bash
# Compile & link only /bin/ai -> fuzix/userland/bin/ai.bin
.venv/bin/python3 fuzix/tools/build_userland.py --batch ai

# Rebuild man corpus + full bootable FUZIX SD image (build/fuzix_sd.img)
make -C fuzix PYTHON="$(pwd)/.venv/bin/python3" sd
```

### 2. Host Native Build (Fast C99 / Sanitizer Testing)
`ai` compiles cleanly as a native POSIX host binary using `-DAI_HOST_BUILD`:
```bash
cc -DAI_HOST_BUILD -D_POSIX_C_SOURCE=200809L -std=c99 \
   -Wall -Wextra -Werror -pedantic -O2 \
   -o /tmp/ai_host \
   fuzix/userland/ai/ai_main.c \
   fuzix/userland/ai/ai_proto.c \
   fuzix/userland/ai/ai_render.c \
   fuzix/userland/ai/ai_tools.c
```

### 3. Automated Test Suite
```bash
.venv/bin/pytest -p no:sugar -v tests/test_ai_proxy.py tests/test_fuzix_ai.py
```

### 4. Running Inside FUZIX
`./run_sim.sh --web` (via `tools/neo_term.py`) starts the embedded AI proxy on `127.0.0.1:8799` automatically, matching `AI_DEFAULT_PORT` in `ai.h` — just run `ai` or `ai -a` at the FUZIX shell (or override with `-H`/`-p` or `AI_PROXY=host:port` when pointing at a custom proxy).
