# AIM-65 NEO Web Terminal — User Manual

## 1. What the AIM-65 NEO Web Terminal Is

The **AIM-65 NEO Web Terminal Concentrator** (`tools/neo_term.py`) is a browser-based, multi-session terminal application for operating an AIM-65 NEO (either physical hardware over USB-UART or the `aim65_neo_sim` simulator) alongside local Mac/Linux host shells.

Running entirely on `localhost` with vendored offline `xterm.js` assets (`tools/static/`), it turns the AIM-65 NEO's single 115200-baud UART Channel A cable into:

* **Raw Single-Console Mode (`MONITOR / SD-DOS · RAW`)** for the bare-metal AIM-65 Monitor (`<`), SD-DOS (`SD>`), and early FUZIX boot output.
* **Multiplexed FUZIX Mode (`FUZIX · MUX 4CH + TCP/IP`)** using the **NEO-MUX v1** protocol: up to **4 independent FUZIX login terminals (`/dev/tty1`–`/dev/tty4`)** plus **Channel 5 host-offloaded TCP/IP networking (`/dev/sock0`–`/dev/sock3`)** running concurrently over the same cable.

### Capabilities at a Glance

* **Multiple side-by-side terminals:** Switch between Single (`▭`), Split 2-pane (`◫`), and 4-pane Grid (`⊞`) views.
* **Automatic OS mode switching:** Detects FUZIX's invisible boot beacon (`ESC _ NEO-MUX 1 ESC \`) to enable 4-channel NEO-MUX automatically, and falls back to Raw mode automatically on `reboot` or hardware Reset into Monitor `<`.
* **Host-offloaded TCP/UDP/DNS/TLS networking:** Gives FUZIX shells and MicroPython real internet/LAN access (`httpget`, `ntpdate`, `nc`, `import socket`) with no Ethernet card, no OS root privileges, and no TUN/TAP or NAT configuration.
* **Session ergonomics:** Activity highlight badges on background tabs, inline session renaming (double-click pane name), clipboard copy/paste with configurable paste pacing, `BREAK` (`Ctrl-C`), serial reconnect (`⟳`), `.log` export (`⤓`), phosphor themes, and optional `SYNC` keyboard broadcast.
* **Offline-ready:** Uses local `tools/static/xterm.min.js` and `xterm.min.css` automatically when present.

### Important Limitations

* **Monitor/SD-DOS and FUZIX are mutually exclusive:** The AIM-65 NEO runs *either* bare-metal Monitor/SD-DOS *or* FUZIX at any moment — never both at once. While in Monitor/SD-DOS (`RAW`), only Console 1 is active; any extra FUZIX panes (`TTY 2`–`TTY 4`) pause automatically, and TCP/IP networking is inactive until FUZIX boots.
* **Networking requires `neo_term.py` in NEO-MUX mode:** Plain serial emulators (`screen`, `minicom`, `picocom`) only see raw `/dev/tty1` bytes and do not proxy Channel 5. If you want TCP/IP commands to work (including from the standalone RP2040 LCD + CH9350 keyboard console `/dev/tty5`), `neo_term.py` must be connected on UART Channel A in MUX mode.
* **4 concurrent sockets system-wide:** FUZIX exposes `/dev/sock0`–`/dev/sock3` (up to 4 simultaneously open sockets shared across all running processes).
* **Single physical serial owner:** Only one process on your Mac/PC may open `/dev/cu.usbserial-*` at a time. Close `screen`/`picocom` before connecting `neo_term.py`.

---

## 2. Launching the Web Terminal

```bash
# 1. Simulator + Web Terminal (auto-starts aim65_neo_sim with dual_sd.img and opens browser)
./run_sim.sh --web

# 2. Physical AIM-65 NEO over USB-UART (115200 8N1 + Auto-RTS/CTS)
python3 ./tools/neo_term.py --auto-serial /dev/cu.usbserial-XXXX --open

# 3. Hot-attach to an already-booted FUZIX system over USB-UART
python3 ./tools/neo_term.py --auto-serial /dev/cu.usbserial-XXXX --mux --open

# 4. Launch empty (open Serial or Local Mac Shell sessions from the UI)
python3 ./tools/neo_term.py --open
```

