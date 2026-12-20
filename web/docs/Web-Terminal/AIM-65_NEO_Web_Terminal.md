# AIM-65 NEO Web Terminal & Multi-TTY Multiplexer

## 1. Overview

The **AIM-65 NEO Web Terminal Concentrator** provides a browser-based, multi-session terminal interface over a single physical USB-UART link (XR68M752 Channel A) or simulator TCP console socket. Paired with a multi-user FUZIX 0.5 `init`/`getty`/`login` stack and the **NEO-MUX v1** framing protocol, up to **four independent FUZIX login terminals (`/dev/tty1`–`/dev/tty4`)** plus **Channel 5 host-offloaded TCP/UDP/DNS/TLS networking (`/dev/sock0`–`/dev/sock3`)** run concurrently over one 115200-baud serial cable while remaining backward-compatible with the bare-metal AIM-65 Monitor (`<`), SD-DOS (`SD>`), and plain serial terminals (`screen`, `picocom`).

---

## 2. End-to-End Architecture

```text
Browser (xterm.js, 1-4 panes)
   │  WebSocket: binary TTY stream + JSON control (resize, open/close, link status)
   ▼
Host Concentrator (tools/neo_term.py, Python asyncio + aiohttp)
   ├── Manager ──► SerialLink / MuxController (single UART or asyncio TCP socket)
   │                  ├── Raw Mode (Monitor / SD-DOS / FUZIX early boot -> Chan 0)
   │                  ├── NEO-MUX v1 (COBS 0x00 framing + per-channel credits -> Chan 0..5)
   │                  └── NetProxy (Chan 5 -> host OS TCP, UDP, DNS & Python ssl TLS)
   └── Sessions ──► MuxChannelTransport(chan 1..4) | PtyTransport | DemoTransport
   │
   │  USB-UART (115200 8N1 + HW RTS/CTS) or localhost TCP (--console-tcp 9650)
   ▼
AIM-65 NEO (W65C816S, XR68M752 Ch A 64B FIFO) / aim65_neo_sim
   └── FUZIX 0.5 Kernel (Bank $27 XIP + Bank $00 RAM)
          ├── devtty.c: Raw/MUX state machine, COBS framer, round-robin TX, credit window
          ├── devsock.c: /dev/sock0..sock3 char driver tunneling socket RPCs on Chan 5
          ├── /dev/tty1..tty4 (4 NEO-MUX TTYs + 256B RX rings in KernelHighRam)
          ├── /dev/tty5 (independent local RP2040 80x24 LCD + CH9350 kbd via neo_console.c)
          └── /init (inittab supervisor: respawn tty1; ondemand SIGUSR1 tty2..tty5)
                 ├── getty /dev/tty1          ──► login ──► /bin/sh or /bin/fsh
                 ├── getty /dev/tty2 (lazy)   ──► login ──► /bin/sh or /bin/fsh
                 ├── getty /dev/tty3 (lazy)   ──► login ──► /bin/python / shell
                 └── getty /dev/tty4 (lazy)   ──► login ──► /bin/sh or /bin/fsh
```

### 2.1 NEO-Side Architecture Decision (Kernel `devtty.c` vs. Userland `muxd`)

| Option | Bank `$00` RAM | User RAM | Latency / CPU | Kernel `kprintf()` | Status |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **Option A: In-Kernel Mux (`devtty.c`)** | Code executes in Flash Bank `$27` XIP; `tbuf1..tbuf5` (1,280 B) & `mux_st` (~550 B) live in Bank `$00` `KernelHighRam` `zdata` (leaving `$A400..$A61B` shared with Monitor/CH9350) | **0 banks** (idle `tty2`..`tty4` spawn lazily via `SIGUSR1`) | Single copy, instant `Ctrl-C`/`SIGHUP`/`TIOCSWINSZ` | Cleanly framed on Chan 0 | **Implemented** |
| **Option B: Userland `/sbin/muxd` + `devpty.c`** | Kernel PTY tables only | 1 bank (64 KiB) | Double copy + context switch per burst | Must coordinate with `kputchar()` | Not needed with Bank `$27` XIP |

