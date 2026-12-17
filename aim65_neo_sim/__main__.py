#!/usr/bin/env python3
"""
NWasm65-Sim — Multi-CPU Simulator (65C02 / 65C816)
Entry Point Script.

Usage:
  # Run as AIM-65 (Defaults to 65C02, 64KB Memory, Vintage Peripherals)
  python3 -m NWasm65_Sim monitor.bin $E000 lang_rom.bin $8000 [listing.txt]

  # Run as AIM-65 NEO with Bank 0 Monitor + Bank 3 SD-DOS
  python3 -m NWasm65_Sim --system neo --sd-image sd.img build/rom/MonitorROM.raw $00E000 build/rom/Bank3_SD_DOS.raw $03B000 [build/rom/aim65_neo.txt]
"""
from __future__ import annotations
import argparse
import os
import sys
import tty
import termios

from .memory import MemoryBus
from .listing_parser import ListingMap
from .tracer import Tracer

from .cpu import CPU65C02, HaltReason
try:
    from .cpu import CPU65C816
except ImportError:
    CPU65C816 = None

from .config import (
    REVERSE_OPCODES_65C02, MODE_SIZE_65C02,
    REVERSE_OPCODES_65C816, MODE_SIZE_65C816,
    IMM
)

from .hal import setup_aim65, setup_neo

import socket
import select
import threading

class TcpConsoleAdapter:
    """Bridges the UART console to a TCP socket for external terminal clients."""
    def __init__(self, host="127.0.0.1", port=0):
        self.host = host
        self.server_sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.server_sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.server_sock.bind((host, port))
        self.port = self.server_sock.getsockname()[1]
        self.server_sock.listen(1)
        self.server_sock.setblocking(False)
        self.client_sock = None
        self.rx_queue = bytearray()
        self.tx_history = bytearray()
        self.lock = threading.Lock()
        self._stop = False
        self._thread = threading.Thread(target=self._accept_loop, daemon=True)
        self._thread.start()

    def _accept_loop(self):
        while not self._stop:
            try:
                r, _, _ = select.select([self.server_sock], [], [], 0.2)
                if self.server_sock in r:
                    if self.client_sock:
                        try: self.client_sock.close()
                        except: pass
                    sock, _ = self.server_sock.accept()
                    sock.setblocking(False)
                    with self.lock:
                        hist = bytes(self.tx_history)
                    if hist:
                        try:
                            sock.sendall(hist)
                        except Exception:
                            pass
                    self.client_sock = sock
            except Exception: pass

    def poll_rx(self, rx_fifo):
        if self.client_sock:
            try:
                r, _, _ = select.select([self.client_sock], [], [], 0)
                if self.client_sock in r:
                    data = self.client_sock.recv(1024)
                    if data:
                        with self.lock: self.rx_queue.extend(data)
                    else:
                        self.client_sock.close()
                        self.client_sock = None
            except Exception:
                try: self.client_sock.close()
                except: pass
                self.client_sock = None
        maxlen = rx_fifo.maxlen or 64
        with self.lock:
            while self.rx_queue and len(rx_fifo) < maxlen:
                rx_fifo.append(self.rx_queue.pop(0) & 0xFF)

    def on_tx(self, value):
        b = value & 0xFF
        with self.lock:
            self.tx_history.append(b)
            if len(self.tx_history) > 4096:
                del self.tx_history[:-4096]
        if self.client_sock:
            try: self.client_sock.sendall(bytes([b]))
            except Exception:
                try: self.client_sock.close()
                except: pass
                self.client_sock = None

    def reset(self): pass
    def close(self):
        self._stop = True
        if self.client_sock:
            try: self.client_sock.close()
            except: pass
        try: self.server_sock.close()
        except: pass