Common command-line flags:

| Flag | Default | Purpose |
| :--- | :--- | :--- |
| `--host` | `127.0.0.1` | Bind address for the local web server |
| `--port` | `8650` | HTTP/WebSocket port (`[http://127.0.0.1:8650](http://127.0.0.1:8650)`) |
| `--open` | off | Automatically open the UI in your default browser |
| `--auto-serial <port>` | none | Open a USB serial device (`/dev/cu.usbserial-*`) or simulator TCP endpoint (`socket://127.0.0.1:9650`) on startup |
| `--mux` | off | Immediately send a NEO-MUX v1 `HELLO` handshake (use when attaching to an already-running FUZIX instance) |

---

## 3. Session Types, User Configuration & NEO-MUX Channels

### 3.1 The Two Session Transports

Click **`+ NEW`** (`Ctrl + Alt + T`) to open a session:

1. **SERIAL (AIM-65 NEO Hardware or Simulator)**
   * Owns the single USB-UART or `socket://127.0.0.1:<port>` connection via `MuxController`.
   * Starts in **Monitor / SD-DOS (`RAW`)** mode (1 console). Once FUZIX boots, switches automatically to **FUZIX (`MUX 4CH + TCP/IP`)**, unlocking the **`+ FUZIX TTY`** button in the toolbar to open `/dev/tty2`–`/dev/tty4`.
   * On hardware, always uses hardware flow control (`115200 8N1`, XR68M752 Auto-RTS/CTS) through a single-owner I/O loop.
2. **LOCAL MAC SHELL**
   * Spawns your real host shell (`$SHELL`, e.g., `/bin/zsh` on macOS) inside a native PTY (`PtyTransport`).
   * Useful side-by-side in Split or Grid view: run `make`, inspect `git`, start a local Python HTTP/TCP test server (`python3 -m http.server 8000`), or run `nc -l` on your Mac right next to your live FUZIX pane.

### 3.2 User Configuration & Persistence

Open **Settings (`⚙`)** in the top toolbar to customize the workspace. UI preferences persist in browser `localStorage` (`neo.set2`, `neo.layout`, `neo.active`), while open sessions and `SYNC` state are saved server-side in `tools/.neo_term_sessions.json`.

| Setting | Default | Notes |
| :--- | :--- | :--- |
| **Phosphor Theme** | `GREEN CRT` | Cycle quickly with toolbar `◐` (`GREEN CRT`, `AMBER LED`, `THERMAL` paper) |
| **Font Size** | `14 px` | Adjustable `11 px`–`22 px`; terminals auto-refit and notify FUZIX (`SIGWINCH`) |
| **CRT Scanlines** | On | Subtle horizontal scanline overlay |
| **Local Echo (raw serial)** | Off | Enable only if talking to a bare-metal target that does not echo typed characters |
| **Audible Bell** | Off | Plays browser bell on ASCII `0x07` |
| **Scrollback Lines** | `5000` | Choose `1000`, `5000`, or `20000` lines per pane |
| **Paste Pacing (chunk / delay ms)** | `64 chars / 15 ms` | Throttles clipboard pastes in **RAW** mode (Monitor/SD-DOS/`fsh`-friendly). In **FUZIX MUX** mode, pacing delay drops to `0 ms` automatically because NEO-MUX enforces per-channel credit flow control. |

### 3.3 How NEO-MUX v1 Channels Work