Because Channel B (`$00:A908`) is dedicated to the SC18IM704 I2C bridge (shared atomically between the DS3231M RTC and the local `/dev/tty5` RP2040 80x24 LCD), **all 4 NEO-MUX TTYs (`/dev/tty1`–`/dev/tty4`, `NEO_MUX_CHANS = 4`)** map cleanly onto UART Channel A (`$00:A900`) under Option A with zero extra 64 KiB user banks consumed.

### 2.2 Host-Side (`tools/neo_term.py`)

* **Web Server:** `aiohttp` serving a self-contained single-page `xterm.js` UI (with vendored local `xterm.js`/`xterm.css` under `tools/static/` so it works offline without CDN access).
* **Link-Layer Separation:** A single `SerialLink` / `MuxController` owned by `Manager` manages the physical serial port (`rtscts=True`, single dedicated I/O loop — no concurrent cross-thread `pyserial` reads/writes) or native `asyncio` TCP socket (`socket://127.0.0.1:9650`).
* **Per-Session Transports:**
  * `MuxChannelTransport(link, chan_id)`: binds a WebSocket pane to NEO channel `1..4` (or `0` in Raw mode), forwarding data, `OPEN`/`CLOSE`, `RESIZE`, and `BREAK`.
  * `PtyTransport`: local macOS/Linux shell for UI testing.
  * `DemoTransport`: in-process mock FUZIX shell.
* **Channel 5 Network Proxy (`NetProxy`):** Terminates binary socket RPCs from `devsock.c` (`/dev/sock0`–`/dev/sock3`) using the host OS's native `socket` and `ssl` stacks (TCP, UDP, DNS resolution, and TLS/HTTPS) with zero host TUN/TAP or root/NAT setup.

### 2.3 Simulator Integration (`aim65_neo_sim` & `run_sim.sh`)

Launching `./run_sim.sh --web` starts `aim65_neo_sim` with `--console-tcp <port>` (preferring `9650` for TCP and `8650` for the Web UI, and automatically picking free `127.0.0.1` ports if either is busy; mounting `build/dual_sd.img` by default) alongside `tools/neo_term.py --auto-serial socket://127.0.0.1:<port> --open`. `TcpConsoleAdapter` maintains an 8-bit transparent socket with a 4 KB TX history buffer so late-connecting clients immediately receive the `ROCKWELL AIM 65` or FUZIX boot banner.

---

## 3. Usage & Shortcuts

```bash
# Simulator + Web Terminal Concentrator (default dual_sd.img)
./run_sim.sh --web

# Physical AIM-65 NEO over USB-UART (115200 8N1 + Auto-RTS/CTS)
python3 ./tools/neo_term.py --auto-serial /dev/cu.usbserial-XXXX --open
```

* `Alt + 1..9`: Switch focus between terminal panes.
* `Ctrl + Alt + T`: Open a new session / attach next free NEO TTY channel.
* `Ctrl + Alt + W`: Close active session (sends `MUX_CLOSE` -> `SIGHUP` -> `getty` respawn).
* `Ctrl + Alt + L`: Cycle layout (Single -> Split 2 -> Grid 4).
* `Ctrl + Alt + B`: Toggle SYNC broadcast (optionally restricted to unlocked shell panes).

---

## 4. Protocols & APIs

### 4.1 Browser <-> Host WebSocket API

* **Binary Frames:** Raw TTY byte stream for the attached session.
* **Client -> Server JSON Control:**
  * `{"t": "resize", "cols": 80, "rows": 24}`
  * `{"t": "ping", "ms": 1700000000000}`
  * `{"t": "reconnect"}`
  * `{"t": "break"}`
  * `{"t": "mux_connect"}` / `{"t": "mux_disconnect"}`
* **Server -> Client JSON Control:**
  * `{"t": "hello", "session": "abc123", "alive": true, "chan": 1, "link_mode": "mux"}`
  * `{"t": "status", "alive": true, "rx": 1024, "tx": 512, "clients": 1}`
  * `{"t": "link_status", "ok": true, "mode": "raw|mux", "chans": 4, "err": ""}`
  * `{"t": "pong", "ms": 1700000000000}`

### 4.2 NEO-MUX v1 Wire Protocol (Host <-> NEO over UART A)

#### Framing: COBS + `0x00` Delimiter

Every MUX frame is encoded with **COBS (Consistent Overhead Byte Stuffing)** and terminated by a single `0x00` byte (with an optional leading `0x00` after idle/reset to flush noise). Because `0x00` never appears inside an encoded payload:

