# AIM-65 NEO FUZIX AI Chat & Terminal Agent (`/bin/ai`) — Architecture & Implementation Specification

## 1. Executive Summary & Design Goals

This specification defines **`/bin/ai`**, a native **FUZIX 0.5** terminal AI chat client and interactive coding agent for the **AIM-65 NEO** (WDC W65C816S), paired with a lightweight **Thin Host AI Proxy** running on the Web Terminal / NEO-MUX host (`tools/neo_term.py`).

Because the Web Terminal concentrator is already required for FUZIX TCP/IP networking (NEO-MUX Channel 5 over UART), terminating HTTPS/TLS, provider API authentication, JSON schema normalization, and conversation-history management in a thin host proxy delivers a dramatically faster, smaller, safer, and provider-agnostic experience on the 65C816—while keeping `/bin/ai` a genuine, responsive Unix terminal application running natively on `/dev/tty1`–`/dev/tty4`.

### Core Design Principles

1. **Single-Bank 65C816 Footprint:** By offloading TLS, HTTP chunked decoding, provider JSON quirks, and long conversation transcripts to the host proxy, `/bin/ai` fits comfortably in a **single 64 KiB FUZIX bank** (consuming only 1 of 31 user banks) with instant startup and zero swapping.
2. **Free-First, Provider-Agnostic Backends:** Supports **OpenRouter** (`openrouter/free` auto-routing across `$0` open-weight models with tool calling), **Ollama** (100% local, offline, `$0` models on the host laptop), and any OpenAI-compatible API (**Groq**, **Cerebras**, **OpenAI**, etc.) with zero changes to the 65C816 binary.
3. **API Keys Never Touch the SD Card:** Provider credentials live exclusively in host environment variables or a host-only config file (`~/.aim65_ai.env`)—never stored on the FUZIX SD image or transmitted over the UART.
4. **Native FUZIX Coding Agent (`--agent`):** Gives the LLM controlled access to **6 local POSIX tools** (`run_shell`, `read_file`, `write_file`, `edit_file`, `list_dir`, `sys_info`) executed directly by the 65C816 under FUZIX with mandatory interactive user approval (`[y/n/a/q]`).
5. **First-Class 80×24 VT100 Ergonomics:** Streams tokens live with word-boundary wrapping at column 79, ANSI Markdown styling (bold, inline code, fenced code blocks, headings), `libreadline.a` input editing/history, and `SIGINT` (`Ctrl-C`) stream cancellation.
6. **100% Offline Automated Testing:** The proxy protocol is plain TCP + line-delimited JSON (NDJSON), enabling deterministic end-to-end 65C816 simulator tests (`tests/test_fuzix_ai.py`) against an in-process mock proxy with zero internet dependency.

---

## 2. Architectural Tradeoff: Thin Host Proxy vs. Direct 65C816 HTTPS

| Dimension | Direct 65C816 HTTPS (`neo_tls.h`) | Thin Host Proxy via NEO-MUX *(Chosen)* |
| :--- | :--- | :--- |
| **65C816 RAM Footprint** | 3–4 banks (`MB81` needed for history + JSON DOM + HTTP buffers) | **1 bank (64 KiB)** standard `0x80A8` binary |
| **CPU & UART Efficiency** | Parses verbose multi-KB SSE JSON metadata per token on 8 MHz 65C816 | Receives tiny 1-line text deltas over UART (~5–10× less serial traffic) |
| **API Key Security** | Keys stored in plaintext on FUZIX SD image | **Keys stay strictly on the host OS** |
| **Provider Portability** | Must update & recompile C parser for OpenRouter / Gemini / Anthropic / Ollama quirks | Proxy normalizes all providers into one frozen 65C816 wire protocol |
| **Context Management** | Limited to ~16–32 KiB in 65C816 RAM | Full multi-turn context managed on host (automatic compaction/truncation) |
| **Standalone `/dev/tty5` (LCD)** | Not usable anyway without onboard Wi-Fi/Ethernet socket driver | Requires Web Terminal / NEO-MUX host (already required for TCP/IP) |
| **Local Offline Classroom Mode** | Requires configuring host IP/port on SD card | Seamless switch to local **Ollama** via one host flag (`--ai-provider ollama`) |

