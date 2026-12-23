# AIM-65 NEO FUZIX AI Agent (`/bin/ai`) — User Manual

## 1. Overview

`/bin/ai` is a native, single-bank 64 KiB (`0x80A8`) FUZIX 0.5 AI chat client and autonomous POSIX coding agent built specifically for the **AIM-65 NEO** (WDC W65C816S).

Despite running inside a single 64 KiB 16-bit UNIX user process (~52.1 KiB total text + data + BSS footprint, with zero `stdio` bloat), `/bin/ai` provides:
* **Live Streaming Chat:** Word-wrapped terminal output with inline ANSI/Markdown styling (`**bold**`, `` `code` ``, ` ```fenced blocks``` `, `# headings`, and dim `[think]` reasoning blocks).
* **Dual Backend Support:** Cloud inference via **OpenRouter** (including free-tier models) or 100% local/offline inference via **Ollama** on your host machine.
* **Autonomous POSIX Coding Agent (`-a`):** Six built-in local FUZIX tools (`read_file`, `write_file`, `edit_file`, `list_dir`, `sys_info`, `run_shell`) protected by an interactive **`[y/n/a/q]`** human-in-the-loop approval gate.

### How It Works

```text
+-----------------------------------+         NEO-MUX Ch. 5 TCP          +-----------------------------------+
|  AIM-65 NEO / FUZIX 0.5 (65C816)  |    (/dev/sock0..3 -> 127.0.0.1)    |   Host Mac / PC (Python 3)        |
|                                   |  <==============================>  |                                   |
|  /bin/ai (Single-Bank 64 KiB C)   |      NEO-AI v1 Compact NDJSON      |  neo_term.py / tools/ai_proxy.py  |
|  - REPL & ANSI Markdown Renderer  |         Port 8799 (Default)        |  - TLS 1.3 & HTTPS/SSE Client     |
|  - 6 POSIX Tools & [y/n/a/q] Gate |                                    |  - Conversation Context Window    |
+-----------------------------------+                                    |  - ~/.aim65_ai.env Key Storage    |
                                                                         +-----------------+-----------------+
                                                                                           |
                                                                            HTTPS / SSE    |    HTTP / NDJSON
                                                                        +------------------+------------------+
                                                                        |                                     |
                                                                        v                                     v
                                                               +-----------------+                   +-----------------+
                                                               |   OpenRouter    |                   |  Local Ollama   |
                                                               | (Cloud Models)  |                   | (127.0.0.1:11434|
                                                               +-----------------+                   +-----------------+
```

Heavy TLS encryption, Server-Sent Events (SSE) framing, multi-turn conversation history, and OpenAI tool-call JSON reassembly are handled on the host proxy, while `/bin/ai` executes native POSIX file and shell operations directly inside FUZIX.

---

## 2. Quick Start

### Zero-Config Launch (Simulator + Web Terminal)
When you boot the AIM-65 NEO simulator with the Web Terminal, the embedded AI proxy starts automatically on **`127.0.0.1:8799`** (kept separate from the `8765–8794` HTTP port pool used by `SD-Card_explorer.py` and `LogicAnalyzer.py`):

```bash
./run_sim.sh --web
```

Once logged into FUZIX, simply run `ai`—no environment variables or flags are required:

```sh
# Interactive chat REPL
ai

# Single-shot question from the UNIX shell
ai -1 "Explain the 65C816 native vs emulation mode flag."

# Interactive coding agent mode
ai -a
```

### Real Hardware Launch (USB Serial + Web Terminal)
When connected to a physical AIM-65 NEO board over USB UART, launch `neo_term.py` with `--mux` enabled so NEO-MUX Channel 5 TCP sockets are active:

```bash
.venv/bin/python3 tools/neo_term.py --auto-serial /dev/cu.usbserial-XXXX --mux --open
```

---

## 3. Configuring AI Backends & API Keys

> **Security Note:** API keys are **never** stored on the FUZIX SD card image or sent into 65C816 memory. They live exclusively on your host computer in `~/.aim65_ai.env` with `chmod 0600` permissions.