* Resynchronization after boot output, reset, or noise is **deterministic in O(1)** (discard until next `0x00`).
* Packet length is implicit from the delimiter (no `LEN` byte to desync).
* Worst-case COBS overhead for our 64-byte MTU is exactly **1 byte**.

#### Decoded Frame Format (2 to 66 bytes — No CRC Overhead)

```text
+--------------+----------+--------------------+
| VER_TYPE (1B)| CHAN (1B)| PAYLOAD (0..64 B)  |
+--------------+----------+--------------------+
  bits 7..6: version = 01 (v1 -> 0x40 | type)
  bits 5..0: frame type (0x01..0x0A)
  No per-frame CRC: USB bulk transfers carry hardware CRC-16 +XR68M752 Auto-RTS/CTS,
  and simulator links run over localhost TCP. Frame integrity is enforced by COBS 0x00
  framing, version/type/channel bounds checks, and a 2-byte 'N','M' magic in HELLO.
```

#### Channel Assignment

| Channel | Mapping | Purpose |
| :--- | :--- | :--- |
| `0` | Control / Kernel Console | Handshake, keepalive, and framed `kprintf()` / panic messages |
| `1` | `/dev/tty1` | Primary login terminal (also the Raw-mode console) |
| `2` | `/dev/tty2` | Secondary login terminal |
| `3` | `/dev/tty3` | Third login terminal |
| `4` | `/dev/tty4` | Fourth login terminal |
| `5` | `/dev/sock0`–`/dev/sock3` | Binary socket RPC tunnel (`devsock.c` <-> `NetProxy` TCP/UDP/DNS/TLS) |

*(Standalone local console `/dev/tty5` — RP2040 80x24 LCD over UART B/I2C + CH9350 USB keyboard — operates independently outside NEO-MUX; `NUM_DEV_TTY = 5`, `NEO_MUX_CHANS = 4`.)*

#### Frame Types

| Type | Name | Chan | Direction | Payload | Semantics |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `0x01` | `HELLO` | `0` | Both | `['N', 'M', ver=1, max_chans, mtu, flags]` | Host requests MUX; NEO verifies `'N','M'` magic, enters MUX mode, resets credits, replies `HELLO` ACK |
| `0x02` | `DATA` | `0..4` | Both | `1..64` raw bytes | Terminal I/O payload (consumes receiver credit on `chan 1..4`) |
| `0x03` | `CREDIT` | `1..4` | Both | `[add_bytes_u16_le]` | Grants additional RX window bytes (prevents head-of-line blocking) |
| `0x04` | `OPEN` | `1..4` | Host->NEO | `[cols_u8, rows_u8]` | Browser pane attached: raises carrier on `/dev/ttyN`, sets `winsize`, signals `/init` (`SIGUSR1`) to spawn `getty` on demand |
| `0x05` | `CLOSE` | `1..4` | Host->NEO | *(empty)* | Browser pane closed: drops carrier -> `tty_hangup()` -> `SIGHUP` -> `/init` reaps session and reclaims 64 KiB bank on `tty2..tty4` |
| `0x06` | `RESIZE` | `1..4` | Host->NEO | `[cols_u8, rows_u8]` | Updates `ttydata[N].winsize` (`TIOCSWINSZ`) and delivers `SIGWINCH` |
| `0x07` | `BREAK` | `1..4` | Host->NEO | *(empty)* | Delivers break / interrupt signal to `/dev/ttyN` |
| `0x08` | `PING` | `0` | Host->NEO | `[seq_u16_le]` | Keepalive probe (every 1.0 s when idle) |
| `0x09` | `PONG` | `0` | NEO->Host | `[seq_u16_le]` | Keepalive response |
| `0x0A` | `BYE` | `0` | Both | *(empty)* | Cleanly exits MUX mode back to raw UART A (sent by `plt_reboot()` before reset) |

#### Per-Channel Credit Flow Control & Fair TX Scheduling