class TerminalHandler:
    def __init__(self):
        self.fd = sys.stdin.fileno()
        self.old_settings = None

    def __enter__(self):
        if sys.stdin.isatty():
            self.old_settings = termios.tcgetattr(self.fd)
            tty.setcbreak(self.fd)

            attrs = termios.tcgetattr(self.fd)
            # Keep ISIG enabled so Ctrl-C exits the simulator,
            # while disabling Ctrl-\ (VQUIT), Ctrl-O (VDISCARD), Ctrl-Z (VSUSP), and Ctrl-Y (VDSUSP)
            attrs[6][termios.VQUIT] = 0
            if hasattr(termios, "VDISCARD"):
                attrs[6][termios.VDISCARD] = 0
            vsusp_idx = getattr(termios, "VSUSP", 10)
            vdsusp_idx = getattr(termios, "VDSUSP", 11)
            if len(attrs[6]) > vdsusp_idx:
                attrs[6][vsusp_idx] = 0
                attrs[6][vdsusp_idx] = 0
            termios.tcsetattr(self.fd, termios.TCSADRAIN, attrs)
        return self

    def __exit__(self, type, value, traceback):
        if self.old_settings:
            try:
                termios.tcsetattr(self.fd, termios.TCSADRAIN, self.old_settings)
            except Exception:
                pass



def _load_intel_hex_into_ram(hex_path: str, ram: bytearray) -> int:
    base = 0
    loaded = 0
    with open(hex_path, "r", encoding="utf-8") as f:
        for raw in f:
            line = raw.strip()
            if not line.startswith(":"):
                continue
            count = int(line[1:3], 16)
            addr = int(line[3:7], 16)
            rtype = int(line[7:9], 16)
            if rtype == 0x00:
                for i in range(count):
                    val = int(line[9 + 2 * i : 11 + 2 * i], 16)
                    dest = (base + addr + i) & 0xFFFFFF
                    if dest < len(ram):
                        ram[dest] = val
                        loaded += 1
            elif rtype == 0x04:
                base = int(line[9:13], 16) << 16
            elif rtype == 0x01:
                break
    return loaded


def parse_hex(value: str) -> int:
    """Parse a hex string with optional $ or 0x prefix."""
    v = value.strip()
    if v.startswith("$"):
        return int(v[1:], 16)
    if v.lower().startswith("0x"):
        return int(v, 16)
    return int(v, 16)