---

## 3. End-to-End System Architecture

```text
┌────────────────────────────────────────────────────────────────────────────┐
│ AIM-65 NEO (WDC W65C816S @ 8 MHz · FUZIX 0.5)                              │
│                                                                            │
│   /bin/ai  (Single-bank 0x80A8 · Calypsi large-model C)                    │
│     ├── UI & Input:    libreadline.a, 80-col word-wrap, VT100 ANSI style   │
│     ├── Wire Codec:    Compact NDJSON line reader/writer (~200 LOC)        │
│     ├── Tool Runner:   fork()/pipe()/execve() + POSIX file I/O + [y/n/a]   │
│     └── Network:       libsocket.a ──► /dev/sock0..3 (TCP 127.0.0.1:8765)  │
└──────────────────────────────────┬─────────────────────────────────────────┘
                                   │ NEO-MUX v1 Channel 5 (COBS over UART)
                                   ▼
┌────────────────────────────────────────────────────────────────────────────┐
│ Host Concentrator (tools/neo_term.py + tools/ai_proxy.py)                  │
│                                                                            │
│   Local TCP Listener (127.0.0.1:8765, host-only loopback)                  │
│     ├── Session Store:   Per-connection conversation history & compaction  │
│     ├── System Prompt:   FUZIX 0.5 / AIM-65 NEO tool & environment brief   │
│     ├── Rate Limiter:    Graceful HTTP 429 retry-after & token telemetry   │
│     └── Provider Router: OpenRouter (openrouter/free) | Ollama | Groq | …  │
└──────────────────────────────────┬─────────────────────────────────────────┘
                                   │ HTTPS (TLS 1.3) or Local HTTP
                                   ▼
┌────────────────────────────────────────────────────────────────────────────┐
│ Remote / Local LLM Backend                                                 │
│   • OpenRouter Free Router (`openrouter/free`, $0 open-weight models)      │
│   • Local Ollama (`127.0.0.1:11434`, offline classroom demos)              │
│   • Any OpenAI-compatible API (Groq, Cerebras, OpenAI)                     │
└────────────────────────────────────────────────────────────────────────────┘
```

### Transport Details (Zero Kernel Changes Required)

FUZIX already routes standard POSIX `socket()` / `connect()` calls from `libsocket.a` through `/dev/sock0..3` (`fuzix/platform-neo/devsock.c`) over NEO-MUX Channel 5 to the host concentrator. Because the host concentrator opens the requested TCP destination on the host OS, `/bin/ai` simply connects to **`127.0.0.1:8765`** (configurable via `-H host -p port` or `AI_PROXY`) using plain `libsocket.a` TCP—requiring **zero FUZIX kernel modifications** and **zero new NEO-MUX channel numbers**.

---

## 4. Wire Protocol Specification (NEO-AI v1 NDJSON)

To keep the 65C816 parser tiny, deterministic, and completely immune to arbitrary JSON nesting, `/bin/ai` and the host proxy exchange **UTF-8 / ASCII newline-delimited JSON objects** (`\n`-terminated, max **4,096 bytes per line**).

Every message has a short single-character `"t"` (type) field as its **first key**, allowing fast O(1) dispatch on the 65C816 with a minimal flat JSON scanner.

### 4.1 Client → Proxy Messages (65C816 → Host)

| Type | JSON Frame | Purpose |
| :--- | :--- | :--- |
| **`hello`** | `{"t":"hello","v":1,"mode":"agent","model":"default","cols":80,"cwd":"/root"}` | Opens a session; negotiates `chat` vs. `agent` mode, optional model override, terminal width, and initial working directory. |
| **`user`** | `{"t":"user","text":"Write a Fortran 77 prime sieve and test it"}` | Submits a user prompt; proxy appends to session history and streams the LLM response. |
| **`tool_res`** | `{"t":"tool_res","id":"tc_1","ok":true,"rc":0,"out":"..."}` | Returns the bounded result of a locally executed POSIX tool call (or `"ok":false,"out":"denied by user"`). |
| **`cmd`** | `{"t":"cmd","op":"clear"}` / `{"t":"cmd","op":"model","arg":"..."}` / `{"t":"cmd","op":"status"}` / `{"t":"cmd","op":"compact"}` | Session control commands (reset history, switch model/provider, query active model & token/rate-limit stats, compact context). |
| **`cancel`** | `{"t":"cancel"}` | Sent immediately when the user presses `Ctrl-C` during streaming; proxy aborts the upstream HTTP stream cleanly. |
| **`bye`** | `{"t":"bye"}` | Clean session termination before closing TCP socket. |