When FUZIX boots, `/init` emits an invisible ECMA-48 APC sequence (`ESC _ NEO-MUX 1 ESC \`). Plain terminals ignore it, while `neo_term.py` responds with a COBS-framed `HELLO` handshake. Once active, UART Channel A carries 6 logical channels simultaneously:

| Channel | Mapped Device | Purpose |
| :---: | :--- | :--- |
| **0** | Kernel Control | `HELLO`, `PING`/`PONG`, `BYE`, and framed kernel `kprintf()` diagnostics |
| **1** | `/dev/tty1` | Primary FUZIX login console (always spawned at boot; also serves as Raw console) |
| **2** | `/dev/tty2` | On-demand FUZIX login terminal (spawned via `SIGUSR1` when opened in UI) |
| **3** | `/dev/tty3` | On-demand FUZIX login terminal |
| **4** | `/dev/tty4` | On-demand FUZIX login terminal |
| **5** | `/dev/sock0`–`/dev/sock3` | Binary TCP/UDP/DNS/TLS socket RPC tunnel to `NetProxy` in `neo_term.py` |

**Memory-friendly lazy TTYs:** Idle channels `tty2`–`tty4` do **not** run `getty` until you click **`+ FUZIX TTY`**, saving 192 KiB (3 × 64 KiB user banks) of AIM-65 NEO RAM. Closing a secondary pane sends `MUX_CLOSE` (`SIGHUP`), reaps the shell, and immediately returns its 64 KiB bank to the free pool.

**Monitor/SD-DOS ↔ FUZIX Transitions:**
* **Entering FUZIX:** The header indicator flips from amber **`MONITOR / SD-DOS · RAW (1 CH)`** to green **`FUZIX · MUX 4CH + TCP/IP`**, a transition notice appears, `+ FUZIX TTY` becomes available, and any parked `TTY 2`–`TTY 4` panes resume automatically.
* **Returning to Monitor/SD-DOS (`reboot` or Reset):** FUZIX sends `MUX_BYE` (or hardware Reset emits raw Monitor text). The header flips back to amber **`MONITOR / SD-DOS · RAW (1 CH)`**, open host sockets on Channel 5 are cleanly closed, `TTY 1` returns to Monitor `<` / `SD>`, and any open `TTY 2`–`TTY 4` panes display a paused overlay until FUZIX boots again.
* **Manual override:** Click the mode toggle button next to the OS pill to force **`ATTACH FUZIX MUX`** (hot-attach after reconnecting a cable) or **`DROP TO RAW`**.

---

## 4. TCP/IP Networking Over UART (Why & What You Can Do)

### 4.1 Why Host-Offloaded TCP/IP Over UART (Channel 5)?

The AIM-65 NEO has no onboard Ethernet port, UART Channel B is dedicated to the SC18IM704 I²C bridge (DS3231M RTC + RP2040 LCD), and running a full 65C816 SLIP/uIP stack (`CONFIG_NET_NATIVE` / `netd-slip`) has two major drawbacks:

1. It requires privileged host OS TUN/TAP + NAT routing setup on macOS/Linux/Windows.
2. A 65C816 cannot perform modern TLS 1.2/1.3 cryptography needed for real-world HTTPS websites.

Instead, the AIM-65 NEO uses **Host-Offloaded Networking (Option B)**:
* **FUZIX Kernel (`devsock.c` in Bank `$27` Flash XIP):** Exposes `/dev/sock0`–`/dev/sock3`, forwarding compact binary socket RPCs over **NEO-MUX Channel 5** without interfering with interactive typing on `tty1`–`tty4`.
* **Host Concentrator (`NetProxy` in `tools/neo_term.py`):** Translates those RPCs into native host OS `socket` and `ssl` calls (TCP, UDP, DNS, and full TLS/HTTPS).
* **FUZIX Userland (`libsocket.a`):** Provides standard BSD headers (`<sys/socket.h>`, `<netinet/in.h>`, `<arpa/inet.h>`, `<netdb.h>`) plus `neo_tls_connect()` so CLI utilities, MicroPython, and your own C programs use normal socket APIs.

### 4.2 Where Networking Commands Run

* **Any `neo_term.py` FUZIX pane (`tty1`–`tty4`):** Yes — Channel 5 is shared kernel-wide across all processes.
* **Standalone local console (`/dev/tty5`, RP2040 80×24 LCD + CH9350 keyboard):** Yes, as long as `neo_term.py` is attached on UART A in NEO-MUX mode.
* **Plain serial terminal (`screen`, `minicom`, `picocom`):** No — raw serial terminals do not implement NEO-MUX Channel 5.

### 4.3 Available Networking Commands & APIs

| Tool / Library | Location | What It Does |
| :--- | :--- | :--- |
| **`httpget`** | `/bin/httpget` | Downloads files over **HTTP** or **HTTPS (TLS)** via host `NetProxy`, writing to stdout or an SD-card file |
| **`ntpdate`** | `/bin/ntpdate` | Queries an NTP (UDP port 123) server and optionally updates the FUZIX system clock |
| **`nc`** | `/bin/nc` | Netcat client & listener for raw TCP or UDP connections, host-to-NEO piping, and simple file transfers |
| **`python` (`socket`)** | `/bin/python` | MicroPython v1.29.0 built-in `socket` module supporting TCP, UDP, DNS (`getaddrinfo`), server sockets, and TLS |
| **`libsocket.a`** | Host cross-build (`fuzix/build/libc/`) | BSD socket C library for compiling custom networked FUZIX C applications with Calypsi 65816 |

### 4.4 How System Time Is Synced

FUZIX maintains time using two layers that work together:

1. **At boot (Hardware RTC):** `/init` runs `/bin/setdate`, which reads the onboard **DS3231M battery-backed RTC** via `/dev/rtc` (over UART B / SC18IM704 I²C) and sets the FUZIX kernel wall clock immediately — even with no network connection.
2. **Over the network (`ntpdate`):** Once `neo_term.py` is in MUX mode, run `ntpdate` to query an NTP server over UDP port 123 via Channel 5 and synchronize the FUZIX clock (as `root`):
```sh
# Query an NTP server and set the FUZIX kernel clock (root required; optional port defaults to 123)
ntpdate pool.ntp.org
date
```
*(If you also want to persist the synced time into the DS3231M hardware RTC, use `/bin/setdate` after syncing.)*

---

## 5. Practical Examples (Especially TCP/IP)

### Example 1: Fetch a Web Page Over HTTPS Directly to the SD Card (`httpget`)

Because `NetProxy` terminates TLS using your host OS certificate store, the 65C816 can fetch modern HTTPS URLs cleanly:

```sh
# Print an HTTP response to the terminal
httpget [http://example.com/](http://example.com/)

# Download an HTTPS page directly to a file on the FUZIX SD card
httpget [https://example.com/](https://example.com/) /tmp/example.html
ls -l /tmp/example.html
head -10 /tmp/example.html
```

### Example 2: Fast File Deploy From Your Mac Without Swapping SD Cards

Open a **Split (`◫`)** layout with a **Local Mac Shell** on the right and **FUZIX TTY 1** on the left:

1. **In the Local Mac Shell pane:**
```bash
cd /tmp && python3 -m http.server 8000
```
2. **In the FUZIX TTY 1 pane** (pull a script or compiled binary straight from your Mac):
```sh
httpget [http://127.0.0.1:8000/hello.py](http://127.0.0.1:8000/hello.py) /tmp/hello.py
python /tmp/hello.py
```

### Example 3: Bidirectional TCP Piping & Simple File Transfer (`nc`)

**Send a file from your Mac to FUZIX with `nc`:**

1. **In the FUZIX pane (listen on port 9001):**
```sh
nc -l 9001 > /tmp/received.txt
```
2. **In the Local Mac Shell pane:**
```bash
echo "Hello from macOS over NEO-MUX Channel 5!" | nc 127.0.0.1 9001
```
3. **Back in FUZIX:**
```sh
cat /tmp/received.txt
```

**Connect out from FUZIX to a TCP service:**
```sh
printf "GET / HTTP/1.0\r\nHost: example.com\r\n\r\n" | nc example.com 80 | head -12
```

### Example 4: Sync Time via NTP (`ntpdate`)

```sh
# Check current clock
date

# Sync against a public NTP pool (requires root)
ntpdate pool.ntp.org

# Verify updated timestamp
date
```

### Example 5: MicroPython Networking (`import socket`)

Run TCP, UDP, DNS, or HTTPS requests right inside `/bin/python` (in any `tty1`–`tty4` pane):

```python
import socket

# 1. DNS lookup
info = socket.getaddrinfo("example.com", 80)
print("Resolved:", info[0])

# 2. HTTP GET over TCP
s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
s.connect(info[0][-1])
s.send(b"GET / HTTP/1.0\r\nHost: example.com\r\n\r\n")
data = s.recv(256)
print(data.decode("utf-8", "replace"))
s.close()
```

You can also run one-liners directly from the FUZIX shell:

```sh
python -c 'import socket; print(socket.getaddrinfo("example.com", 80)[0][-1])'
```

### Example 6: Concurrent Multi-TTY Workflow

With FUZIX in **MUX 4CH + TCP/IP** mode and Grid (`⊞`) layout active:
* **TTY 1 (`root`):** Run `httpget` or `nc -l` while watching disk space (`df`) and free RAM banks (`free`).
* **TTY 2 (`neo`):** Run an interactive MicroPython REPL (`/bin/python`) querying a local API.
* **TTY 3 (`root`):** Edit a file in `/bin/vile` or monitor processes with `ps`.
* **Pane 4 (Local Mac Shell):** Serve files or inspect build logs locally.

---

## 6. Other Noteworthy Features & Tips

### Keyboard Shortcuts

| Shortcut | Action |
| :--- | :--- |
| `Alt + 1` … `Alt + 9` | Jump focus directly to session tab 1..9 |
| `Ctrl + Alt + T` | Open the **New Session** dialog |
| `Ctrl + Alt + W` | Close the active session (asks confirmation if alive) |
| `Ctrl + Alt + L` | Cycle layout: Single (`▭`) → Split (`◫`) → Grid (`⊞`) |
| `Ctrl + Alt + B` | Toggle **SYNC** keyboard broadcast across panes |
| `Cmd + C` (macOS) / `Ctrl + Shift + C` | Copy selected terminal text |
| Double-click pane title | Rename a session tab (persisted across reloads) |

### Safe `SYNC` Broadcast

Enabling **`SYNC`** sends keystrokes from the active pane to all open panes simultaneously — handy for running the same check on multiple FUZIX terminals. To prevent accidental damage, `neo_term.py` automatically **protects** panes sitting at a `login: ` prompt, `Password:` prompt, or the bare-metal Monitor `<` prompt from receiving broadcast input from another pane.

### Pane Header Controls

Each pane header provides quick actions:
* **`COPY` / `PASTE`:** Clipboard helpers (`PASTE` automatically disables throttling in FUZIX MUX mode and applies chunked pacing in RAW Monitor/SD-DOS mode).
* **`BRK` (Serial panes):** Sends a NEO-MUX `MUX_BREAK` (`SIGINT`) in FUZIX mode or `0x03` (`Ctrl-C`) in RAW mode.
* **`⟳` (Serial panes):** Reconnects the USB-UART or simulator TCP link without losing your terminal scrollback.
* **`⤓` (All panes):** Downloads up to 256 KiB of recent terminal output as `<session_name>.log`.
* **`✕`:** Closes the session. Closing a secondary FUZIX TTY (`TTY 2`–`TTY 4`) sends `MUX_CLOSE` and frees its 64 KiB RAM bank immediately.

### Activity Indicators & Multi-Browser Viewing

* Background tabs/panes that receive new output highlight with a **cyan accent** until you focus them.
* Multiple browser windows can connect to `[http://127.0.0.1:8650](http://127.0.0.1:8650)` simultaneously and watch the same live sessions (the status bar shows `N SESS · M VIEW`). New viewers automatically receive up to 64 KiB of recent replay buffer.

### Dual-Boot SD Cards & Booting Between OSes

On a dual-boot SD card (`build/dual_sd.img`):
* From Monitor `<`, enter SD-DOS (`6`), then type **`FUZIX`** to launch FUZIX (the Web Terminal transitions automatically from **MONITOR / SD-DOS · RAW (1 CH)** to **FUZIX · MUX 4CH + TCP/IP**).
* From FUZIX (`root`), run **`reboot`** (or press physical Reset while holding `ESC`) to return cleanly to Monitor `<` (the Web Terminal transitions back to **MONITOR / SD-DOS · RAW (1 CH)** automatically).