def _read_instruction_bytes(
    mem: MemoryBus, pc: int, opcodes_map: dict, mode_sizes: dict, addr_mask: int, cpu=None
) -> bytes:
    """Read the full instruction bytes at PC, accounting for 65C816 16-bit M/X immediate widths."""
    opcode = mem.read(pc & addr_mask)
    lookup = opcodes_map.get(opcode)

    if lookup is None:
        return bytes([opcode])

    mnemonic, mode = lookup
    size = mode_sizes.get(mode, 1)

    if cpu is not None and mode == IMM and getattr(cpu, "is_native_mode", False):
        if mnemonic in ("LDA", "ADC", "SBC", "AND", "ORA", "EOR", "CMP", "BIT") and cpu.is_accumulator_16bit:
            size = 3
        elif mnemonic in ("LDX", "LDY", "CPX", "CPY") and cpu.is_index_16bit:
            size = 3

    result = bytearray(size)
    pbr = pc & 0xFF0000
    for i in range(size):
        step_addr = (pbr | (((pc & 0xFFFF) + i) & 0xFFFF)) if addr_mask == 0xFFFFFF else ((pc + i) & addr_mask)
        result[i] = mem.read(step_addr)

    return bytes(result)


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="NWasm65_Sim",
        description="Simulator supporting WDC 65C02 and 65C816 with AIM-65 & NEO Hardware Support",
    )

    parser.add_argument(
        "--fuzix",
        action="store_true",
        help="Boot FUZIX kernel image into RAM (with SD image attached)",
    )
    parser.add_argument(
        "--console-tcp", type=int, default=None, metavar="PORT",
        help="Expose console on TCP port (0=auto) instead of stdin/stdout.",
    )
    parser.add_argument(
        "--fuzix-hex",
        type=str,
        default=None,
        help="Path to FUZIX Intel HEX image (default: fuzix/build/fuzix.hex or fuzix/fuzix.hex)",
    )

    parser.add_argument(
        "--sd-image",
        type=str,
        default=None,
        help="Path to SD card raw image file (.img/.bin) for AIM-65 NEO",
    )

    parser.add_argument(
        "--system",
        choices=["aim65", "neo"],
        default="aim65",
        help="Select target system (aim65: vintage Rockwell AIM-65 [64KB, 65C02 default], neo: AIM-65 NEO [2MB RAM, 65C816 default])",
    )

    parser.add_argument(
        "--cpu",
        choices=["65c02", "65c816"],
        default=None,
        help="Select CPU core (default: 65c02 for aim65, 65c816 for neo)",
    )

    parser.add_argument(
        "files_and_addrs",
        nargs='*',
        metavar="<file_or_addr>",
        help="Sequence of: BIN_FILE LOAD_ADDR [BIN_FILE LOAD_ADDR ...] [LISTING_FILE]",
    )

    parser.add_argument(
        "--breakpoint",
        action="append",
        dest="breakpoints",
        type=str,
        default=[],
        help="Breakpoint address in hex (repeatable)",
    )
    parser.add_argument(
        "--trace-output",
        type=str,
        default=None,
        help="Output trace to FILE (default: stderr). Ignored if --quiet is set.",
    )
    parser.add_argument(
        "--max-steps",
        type=int,
        default=0,
        help="Maximum instructions to execute. 0 means run continuously (default: 0).",
    )
    parser.add_argument(
        "-q", "--quiet",
        action="store_true",
        help="Suppress instruction trace output. Only show Display updates and errors.",
    )
    parser.add_argument(
        "--trace-start",
        type=str,
        default="$0000",
        help="Start address for tracing (hex).",
    )
    parser.add_argument(
        "--trace-end",
        type=str,
        default=None,
        help="End address for tracing (hex). Default: $FFFF for AIM-65, $FFFFFF for NEO.",
    )
    parser.add_argument(
        "-s", "--single-step",
        action="store_true",
        help="Enable Hardware-style Single Step mode (NMI triggered after each user instruction).",
    )
    fpu_group = parser.add_mutually_exclusive_group()
    fpu_group.add_argument(
        "--teensy-fpu",
        dest="teensy_fpu",
        action="store_true",
        help="Enable simulated Teensy 4.1 NE Math Co-Processor at $00:A840-$00:A87F (default).",
    )
    fpu_group.add_argument(
        "--no-teensy-fpu",
        dest="teensy_fpu",
        action="store_false",
        help="Disable Teensy 4.1 NE Math Co-Processor (simulates unpopulated open-bus $FF).",
    )
    parser.set_defaults(teensy_fpu=True)

    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    system_type = args.system.lower()

    if args.cpu is not None:
        cpu_type = args.cpu
    else:
        cpu_type = "65c816" if system_type == "neo" else "65c02"

    if cpu_type == "65c816":
        if CPU65C816 is None:
            print("ERROR: 65C816 support module not found/imported correctly.", file=sys.stderr)
            return 1

        active_opcodes = REVERSE_OPCODES_65C816
        active_modes = MODE_SIZE_65C816
        ADDR_MASK = 0xFFFFFF
        addr_width = 24
        default_trace_end = "$FFFFFF"

        print(f"[INFO] Initializing {cpu_type.upper()} Core ({system_type.upper()} System)...", file=sys.stderr)
    else:
        active_opcodes = REVERSE_OPCODES_65C02
        active_modes = MODE_SIZE_65C02
        ADDR_MASK = 0xFFFF
        addr_width = 16
        default_trace_end = "$FFFF"

        print(f"[INFO] Initializing {cpu_type.upper()} Core ({system_type.upper()} System)...", file=sys.stderr)

    # --- Initialize System-Specific Memory Bus & Single CPU Instance ---
    mem = MemoryBus(system=system_type)
    if cpu_type == "65c816":
        cpu = CPU65C816(mem)
    else:
        cpu = CPU65C02(mem)

    mem.set_cpu(cpu)

    # --- PARSE POSITIONAL ARGS ---
    raw_args = args.files_and_addrs
    rom_specs = []
    listing_path = None

    i = 0
    while i < len(raw_args):
        arg = raw_args[i]

        if arg.endswith('.txt') or arg.endswith('.lst'):
            listing_path = arg
            i += 1
            continue

        if not os.path.isfile(arg):
            print(f"ERROR: File not found: {arg}", file=sys.stderr)
            return 1

        rom_path = arg
        i += 1

        if i >= len(raw_args):
            print(f"ERROR: Missing load address for {rom_path}", file=sys.stderr)
            return 1

        addr_str = raw_args[i]
        try:
            addr_val = parse_hex(addr_str)
            if system_type == "aim65" and addr_val > 0xFFFF:
                print(f"WARNING: Address ${addr_val:X} exceeds 64KB AIM-65 limit ($FFFF). Masked to 16-bit.", file=sys.stderr)
        except ValueError:
            print(f"ERROR: Invalid hex address '{addr_str}' for {rom_path}", file=sys.stderr)
            return 1

        rom_specs.append((rom_path, addr_val))
        i += 1

    total_loaded_size = 0
    fuzix_hex_path = None
    if getattr(args, "fuzix", False) or getattr(args, "fuzix_hex", None):
        if args.fuzix_hex:
            fuzix_hex_path = args.fuzix_hex
        else:
            repo_root = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
            for cand in (
                os.path.join(repo_root, "fuzix", "build", "fuzix.hex"),
                os.path.join(repo_root, "fuzix", "fuzix.hex"),
            ):
                if os.path.isfile(cand):
                    fuzix_hex_path = cand
                    break
        if not fuzix_hex_path or not os.path.isfile(fuzix_hex_path):
            print(f"ERROR: FUZIX HEX image not found ({fuzix_hex_path}).", file=sys.stderr)
            return 1
        nbytes = _load_intel_hex_into_ram(fuzix_hex_path, mem.ram)
        total_loaded_size += nbytes
        print(f"[LOAD] FUZIX HEX {os.path.basename(fuzix_hex_path)} into RAM ({nbytes} bytes)", file=sys.stderr)

    if not rom_specs and not fuzix_hex_path:
        print("ERROR: No binary files specified.", file=sys.stderr)
        return 1

    # Load all ROMs into the system-specific memory bus
    for path, addr in rom_specs:
        try:
            with open(path, "rb") as f:
                data = f.read()
            mem.load_binary(data, addr)
            total_loaded_size += len(data)
            print(f"[LOAD] {os.path.basename(path)} @ ${addr:06X} ({len(data)} bytes)", file=sys.stderr)
        except ValueError as e:
            print(f"ERROR loading {path}: {e}", file=sys.stderr)
            return 1

    # === INTEGRATE HARDWARE ABSTRACTION LAYER (HAL) ===
    hal_devices = {}
    if system_type == "aim65":
        print("[INFO] Loading AIM-65 Hardware (VIA 6522, RIOT 6532, Display PIA)...", file=sys.stderr)
        hal_devices = setup_aim65(mem)
    elif system_type == "neo":
        print("[INFO] Loading AIM-65 NEO Hardware (VIA 65C22, Dual UART, SD SPI)...", file=sys.stderr)
        hal_devices = setup_neo(mem, sd_image=args.sd_image, enable_teensy_fpu=args.teensy_fpu)
        cpu.irq_check = lambda: bool(hal_devices["via"].irq_active or (hal_devices.get("kbd") is not None and hal_devices["kbd"].irq_active))

    tcp_adapter = None
    if getattr(args, "console_tcp", None) is not None:
        uart_dev = next((d for d in hal_devices.values() if type(d).__name__ == "XR68M752"), None)
        if uart_dev:
            tcp_adapter = TcpConsoleAdapter(port=args.console_tcp)
            print(f"[INFO] Console bridged to TCP port {tcp_adapter.port}", file=sys.stderr)
            uart_dev.chan_a.console = tcp_adapter
        else:
            print("[WARN] XR68M752 not found, cannot attach TCP console", file=sys.stderr)

    riot_kb = hal_devices.get("riot")
    display = hal_devices.get("display")

    # Handle Listing File
    listing = None
    if listing_path:
        lst_abs = os.path.abspath(listing_path)
        if os.path.isfile(lst_abs):
            try:
                listing = ListingMap.from_file(lst_abs)
            except Exception as e:
                print(f"WARNING: Failed to parse listing {listing_path}: {e}", file=sys.stderr)
        else:
            print(f"WARNING: Listing file not found: {listing_path}", file=sys.stderr)

    if listing is None:
        listing = ListingMap()

    # Parse breakpoints
    breakpoints: set[int] = set()
    for bp_str in args.breakpoints:
        try:
            bp = parse_hex(bp_str) & ADDR_MASK
            breakpoints.add(bp)
        except ValueError:
            print(f"WARNING: Invalid breakpoint address: {bp_str}", file=sys.stderr)

    # Parse Trace Range
    trace_end_str = args.trace_end if args.trace_end is not None else default_trace_end
    trace_start = parse_hex(args.trace_start) & ADDR_MASK
    trace_end = parse_hex(trace_end_str) & ADDR_MASK

    # Setup trace output
    trace_file = None
    tracer = None

    if not args.quiet:
        if args.trace_output:
            trace_path = os.path.abspath(args.trace_output)
            try:
                trace_file = open(trace_path, "w", encoding="utf-8")
            except OSError as e:
                print(f"ERROR: Cannot open trace file: {e}", file=sys.stderr)
                return 1

        tracer = Tracer(
            mem=mem,
            listing=listing,
            output_file=trace_file,
            opcodes_map=active_opcodes,
            mode_sizes=active_modes,
            cpu_name=cpu_type,
            addr_width=addr_width
        )

    # --- Configure Single Step Mode & Reset the Existing CPU Instance ---
    if args.single_step:
        cpu.single_step_enabled = True
        print("[INFO] Single-step mode ENABLED (NMI on user RAM access)", file=sys.stderr)
    else:
        cpu.single_step_enabled = False

    cpu.reset()
    if fuzix_hex_path:
        if hasattr(mem, "cpld"):
            mem.cpld.ram_en_e000 = True
        cpu.pc = mem.ram[0xFFFC] | (mem.ram[0xFFFD] << 8)

    if cpu.halted:
        if tracer:
            first_bin_name = os.path.basename(rom_specs[0][0]) if rom_specs else os.path.basename(fuzix_hex_path or "fuzix")
            tracer.write_header(
                first_bin_name, total_loaded_size, (rom_specs[0][1] if rom_specs else 0x0000),
                listing_path if listing_path else "<MULTI-ROM / NO LISTING>",
                len(listing),
                cpu.pc, breakpoints, args.max_steps,
            )
            tracer.trace_halt(cpu.halt_reason, cpu.pc)
            tracer.close()
        else:
            print(f"HALTED immediately: {cpu.halt_reason} at ${cpu.pc:06X}", file=sys.stderr)
        return 1

    if tracer:
        first_bin_name = os.path.basename(rom_specs[0][0]) if rom_specs else os.path.basename(fuzix_hex_path or "fuzix")
        tracer.write_header(
            first_bin_name, total_loaded_size, (rom_specs[0][1] if rom_specs else 0x0000),
            listing_path if listing_path else "<MULTI-ROM / NO LISTING>",
            len(listing),
            cpu.pc, breakpoints, args.max_steps,
        )
        tracer.trace_reset()

    # ===== Main Execution Loop =====
    exit_code = 0
    hit_breakpoint = False
    max_steps_limit = args.max_steps if args.max_steps > 0 else float('inf')

    with TerminalHandler():
        while not cpu.halted and cpu.step_count < max_steps_limit:
            current_pc = cpu.pc

            if current_pc in breakpoints:
                if tracer:
                    inst_bytes = _read_instruction_bytes(mem, current_pc, active_opcodes, active_modes, ADDR_MASK, cpu)
                    tracer.trace_instruction(current_pc, cpu.step_count, inst_bytes)
                    tracer.trace_halt(HaltReason.BREAKPOINT, current_pc)
                    tracer.dump_breakpoint_regions()
                else:
                    print(f"\n[BREAKPOINT] Hit at ${current_pc:06X} (Step {cpu.step_count})", file=sys.stderr)

                hit_breakpoint = True
                break

            inst_bytes = None
            should_trace = False

            if tracer:
                if trace_start <= current_pc <= trace_end:
                    should_trace = True
                    inst_bytes = _read_instruction_bytes(mem, current_pc, active_opcodes, active_modes, ADDR_MASK, cpu)

            step_cycles = cpu.step()
            ncycles = step_cycles if isinstance(step_cycles, int) and step_cycles > 0 else 4
            if hasattr(mem, "tick"):
                mem.tick(ncycles)
            elif "via" in hal_devices and hasattr(hal_devices["via"], "tick"):
                hal_devices["via"].tick(ncycles)

            if tracer and should_trace and inst_bytes:
                tracer.trace_instruction(current_pc, cpu.step_count, inst_bytes)

            if riot_kb is not None and display is not None:
                if riot_kb.last_injected_char is not None:
                    char = riot_kb.last_injected_char

                    if char == '\x0d':
                        display.force_newline()
                    elif char in ('\x7f', '\x08'):
                        sys.stderr.write("\b \b")
                        sys.stderr.flush()
                        display._last_printed_idx = -1
                        display._line_active = False

                    riot_kb.last_injected_char = None

            if cpu.halted:
                if tracer:
                    if trace_start <= current_pc <= trace_end:
                        tracer.trace_halt(cpu.halt_reason, current_pc)
                else:
                    print(f"\n[HALTED] {cpu.halt_reason} at ${current_pc:06X}", file=sys.stderr)
                break

        else:
            if cpu.step_count >= max_steps_limit and max_steps_limit != float('inf'):
                if tracer:
                    tracer.trace_max_steps(args.max_steps)
                else:
                    print(f"\n[MAX STEPS] Reached {args.max_steps}", file=sys.stderr)
                exit_code = 2

    if tracer:
        tracer.close()

    sd_dev = hal_devices.get("sd")
    if sd_dev and hasattr(sd_dev, "close"):
        sd_dev.close()

    if cpu.halted or hit_breakpoint or (max_steps_limit != float('inf')):
        print("\n--- SIMULATION FINISHED ---", file=sys.stderr)
        print(f"Halt Reason: {cpu.halt_reason}", file=sys.stderr)
        print(f"Final PC: ${cpu.pc:06X}", file=sys.stderr)
        print(f"Steps Executed: {cpu.step_count}", file=sys.stderr)

        if display is not None:
            print("\n--- AIM-65 DISPLAY CONTENT (FINAL) ---", file=sys.stderr)
            disp_text = display.get_display_text()
            disp_text = disp_text.ljust(20)[:20]
            print(f"[{disp_text}]", file=sys.stderr)

    if tcp_adapter:
        tcp_adapter.close()
    return exit_code


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        print("\n[INFO] Simulation stopped by user (Ctrl+C).", file=sys.stderr)
        sys.exit(0)