### Option A: OpenRouter (Cloud Models & Free Tier)
1. Open the **AIM-65 NEO Web Terminal** in your browser.
2. Click the **AI Settings** button (or open the **AI Backend & API Key** dialog if prompted on first launch).
3. Paste an API key from [https://openrouter.ai/keys](https://openrouter.ai/keys) and save.
4. Inside `ai`, select OpenRouter or a specific model:
   ```text
   ai> /model openrouter
   ai> /model openrouter/free
   ai> /model anthropic/claude-3.5-haiku
   ```
   *(Note: Free OpenRouter providers may log prompts; avoid sending sensitive data when using `*/free` models.)*

### Option B: Local Ollama (Offline / No API Key Required)
1. Make sure Ollama is running on your host machine (`ollama list` to check installed tags, e.g. `llama3.2:3b` or `gemma3:1b`).
2. Either click **Use Local Ollama** in the Web Terminal AI dialog, or switch directly from inside FUZIX:
   ```text
   ai> /model ollama:llama3.2:3b
   ```
   *(Tip: On memory- or disk-constrained laptops, prefer compact 1B–3B models such as `llama3.2:1b`, `llama3.2:3b`, or `gemma3:1b`, and run `ollama stop <model>` on the host when finished.)*

---

## 4. Command-Line Reference

### Synopsis
```sh
ai [options] [prompt...]
```

### Options

| Option | Description |
| :--- | :--- |
| `-a`, `--agent` | Enable local POSIX agent tools (`read_file`, `write_file`, `edit_file`, `list_dir`, `sys_info`, `run_shell`) with `[y/n/a/q]` confirmation prompts. |
| `-1`, `--once` | Single-shot mode: send the prompt (from CLI arguments and/or piped `stdin`), print the response to `stdout`, and exit. Automatically enabled when `stdin` is not a TTY. |
| `-m`, `--model <spec>` | Override the active provider/model for this session (e.g., `openrouter/free`, `ollama:llama3.2:3b`). |
| `-H`, `--host <ip>` | Proxy IPv4 address or hostname (default: `127.0.0.1`). |
| `-p`, `--port <num>` | Proxy TCP port (`1..65535`, default: `8799`). |
| `-w`, `--cols <num>` | Terminal word-wrap column width (`20..200`, default: `80`; use `-w 40` on narrow displays). |
| `-r`, `--show-reasoning` | Render model reasoning/thinking tokens in dim `[think]` blocks when supported by the model. |
| `--plain` | Disable ANSI color sequences and Markdown styling (automatically enabled when `stdout` is redirected/piped). |
| `-y`, `--yes` | Auto-approve all local agent tool executions without prompting. Use with care! |
| `-h`, `--help` | Print CLI usage summary and exit. |

### Exit Status Codes
* **`0`** — Clean completion (or user-cancelled turn).
* **`1`** — Invalid CLI option, empty prompt in `-1` mode, or unexpected socket drop mid-turn.
* **`2`** — Cannot connect to host proxy (check that `neo_term.py` or `ai_proxy.py` is running and NEO-MUX is active).
* **`3`** — Proxy protocol handshake failed (wrong port or non-NEO-AI service bound to that port).
* **`4`** — Upstream LLM / HTTP error returned by provider (e.g., HTTP `401`, `404`, or `429`).

---

## 5. Interactive REPL & Slash Commands

Running `ai` without `-1` opens an interactive session (`ai> `). Conversations retain multi-turn memory on the host proxy until you clear them or exit.

| Slash Command | Action |
| :--- | :--- |
| `/help` (or `/?`) | Display available slash commands. |
| `/status` | Show active provider, model name, API key status, mode (`chat`/`agent`), and session token counters. |
| `/model [spec]` | Show current backend, or switch live (e.g., `/model ollama:gemma3:1b`, `/model openrouter/free`). |
| `/agent [on\|off]` | Enable, disable, or check POSIX coding-agent tool access mid-session. |
| `/cd [dir]` | Print current working directory, or change `/bin/ai`'s working directory and sync it to the proxy's system prompt. |
| `/compact` | Trim older conversation turns on the proxy to free context-window tokens while preserving recent context. |
| `/clear` | Wipe the current conversation history cleanly. |
| `/quit` (`/exit`, `/q`) | Close the proxy session cleanly and return to the FUZIX shell (or press **`Ctrl-D`** at an empty prompt). |

### Interrupting a Response (`Ctrl-C`)
* **During streaming or tool execution:** Pressing **`Ctrl-C`** (`SIGINT`) immediately aborts the active turn, sends a `cancel` frame to stop upstream token generation, forwards `SIGINT` to any running child shell command, and returns you to `ai> ` without losing your session.
* **At an idle `ai> ` prompt:** Pressing **`Ctrl-C`** cancels the current input line and prints a fresh prompt.

---

## 6. Using UNIX Pipes & Shell Scripting

`/bin/ai` separates clean model content (`stdout`, fd `1`) from status banners, token metrics, and tool logs (`stderr`, fd `2`). When `stdout` is piped or redirected to a file, `--plain` is enabled automatically.

```sh
# Pipe command output into ai for analysis
df -k | ai -1 "Summarize free disk space on this FUZIX filesystem."

# Inspect compiler errors or assembly source
cat hello.s | ai -1 "Check this 65C816 assembly routine for 16-bit accumulator bugs:"

# Save clean Markdown/code output directly to a file
ai -1 "Write a POSIX sh script that prints numbers 1 to 10" > count.sh
```

---

## 7. POSIX Coding Agent Mode (`-a`)

Start `ai -a` (or run `/agent on` inside the REPL) to grant the model access to six local POSIX tools running directly on the AIM-65 NEO.

### Available Tools

| Tool | Access | Approval | Description & Single-Bank Safeguards |
| :--- | :--- | :--- | :--- |
| **`read_file`** | Read-only | Auto | Reads line-numbered slices (`start`, `lines`, up to 200 lines/call). Rejects binary files containing NUL bytes in the first 512 bytes. |
| **`list_dir`** | Read-only | Auto | Lists up to 100 directory entries with type flag (`-`, `d`, `c`, `b`, `p`) and byte size. |
| **`sys_info`** | Read-only | Auto | Reports `uname`, current working directory, `/bin/date`, `/bin/free` SRAM bank usage, and `/bin/fpu status`. |
| **`write_file`** | Mutating | **`[y/n/a/q]`** | Creates or overwrites a text file (`0644`, up to ~1,000 bytes per call). Displays target path, byte count, and line count before writing. |
| **`edit_file`** | Mutating | **`[y/n/a/q]`** | Atomic single-match search-and-replace patcher using a streaming sliding window and `.ai_edit.tmp` + `rename()`. Can safely patch files larger than 65C816 RAM. Previews `  - old` and `  + new` lines on `stderr`. |
| **`run_shell`** | Mutating | **`[y/n/a/q]`** | Runs `/bin/sh -c "<cmd>"` via `fork()` + `execve()` with `stdin` attached to `/dev/null`. Captures combined `stdout`+`stderr` using a head+tail ring buffer so verbose commands cannot exhaust memory. |

### The `[y/n/a/q]` Approval Gate

Whenever the model requests `write_file`, `edit_file`, or `run_shell`, `/bin/ai` pauses and shows the exact action:

```text
[TOOL] edit_file: /tmp/demo.sh
  - COUNT=5
  + COUNT=10
Allow? [y]es / [n]o / [a]lways / [q]uit turn:
```

* **`y` (Yes):** Execute this single tool call and return the output to the model.
* **`n` (No):** Deny the tool call; `/bin/ai` tells the model `"denied by user"` so it can adjust its plan.
* **`a` (Always):** Approve this tool category (`run_shell`, `write_file`, or `edit_file`) for the remainder of the current `/bin/ai` session without asking again.
* **`q` (Quit turn):** Immediately abort the tool call and cancel the rest of the assistant's turn.

> **Non-Interactive Safety:** If `stdin` is piped/non-interactive (e.g., `echo "..." | ai -a`), mutating tools are **automatically denied** unless you explicitly pass `-y` (`--yes`).

---

## 8. Advanced Setup: Custom Proxy & Environment Variables

### Running `ai_proxy.py` Standalone
If you are using a plain serial/socket workflow without `neo_term.py`, you can run the host proxy directly:

```bash
# Default port 8799
.venv/bin/python3 tools/ai_proxy.py

# Custom port or offline mock testing mode
.venv/bin/python3 tools/ai_proxy.py --port 8810
.venv/bin/python3 tools/ai_proxy.py --mock
```

### Overriding the Proxy Address Inside FUZIX (`AI_PROXY`)
If your proxy runs on a non-default host or port, pass `-H <host> -p <port>` on the command line or export `AI_PROXY` in FUZIX Bourne `sh` *(note: classic V7/FUZIX `sh` requires separate assignment and `export` statements)*:

```sh
AI_PROXY=127.0.0.1:8810
export AI_PROXY
ai
```

---

## 9. Troubleshooting

| Symptom / Message | Cause & Fix |
| :--- | :--- |
| `ai: cannot connect to host proxy 127.0.0.1:8799` | Ensure `./run_sim.sh --web`, `neo_term.py --mux`, or `tools/ai_proxy.py` is running on the host, and that NEO-MUX mode is active on the serial link. |
| `ai: handshake with host AI proxy failed` | The TCP port connected to an HTTP server (such as `FuzixExplorer`) instead of `ai_proxy.py`. Verify the proxy port (`8799` by default) or pass `-p <port>`. |
| `AI_PROXY=127.0.0.1:8799: is not an identifier` | FUZIX `/bin/sh` uses traditional Bourne syntax. Run `AI_PROXY=127.0.0.1:8799` on one line, then `export AI_PROXY` on the next (or run `/bin/fsh`). |
| `[KEY] No API key set on host...` | OpenRouter is selected without a key in `~/.aim65_ai.env`. Paste a key in the Web Terminal AI dialog, or run `/model ollama:<tag>` to use local Ollama. |
| `[ERR 404] HTTP 404: model '<name>' not found` | The requested Ollama model tag is not pulled locally. Run `ollama list` on your host Mac/PC and switch with `/model ollama:<installed-tag>`. |
| `[ERR 429] ...` | Upstream OpenRouter free-tier rate limit hit. Wait a few seconds and retry, or switch models with `/model`. |
| `[WARN] prompt truncated to fit frame limit` | Single prompts are capped at ~1 KiB (`AI_MAX_PROMPT = 1024`) to fit inside the single-bank 64 KiB memory budget. For larger files, use `-a` agent mode and ask `ai` to inspect the file with `read_file`. |

---

## 10. Related Manual Pages & Documentation

* **Inside FUZIX:** `man ai`, `man httpget`, `man nc`, `man fuzix-neo`
* **Source & Protocol Details:** `fuzix/userland/ai/README.md`
* **Host Proxy Implementation:** `tools/ai_proxy.py`