### 4.2 Proxy → Client Messages (Host → 65C816)

| Type | JSON Frame | Purpose |
| :--- | :--- | :--- |
| **`ready`** | `{"t":"ready","provider":"openrouter","model":"openrouter/free","mode":"agent"}` | Confirms handshake and reports active backend/model for the status banner. |
| **`delta`** | `{"t":"delta","s":"Hello"}` | Streamed text token chunk; 65C816 unescapes and prints immediately through the 80-column word wrapper. |
| **`think`** | `{"t":"think","s":"..."}` | *(Optional)* Reasoning trace token (suppressed unless `-r`/`--show-reasoning` is enabled, saving UART bandwidth by default). |
| **`tool`** | `{"t":"tool","id":"tc_1","name":"run_shell","cmd":"fort sieve.for -o /tmp/sieve"}` | Requests execution of one local FUZIX tool. Proxy flattens tool arguments into top-level string/int keys so the 65C816 never parses nested JSON! |
| **`done`** | `{"t":"done","in_tok":412,"out_tok":185,"ms":1920,"model":"google/gemma-4-31b-it:free"}` | Marks end of assistant turn and reports token usage, latency, and resolved model (especially useful with `openrouter/free`). |
| **`info`** | `{"t":"info","s":"History cleared (0 messages)."}` | Informational response to `/status`, `/clear`, `/model`, etc. |
| **`err`** | `{"t":"err","code":429,"s":"Rate limit reached (50/day). Try /model ollama or wait 12m."}` | Structured error message displayed in amber/red without crashing the REPL. |

### 4.3 Why Flattened Tool Arguments Matter on the 65C816

Upstream LLM APIs return `tool_calls[i].function.arguments` as a **double-escaped JSON string inside JSON**. The host proxy parses and validates that inner JSON on the host, checks required fields and byte bounds, and sends `/bin/ai` a **single flat JSON object**:

* `{"t":"tool","id":"tc_1","name":"run_shell","cmd":"ls -l /tmp"}`
* `{"t":"tool","id":"tc_2","name":"read_file","path":"/tmp/sieve.for","start":1,"lines":60}`
* `{"t":"tool","id":"tc_3","name":"write_file","path":"/tmp/sieve.for","text":"      PROGRAM SIEVE\n..."}`
* `{"t":"tool","id":"tc_4","name":"edit_file","path":"/tmp/sieve.for","old":"N=100","new":"N=500"}`
* `{"t":"tool","id":"tc_5","name":"list_dir","path":"/tmp"}`
* `{"t":"tool","id":"tc_6","name":"sys_info"}`

This eliminates nested JSON parsing and dynamic heap trees on the 65C816 entirely—the client only needs a ~150-line flat key/value JSON scanner and string escaper.

---

## 5. Agent Tool Specification (Executed Locally on FUZIX 0.5)

When `/bin/ai` is invoked with `-a` / `--agent` (or toggled via `/agent on`), the host proxy includes schemas for 6 local tools in the LLM request and injects a concise FUZIX 0.5 system prompt describing the AIM-65 NEO environment.

### 5.1 Local Tool Catalog