* **Initial Credit:** On `HELLO` ACK (and `OPEN`), the NEO advertises `96` bytes of RX credit per channel (leaving 160 bytes of headroom in each 256-byte `ttyinq[N]` ring in `KernelHighRam`).
* **Credit Replenishment:** Whenever FUZIX drains `>= 32` bytes from `ttyinq[N]` (or the ring becomes empty with unacked bytes), the NEO emits a 6-byte `CREDIT` frame returning those bytes to the host.
* **Host Pacing:** `MuxController` tracks `tx_credit[chan]` per channel; large pastes on `tty1` pause *only* `tty1` when `tx_credit[1] == 0`, while `tty2..tty4` continue with zero latency (even `Ctrl-C` on `tty2` gets through immediately).
* **NEO TX Fairness:** The NEO TX engine serves channels `0..4` in round-robin order with a 64-byte max slice per frame so bulk output on one TTY never starves interactive echo on another.

#### Channel 5 Host-Offloaded Networking (`devsock.c` <-> `NetProxy`)

Rather than running upstream FUZIX's `CONFIG_NET_NATIVE` / `netd-slip` (uIP) stack—which requires host TUN/TAP + NAT configuration and cannot terminate modern TLS/HTTPS on a 65C816—NEO-MUX v1 multiplexes socket operations over **Channel 5**:

* **Kernel (`fuzix/platform-neo/devsock.c` in Bank `$27` XIP):** Exposes `/dev/sock0`–`/dev/sock3` (major 5, minors 0..3), multiplexing up to 4 concurrent sockets with per-slot RX ring buffers, TX credit pacing (`CREDIT` on Channel 5), and `di()`/`irqrestore()` atomic sleep transitions.
* **Userland (`libsocket.a` & Apps):** Provides BSD-style `<sys/socket.h>`, `<netinet/in.h>`, `<arpa/inet.h>`, and `<netdb.h>` (`socket`, `connect`, `bind`, `listen`, `accept`, `send`, `recv`, `sendto`, `recvfrom`, `gethostbyname`, plus `neo_tls_connect`), backing `/bin/nc`, `/bin/ntpdate`, `/bin/httpget`, and MicroPython's `socket` module (`modsocket_fuzix.c`).
* **Where Networking Utilities Can Run:**
  * **Any `neo_term.py` pane (`tty1`–`tty4`):** Supported—Channel 5 is shared kernel-wide across all processes and terminals.
  * **Standalone `/dev/tty5` (RP2040 LCD + CH9350 keyboard):** Supported whenever `tools/neo_term.py` is attached on UART A in NEO-MUX mode to proxy Channel 5.
  * **Plain serial terminals (`screen`, `minicom`, `picocom`):** Not supported—raw serial terminals do not speak NEO-MUX v1 Channel 5 (untethered standalone networking is reserved for a future Teensy Ethernet backend behind `/dev/sock`).

#### Safe Raw <-> MUX Coexistence (Zero Monitor `<` Interference)