| Tool Name | Flat Parameters | FUZIX Implementation | Safety Gate | Output Cap |
| :--- | :--- | :--- | :---: | :---: |
| **`run_shell`** | `cmd` (string) | `pipe()` + `fork()` + `dup2()` + `execve("/bin/sh", ["sh", "-c", cmd])` + `waitpid()` | **Always prompt** `[y/n/a]` | 3,072 B (head 1.5 KB + tail 1.5 KB) |
| **`read_file`** | `path`, `start` (opt, default 1), `lines` (opt, default 80) | POSIX `open()`/`read()`, numbered lines (`12: ...`), rejects binary files (NUL check) | Auto-allow (read-only) or prompt in strict mode | 3,072 B |
| **`write_file`** | `path`, `text` | Atomic-style overwrite (`open(O_WRONLY\|O_CREAT\|O_TRUNC, 0644)`), shows line count & byte size | **Always prompt** `[y/n/a]` | Status + bytes written |
| **`edit_file`** | `path`, `old`, `new` | Exact single-match search-and-replace in a 16 KiB static buffer; rejects ambiguous or missing matches | **Always prompt** `[y/n/a]` (prints compact diff preview) | Status + match line |
| **`list_dir`** | `path` (default `.`) | `opendir()`/`readdir()` + `stat()` emitting `type size name` lines | Auto-allow (read-only) | 3,072 B (max 100 entries) |
| **`sys_info`** | *(none)* | Collects `uname`, `getcwd()`, `/bin/free` bank summary, `/bin/fpu status`, and RTC time | Auto-allow (read-only) | ~512 B |

### 5.2 Interactive Approval & Loop Guards

Before running any mutating or shell tool, `/bin/ai` renders a clear amber prompt:

```text
[TOOL] run_shell: fort /tmp/sieve.for -o /tmp/sieve
Allow? [y]es / [n]o / [a]lways (this session) / [q]uit turn:
```

* **`y`:** Execute this single tool call.
* **`n`:** Deny execution and return `{"t":"tool_res","id":...,"ok":false,"out":"denied by user"}` so the model can adjust its plan.
* **`a`:** Auto-approve subsequent calls of the same tool type (e.g., `run_shell` or `write_file`) for the remainder of the current session.
* **`q`:** Cancel the agent turn and return immediately to the `ai>` prompt.
* **Max Tool Steps per Turn:** Enforced by the host proxy (default **8 tool calls** per user turn, configurable) to prevent infinite retry loops from burning OpenRouter's daily free quota.
* **Shell Command Timeout / Abort:** Pressing `Ctrl-C` while a child command is running sends `SIGINT` to the child process group and returns partial output plus `"interrupted by user"` to the agent.

---

## 6. Target Client Architecture (`/bin/ai` on FUZIX 0.5)

### 6.1 Build Target & Memory Budget

Built with Calypsi 65816 (`--code-model=large --data-model=large -O1`) as a **single-bank `0x80A8` executable** (`fuzix/userland/ai/` → `fuzix/userland/bin/ai.bin`), linked against `libsocket.a`, `libreadline.a`, and `libc.a`.

| Component | Source File (`fuzix/userland/ai/`) | Est. Code | Static Buffer / BSS |
| :--- | :--- | :---: | :---: |
| CLI, REPL & Slash Commands | `ai_main.c` | ~5 KB | ~1 KB |
| TCP Client & NDJSON Codec | `ai_proto.c` | ~4 KB | 4 KB line RX + 4 KB line TX |
| VT100 80-Col Wrapper & ANSI Markdown | `ai_render.c` | ~3 KB | 128 B word buffer |
| POSIX Tool Runner (`fork`/`pipe`/files) | `ai_tools.c` | ~6 KB | 16 KB edit buffer + 3 KB capture buffer |
| `libsocket.a` + `libreadline.a` + `libc.a` | *(linked libraries)* | ~16 KB | ~3 KB |
| **Total Single-Bank Footprint** | **`/bin/ai`** | **~34 KB** | **~28 KB** *(fits in 1 × 64 KB bank)* |

*(Note: If `edit_file` ever needs to patch files larger than 16 KiB, `ai_tools.c` can stream through a temporary file `<path>.tmp` + `rename()` using a 1 KiB sliding window—reducing static BSS by another 14 KiB and leaving generous headroom inside a single 64 KiB bank.)*

### 6.2 VT100 80-Column Streaming Renderer (`ai_render.c`)