1. **No Blind Probing:** Because Monitor `<` interprets single ASCII letters (`N`, `E`, `O`, `M`, `U`, `Z`) as live commands, `neo_term.py` **never** sends unsolicited probe bytes while in Raw mode.
2. **Invisible FUZIX Boot Beacon:** When `/init` completes boot (and enters multi-user mode), it emits the standard ECMA-48 APC sequence `ESC _ NEO-MUX 1 ESC \` (`1B 5F ... 1B 5C`). Plain terminals (`screen`, `picocom`, `xterm.js`) silently discard APC sequences with zero visual clutter.
3. **Automatic MUX Activation:** `neo_term.py` watches raw RX for the APC beacon and immediately replies `0x00 <COBS(HELLO)> 0x00`. FUZIX switches `devtty.c` into MUX mode, responds with `HELLO` ACK, and spawns/unlocks `tty1..tty4`.
4. **Hot-Attach (Post-Boot Reconnect):** In Raw mode, `devtty.c` also passively detects an incoming `0x00 <COBS(HELLO)> 0x00` packet (safe because `0x00` is ignored by `login:`/`sh`), triggered when the user clicks **"Connect MUX"** in the UI or launches with `--mux`.
5. **Reset / Reboot Fallback:** `plt_reboot()` emits `BYE` before resetting; if the user presses the physical Reset button, incoming non-COBS printable Monitor banner bytes (`ROCKWELL AIM 65`) trigger an immediate fallback to Raw Channel 0 mode. `MuxController` deliberately does **not** drop MUX on quiet or slow links (such as heavy simulator SD I/O), preventing host/target desynchronization during idle sessions.

---

## 5. Complete Implementation Plan (End-to-End)

### Phase 1: Multi-User Login & `/etc/inittab` `init` (NEO Side — Complete)

Deliver full Unix multi-user authentication on `/dev/tty1` before touching UART framing, keeping all existing automated tests green:

1. **Verify & Enable Auth `libc` Modules (`fuzix/tools/build_libc.py`):**
   * Ensure `crypt()`, `getpwent()`/`getpwnam()`/`getpwuid()`, `getgrent()`, `utmp` helpers, and `ttyname()` compile cleanly under Calypsi large model.
2. **Build Upstream Login Stack (`fuzix/tools/build_userland.py`):**
   * Add `/sbin/getty`, `/bin/login`, `/bin/passwd`, `/bin/su`, and `/bin/who` from `fuzix/upstream/fuzix-65816/Applications/util/` (patching any 24-bit large-model pointer/varargs issues cleanly in `fuzix/patches/`).
3. **Upgrade `/init` (`fuzix/userland/init.c`):**
   * Preserve AIM-65 NEO bootstrap: open `/dev/tty1`, remount `/` read-write, sync kernel TOD from `/dev/rtc`, initialize `/var/run/utmp`.
   * Parse `/etc/inittab` (`id:action:command`, supporting `sysinit`, `respawn`, and `once`) and supervise up to 4 TTY child PIDs in a `wait()` loop, automatically respawning `getty` on logout or `SIGHUP`.
   * Support `ondemand` entries in `/etc/inittab` (`tty2..tty4` and `/dev/tty5`) woken via `SIGUSR1` + `NEO_TIOC_CARRIER` (`0x004E`), so idle channels spawn zero `getty` processes and reserve **0 user RAM banks** at boot (saving 192 KiB for idle `tty2..tty4`).
   * **Test Suite Parity:** Support an optional `/etc/inittab` autologin mode or update the shared test boot helpers (`tests/test_fuzix_*.py`) to answer `login: root`, and add dedicated tests (`tests/test_fuzix_login.py`) covering:
     * `root` login, non-root `neo` login (verifying UID/GID, `$HOME`, and `EPERM` enforcement on `/bin/fpu` and `/bin/python` `machine.Pin`), wrong-password rejection, `passwd` password change + re-login, `su`, `who`, and `exit` -> `getty` respawn.
4. **Root Filesystem (`fuzix/tools/mk_sdcard.py`):**
   * Create `/etc/inittab`, `/etc/issue`, `/etc/passwd` (`root` UID 0 `/root`, `neo` UID 100 `/home/neo`), `/etc/group`, `/var/run/utmp`, `/root/`, `/home/neo/`, and device nodes `/dev/tty1`..`/dev/tty4` (major 2, minors 1..4).

### Phase 2: NEO-Side Kernel MUX Driver (`devtty.c` + `config.h` — Complete)

1. **Bank `$27` XIP Relocation & Multi-TTY Config (`neo_fuzix.scm`, `config.h`, `devtty.c`):**
   * Initially placed in reclaimed `$00:A100..$A7FF` SRAM; after whole-kernel Bank `$27` XIP freed Bank `$00`, `tbuf1..tbuf5` (five 256-byte RX rings) and `neo_mux_state` moved cleanly into Bank `$00` `KernelHighRam` `zdata`, leaving `$00:A400..$00:A4FF` (`MONRAM`/`DISP_EN`) and `$00:A500..$00:A61B` (CH9350 ring+state) shared cleanly across Monitor, SD-DOS, and FUZIX.
   * `NEO_MUX_CHANS = 4` (`/dev/tty1`..`/dev/tty4` on UART A) alongside `NUM_DEV_TTY = 5` (`/dev/tty5` standalone local console).
   * Carrier-detect (`CLOCAL` off on `tty2..tty5`) plus `MUX_OPEN` -> `SIGUSR1` + `NEO_TIOC_CARRIER` ensures unused MUX channels consume zero `getty` processes or 64 KiB banks until a browser tab opens.
2. **COBS Framing Engine (`fuzix/platform-neo/devtty.c`):**
   * Implement zero-CRC COBS encode/decode and a single-byte RX state machine fed from `tty_poll()` / XR68M752 RX FIFO (validating `VER_TYPE` version `01`, `CHAN <= 4`, and `'N','M'` magic on `HELLO`).
   * Implement Raw/MUX mode switching (`mux_active` flag):
     * Raw mode: identical to today's UART A behavior + passive `0x00 <COBS(HELLO)> 0x00` detection.
     * MUX mode: dispatches `DATA` -> `tty_inproc(chan, c)`, `OPEN` -> `tty_carrier_raise(chan)` + `winsize`, `CLOSE` -> `tty_carrier_drop(chan)` (`SIGHUP`), `RESIZE` -> `winsize` + `SIGWINCH`, `PING` -> `PONG`, `CREDIT` -> update TX window, `BYE` -> return to Raw mode.
   * Route `kputchar()` through Channel 0 framing when `mux_active != 0`, and emit `BYE` from `plt_reboot()`.
   * Round-robin TX drain (64-byte slices across `chan 0..4`) into the XR68M752 64-byte TX FIFO with credit replenishment (`CREDIT` frame whenever `>= 32` bytes drained).
3. **Kernel/Simulator Verification (`tests/test_fuzix_mux.py`):**
   * Unit-test COBS framing loopback, Raw -> APC beacon -> `HELLO` -> MUX transition, concurrent I/O on `tty1` + `tty2` (including simultaneous `/bin/sh` + `/bin/python`), `RESIZE` (`TIOCSWINSZ`), `CLOSE` -> `SIGHUP` -> `getty` respawn, credit backpressure under 2 KiB paste, and `reboot` -> `BYE` -> Raw Monitor `<` recovery.

### Phase 3: Host Concentrator Refactor (`tools/neo_term.py` — Complete)

1. **Fix Existing Bugs & Offline Packaging:**
   * Replace `serial.Serial(...)` with native `asyncio.open_connection` for `socket://` URLs and a single-owner serial reader/writer (`rtscts=True`, `serial_for_url`) for USB-UART ports.
   * Fix `on_start()` session deduplication when `--auto-serial` and `.neo_term_sessions.json` are both present.
   * Upgrade deprecated `asyncio.get_event_loop()` / `ensure_future()` to `get_running_loop()` / `create_task()`.
   * Vendor `xterm.min.js` and `xterm.min.css` locally under `tools/static/` so the web UI works completely offline.