* **Word-Boundary Wrapping:** Accumulates non-whitespace characters into a 64-byte word buffer; if `col + word_len >= term_cols` (default 80, queried or overridden via `-w`), emits `\r\n` before flushing the word.
* **Light Stateful Markdown Highlighting:**
  * `**bold**` → `\x1b[1m ... \x1b[0m`
  * `` `inline code` `` → `\x1b[36m ... \x1b[0m` (cyan)
  * ` ``` ` fenced code blocks → disables word-wrap, indents 2 spaces, renders in green (`\x1b[32m`) until closing fence
  * `# Heading` at column 0 → bold bright white (`\x1b[1;37m`)
  * `--plain` flag disables all ANSI escape sequences (ideal for piping `ai -1 "explain awk" > notes.txt`).

### 6.3 CLI Synopsis & Interactive Commands

```text
ai [options] [prompt...]
```

| Flag | Description |
| :--- | :--- |
| `-a`, `--agent` | Start in **Agent Mode** (enables local POSIX tools with `[y/n/a]` confirmation). |
| `-1`, `--once` | Single-shot non-interactive mode: run one prompt (from args or stdin pipe), print answer, and exit. |
| `-m <model>` | Request a specific model slug on startup (e.g., `openrouter/free`, `qwen2.5-coder:7b`). |
| `-H <host>` | Proxy host IP (default `127.0.0.1`). |
| `-p <port>` | Proxy TCP port (default `8765`). |
| `-y`, `--yes` | Auto-approve read/write/shell tools without prompting *(use with care in automated scripts)*. |
| `--plain` | Disable ANSI colors/styling (clean text for redirection/pipes). |
| `-r` | Display model reasoning/thinking tokens if provided by the backend. |

**Interactive Slash Commands (at the `ai>` prompt):**

| Command | Action |
| :--- | :--- |
| `/agent [on\|off]` | Toggle local POSIX tool calling mid-session. |
| `/model [name]` | Show or switch the active LLM model on the proxy. |
| `/clear` | Clear conversation history on the proxy. |
| `/compact` | Ask the proxy to summarize/trim older turns to save tokens. |
| `/status` | Display provider, resolved model, turn count, token totals, and remaining rate limit. |
| `/cd <dir>` | Change `/bin/ai`'s working directory and sync `cwd` to the proxy. |
| `/help` | Print command summary. |
| `/quit` or `Ctrl-D` | Send `bye` and exit cleanly. |

**Unix Pipeline Support (`-1`):**
```text
$ cat broken.for | ai -1 --plain "Find the Fortran 77 syntax bug in this file"
$ fort sieve.for 2>&1 | ai -1 "Explain this compiler error"
```

---

## 7. Host Thin Proxy Architecture (`tools/ai_proxy.py`)

### 7.1 Hosting & Lifecycle

The proxy is implemented as a zero-external-dependency Python 3 module (`tools/ai_proxy.py`, using `asyncio` + stdlib `urllib`/`ssl` or `httpx` if present in `.venv`) that runs in either of two modes:

1. **Embedded in `tools/neo_term.py` (Default):** Automatically starts on `127.0.0.1:8765` whenever the Web Terminal concentrator launches (disable with `--no-ai-proxy`).
2. **Standalone CLI (`python3 tools/ai_proxy.py`):** Useful for running alongside the 65C816 simulator or headless tests.

### 7.2 Provider Backends & Configuration

Host configuration is loaded from environment variables or `~/.aim65_ai.env` (chmod `0600`, never inside the repo or SD image):

```ini
# ~/.aim65_ai.env (Host-only — never copied to SD card)
AI_PROVIDER=openrouter          # openrouter | ollama | openai
OPENROUTER_API_KEY=sk-or-v1-... # Free account: 50 req/day; $10 credit: 1000 req/day
OPENROUTER_MODEL=openrouter/free
OLLAMA_HOST=http://127.0.0.1:11434
OLLAMA_MODEL=qwen2.5-coder:7b
AI_PROXY_PORT=8765
AI_MAX_TOOL_STEPS=8
AI_MAX_HISTORY_CHARS=48000
```

| Provider | Upstream Endpoint | Auth Header | Notes |
| :--- | :--- | :--- | :--- |
| **`openrouter`** *(default)* | `https://openrouter.ai/api/v1/chat/completions` | `Authorization: Bearer $OPENROUTER_API_KEY` | Sends `HTTP-Referer` & `X-Title: AIM-65 NEO FUZIX`. Default model `openrouter/free` auto-selects an available `$0` open-weight model supporting `tools`. |
| **`ollama`** | `http://127.0.0.1:11434/v1/chat/completions` | *(none)* | 100% local, zero cost, unlimited requests, ideal for offline classrooms. |
| **`openai`** *(generic)* | `$OPENAI_BASE_URL/chat/completions` | `Authorization: Bearer $OPENAI_API_KEY` | Drop-in support for Groq, Cerebras, OpenAI, or any OpenAI-compatible gateway. |

### 7.3 FUZIX-Tailored System Prompt (Injected by Proxy)

In `agent` mode, the proxy prepends a compact (~300-token) system prompt giving the model accurate knowledge of the target machine so it writes valid code on the first try:
* Target OS & CPU: **FUZIX 0.5** on **WDC W65C816S (8 MHz)**, 80×24 VT100 terminal, 31 × 64 KiB SRAM banks.
* Available native tools in `/bin/`: `sh`, `fsh`, `fort` (ANSI Fortran 77 Subset), `go` (Go `.GOZ` runner), `python` (MicroPython v1.29), `ubasic`, `as`/`ld`/`nm`/`ar`/`make` (6502/65C816 toolchain), `nano`, `fpu`, `ps`, `free`, `df`, `grep`, `sed`, `diff`, `find`, `man`.
* Behavioral rules: Keep answers concise for an 80-column screen; check errors after compiling; prefer small focused edits (`edit_file`) over full rewrites; respect the 3 KiB tool output window.

### 7.4 Stream Normalization & Error Handling

* **Upstream SSE Parsing:** Consumes `text/event-stream` (`data: {...}`) chunks, merges fragmented `tool_calls` deltas on the host, and only emits a single validated `{"t":"tool",...}` line to the 65C816 once the upstream model finishes emitting the tool call (`finish_reason == "tool_calls"`).
* **OpenRouter Free-Tier Safeguards:**
  * Detects HTTP `429` (rate limit) and `503` (upstream free provider busy), surfaces a clean `{"t":"err","code":429,"s":"..."}` with reset time or a hint to switch to `/model ollama`.
  * Enforces `AI_MAX_HISTORY_CHARS` by automatically summarizing or dropping the oldest non-system message pairs before each request so free-tier context windows are never exceeded.
  * Strips reasoning/thought tokens unless the client requests them (`think: true`), preventing silent token storms from flooding the 115200-baud UART.

---

## 8. Security & Safety Model

1. **Loopback-Only Proxy Binding:** `ai_proxy.py` binds exclusively to `127.0.0.1` so no other machine on the LAN can reach your API keys.
2. **Zero Secrets on Target Hardware:** No API keys exist in `/etc/`, `/root/`, or `build/fuzix_sd.img`. Sharing or flashing SD images never leaks credentials.
3. **Human-in-the-Loop Tool Execution:** In `--agent` mode, `run_shell`, `write_file`, and `edit_file` default to explicit `[y/n/a]` confirmation on the terminal before executing on FUZIX.
4. **Output & Line Length Bounds:** Both sides enforce the 4,096-byte NDJSON line limit, preventing memory corruption or runaway UART floods on the 65C816.
5. **Free-Tier Privacy Notice:** On startup with `openrouter/free`, `/bin/ai` prints a one-line notice reminding users that free OpenRouter providers may log prompts—do not pass confidential data.

---

## 9. Phased Implementation Plan

### Phase 1 — Host Thin Proxy (`tools/ai_proxy.py`) & Mock Test Harness
* **Deliverables:**
  * Implement `tools/ai_proxy.py` speaking the NEO-AI v1 NDJSON protocol over `127.0.0.1:8765`.
  * Support `openrouter` (`openrouter/free`), `ollama`, `openai`-compatible backends, plus a built-in `--mock` deterministic responder for CI testing.
  * Hook optional auto-start into `tools/neo_term.py` (`--ai-proxy` / `--no-ai-proxy`).
* **Exit Gate:** Host Python unit test (`tests/test_ai_proxy.py`) verifies NDJSON framing, SSE delta streaming, tool-call argument flattening, `cancel`, `429` handling, and history compaction.

### Phase 2 — Native FUZIX Streaming Chat Client (`/bin/ai`)
* **Deliverables:**
  * Implement `fuzix/userland/ai/{ai_main.c, ai_proto.c, ai_render.c}` using `libsocket.a` and `libreadline.a`.
  * Register `ai` in `fuzix/tools/build_userland.py` and `fuzix/Makefile` (`USER_SRCS`).
  * Support interactive REPL, `-1` single-shot / stdin pipe mode, slash commands (`/clear`, `/model`, `/status`, `/quit`), 80-col word wrap, ANSI Markdown styling, and `Ctrl-C` stream cancellation.
* **Exit Gate:** Single-bank `0x80A8` build passes; simulator test boots FUZIX, connects `/bin/ai` over NEO-MUX Channel 5 to the mock proxy, verifies live streaming, piping (`echo ... | ai -1`), and zero bank leaks via `/bin/free`.

### Phase 3 — Local POSIX Agent Tools (`--agent`)
* **Deliverables:**
  * Implement `fuzix/userland/ai/ai_tools.c`: `run_shell` (`fork`/`pipe`/`execve`/`waitpid`), `read_file`, `write_file`, `edit_file` (streaming temp-file patcher), `list_dir`, and `sys_info`.
  * Implement interactive `[y/n/a/q]` confirmation prompt and 3 KiB head+tail output truncation.
* **Exit Gate:** End-to-end simulator test (`tests/test_fuzix_ai.py`) drives a scripted multi-step agent turn where the mock proxy instructs `/bin/ai --agent` to write a Fortran 77 (or assembly) source file, compile it with `/bin/fort`, run the compiled binary, inspect stdout, and report the final result.

### Phase 4 — Live Backend Validation (OpenRouter Free & Local Ollama)
* **Deliverables:**
  * Manual & optional integration verification against live `openrouter/free` and local `ollama` (`qwen2.5-coder` / `llama3.2`) via `tools/neo_term.py` Web Terminal (both simulator and physical AIM-65 NEO).
  * Tune system prompt, chunk pacing, and `429` UX messages based on real 115200-baud UART sessions.
* **Exit Gate:** Verified live multi-turn chat and end-to-end autonomous compile-and-run coding session on FUZIX via OpenRouter free tier and Ollama.

### Phase 5 — Documentation, Man Page & Packaging
* **Deliverables:**
  * Add `fuzix/man/src/man1/ai.1` (`marksman` format) and rebuild the man corpus (`make -C fuzix man sd`).
  * Add User Guide (`web/docs/Fuzix_UNIX/AI_Agent/Fuzix_AI_User_Guide.md`) covering OpenRouter setup, Ollama offline mode, slash commands, and agent workflows.
  * Update `fuzix/README.md` and `web/fuzix.html` with `/bin/ai`.
* **Exit Gate:** `make fuzix && pytest tests/test_fuzix_ai.py tests/test_fuzix_man.py` passes with zero regressions.

---

## 10. File Map Summary

| Path | Role |
| :--- | :--- |
| `tools/ai_proxy.py` | Host Thin AI Proxy (NEO-AI v1 NDJSON ↔ OpenRouter / Ollama / OpenAI-compatible SSE + `--mock` mode) |
| `tools/neo_term.py` | Web Terminal concentrator integration (auto-launches `ai_proxy.py` on `127.0.0.1:8765`) |
| `fuzix/userland/ai/ai.h` | Shared structs, protocol constants (`AI_MAX_LINE = 4096`), and module prototypes |
| `fuzix/userland/ai/ai_main.c` | CLI parser, `libreadline` REPL, slash commands, `SIGINT` handler, main agent loop |
| `fuzix/userland/ai/ai_proto.c` | `libsocket.a` TCP transport and flat NDJSON scanner/emitter |
| `fuzix/userland/ai/ai_render.c` | 80-column word-wrapper and stateful VT100 ANSI Markdown renderer |
| `fuzix/userland/ai/ai_tools.c` | Local POSIX tool executor (`run_shell`, `read_file`, `write_file`, `edit_file`, `list_dir`, `sys_info`) & `[y/n/a]` gate |
| `fuzix/man/src/man1/ai.1` | On-system `man ai` manual page |
| `tests/test_ai_proxy.py` | Fast host pytest suite for proxy protocol, SSE parsing, flattening, and rate limits |
| `tests/test_fuzix_ai.py` | End-to-end 65C816 FUZIX simulator suite (streaming chat, pipes, multi-step agent compile-and-run) |