2. **Implement `MuxController` & `MuxChannelTransport`:**
   * Move physical link ownership from `Session` to `Manager.link` (`MuxController`), supporting both **Raw Mode** (single Channel 0 session) and **NEO-MUX v1 Mode** (up to 4 concurrent `MuxChannelTransport` sessions mapped to `tty1..tty4`).
   * Implement APC beacon detector, COBS framer/deframer, 1.0 s `PING`/`PONG` keepalive (preserving MUX across slow simulator SD I/O; auto-falling back to Raw on `BYE` or Monitor banner), per-channel TX credit queue (eliminating blind paste delays in MUX mode), and `OPEN`/`CLOSE`/`RESIZE`/`BREAK` wiring.
3. **Web UI Enhancements:**
   * Display link status badge (`RAW` vs `MUX 4CH`) + manual **"Connect MUX"** / **"Raw"** toggle in header.
   * Clicking `+ NEW` while in MUX mode opens the next available NEO channel (`TTY 2`, `TTY 3`, `TTY 4`) and sends `MUX_OPEN(cols, rows)`.
   * Closing a MUX pane sends `MUX_CLOSE` and frees the channel slot.
   * Add `BREAK` action button and protect `login:` / Raw Monitor panes from accidental `SYNC` broadcast.

### Phase 4: End-to-End Integration, Polish & Hardware Verification

* Verify `./run_sim.sh --web` cold-booting `build/dual_sd.img`: Monitor `<` -> `SD> FUZIX` -> automatic APC beacon -> MUX activation -> opening 4 simultaneous xterm.js panes (`tty1..tty4` logged in as `root` and `neo`, running `fsh`, `vile`, `ps`, and `/bin/python` concurrently).
* Verify real hardware over USB-UART at 115200 (and optionally 230400) baud with Auto-RTS/CTS enabled, plus physical Reset button recovery back to Monitor `<`.
* Optional follow-up: add persistent `$HOME/.sh_history` support to FUZIX `fsh` (`libreadline.a`), visual bell, and in-terminal search (`xterm-addon-search`).

---

*Document version: 2.2*
*Last updated: 2026-12-19*
