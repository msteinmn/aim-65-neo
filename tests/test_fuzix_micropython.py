"""End-to-end tests for MicroPython v1.29.0 running as a multi-bank FUZIX binary (/bin/python)."""
from __future__ import annotations

import re
import shutil
import sys
from pathlib import Path

import pytest

from test_fuzix_math_rom import _boot_fuzix_math_vm, _run_shell_cmds
from test_python_vm import CORE_MP_TESTS, MP_TESTS_DIR, _normalize, _outputs_match, _run_host_cpython

REPO_ROOT = Path(__file__).resolve().parents[1]
FUZIX_SD = REPO_ROOT / "build" / "fuzix_sd.img"
PYTHON_BIN = REPO_ROOT / "fuzix" / "userland" / "bin" / "python.bin"

if str(REPO_ROOT / "fuzix" / "tools") not in sys.path:
    sys.path.insert(0, str(REPO_ROOT / "fuzix" / "tools"))


class FuzixRawReplSession:
    """Drives /bin/python in raw REPL mode (Ctrl-A / Ctrl-D) inside a booted FUZIX VM."""

    def __init__(self, cpu, via, console, max_steps: int = 260_000_000, stall_limit: int = 70_000_000) -> None:
        self.cpu = cpu
        self.via = via
        self.console = console
        self.max_steps = max_steps
        self.stall_limit = stall_limit
        self._cursor = 0

    def _step_vm(self, steps: int) -> None:
        cpu_step = self.cpu.step
        via_tick = self.via.tick
        for _ in range(steps):
            cycles = cpu_step()
            via_tick(cycles if cycles > 0 else 4)

    def _send_raw_paced(self, payload: bytes, chunk_size: int = 64, drain_steps: int = 120_000) -> None:
        """Feed raw bytes without LF->CR translation while letting HW RTS/CTS throttle."""
        staged = self.console.staged_rx
        for off in range(0, len(payload), chunk_size):
            for b in payload[off : off + chunk_size]:
                staged.append(b & 0x7F)
            while staged:
                self._step_vm(8_192)
            self._step_vm(drain_steps)

    def _wait_for(self, target: str, desc: str) -> str:
        cpu_step = self.cpu.step
        via_tick = self.via.tick
        full_text = self.console.full_text
        last_len = len(full_text())
        last_prog = 0

        for step in range(self.max_steps):
            cycles = cpu_step()
            via_tick(cycles if cycles > 0 else 4)
            if step & 0x3FF:
                continue
            out = full_text()
            if len(out) != last_len:
                last_len = len(out)
                last_prog = step
            elif step - last_prog > self.stall_limit:
                pytest.fail(
                    f"FUZIX raw REPL timed out ({desc}) at PC=${self.cpu.pc:06X}\n{out[-1000:]}"
                )
            idx = out.find(target, self._cursor)
            if idx != -1:
                matched = out[self._cursor : idx + len(target)]
                self._cursor = idx + len(target)
                return matched

        pytest.fail(f"FUZIX raw REPL exceeded max_steps ({desc})\n{full_text()[-1000:]}")

    def boot_and_enter_raw_repl(self) -> None:
        self._wait_for("bootdev:", "bootdev prompt")
        self.console.send_keys("hda1\r")
        self._wait_for("login: ", "FUZIX login prompt")
        self.console.send_keys("root\r")
        self._wait_for("# ", "FUZIX shell prompt")
        self.console.send_keys("/bin/python\r")
        self._wait_for(">>> ", "MicroPython friendly REPL")
        self._send_raw_paced(b"\x01", chunk_size=1, drain_steps=10_000)
        self._wait_for("raw REPL; CTRL-B to exit", "MicroPython raw REPL banner")
        self._wait_for(">", "MicroPython raw REPL prompt")

    def exec_raw(self, code: str) -> tuple[str, str]:
        data = code.replace("\r\n", "\n").encode("ascii", errors="replace") + b"\x04"
        self._send_raw_paced(data)
        raw = self._wait_for("\x04>", f"raw exec ({len(code)} bytes)")
        if raw.startswith("OK"):
            raw = raw[2:]
        body = raw[:-2]  # strip trailing "\x04>"
        if "\x04" in body:
            stdout, stderr = body.split("\x04", 1)
        else:
            stdout, stderr = body, ""
        norm = lambda s: _normalize(re.sub(r"\r+\n", "\n", s))
        return norm(stdout), norm(stderr)

    def reset_globals(self) -> None:
        cleanup = (
            "import gc\n"
            "for _k in list(globals()):\n"
            "    if _k not in ('__name__', 'gc'):\n"
            "        del globals()[_k]\n"
            "gc.collect()\n"
        )
        _, err = self.exec_raw(cleanup)
        assert err == "", f"Failed to reset globals:\n{err}"


def _build_staged_sd_image(dst_img: Path) -> None:
    """Create a temporary SD image with CORE_MP_TESTS pre-staged under /mptests/."""
    import mk_sdcard

    extra_files: dict[str, bytes] = {}
    if MP_TESTS_DIR.is_dir():
        for rel_path in CORE_MP_TESTS:
            src_p = MP_TESTS_DIR / rel_path
            if src_p.is_file():
                extra_files[f"/mptests/{rel_path}"] = src_p.read_bytes()

    bins: dict[str, bytes] = {}
    bin_dir = REPO_ROOT / "fuzix" / "userland" / "bin"
    if bin_dir.is_dir():
        for p in sorted(bin_dir.glob("*.bin")):
            bins[p.stem] = p.read_bytes()
    bins["python"] = PYTHON_BIN.read_bytes()
    mk_sdcard.build_sd_image(dst_img, fs_blocks=4096, extra_bins=bins, extra_files=extra_files)


@pytest.fixture(scope="module")
def fuzix_python_repl(tmp_path_factory: pytest.TempPathFactory) -> FuzixRawReplSession:
    if not PYTHON_BIN.is_file() or not FUZIX_SD.is_file():
        pytest.skip("Requires python.bin and fuzix_sd.img")
    sd_img = tmp_path_factory.mktemp("fuzix_mp_raw_repl") / "fuzix_sd.img"
    _build_staged_sd_image(sd_img)
    cpu, via, console, _bus = _boot_fuzix_math_vm(sd_img, enable_teensy_fpu=True)
    session = FuzixRawReplSession(cpu, via, console)
    session.boot_and_enter_raw_repl()
    return session


@pytest.mark.slow
@pytest.mark.parametrize("rel_path", CORE_MP_TESTS, ids=CORE_MP_TESTS)
def test_fuzix_core_micropython_suite(fuzix_python_repl: FuzixRawReplSession, rel_path: str) -> None:
    """Run the curated MicroPython CORE_MP_TESTS suite pre-staged on /mptests against FUZIX /bin/python."""
    if not MP_TESTS_DIR.is_dir():
        pytest.skip("Python/micropython/tests not present; run 'make setup-deps'")
    test_path = MP_TESTS_DIR / rel_path
    if not test_path.is_file():
        pytest.skip(f"Test not found in MicroPython checkout: {rel_path}")

    fuzix_python_repl.reset_globals()
    runner = f"with open('/mptests/{rel_path}') as _f: _s = _f.read()\nexec(_s, {{}})"
    stdout, stderr = fuzix_python_repl.exec_raw(runner)

    if stdout.strip() == "SKIP":
        pytest.skip(f"{rel_path} reported SKIP on AIM-65 NEO FUZIX")

    assert stderr == "", f"Uncaught exception in {rel_path}:\n{stderr}"

    exp_path = test_path.with_suffix(".py.exp")
    expected = _normalize(exp_path.read_text(encoding="utf-8")) if exp_path.is_file() else _run_host_cpython(test_path)

    assert _outputs_match(stdout, expected, float_tol=rel_path.startswith("float/")), (
        f"Output mismatch for {rel_path}:\n"
        f"--- expected ---\n{expected}\n"
        f"--- got ---\n{stdout}"
    )


@pytest.mark.skipif(not PYTHON_BIN.is_file() or not FUZIX_SD.is_file(), reason="Requires python.bin and fuzix_sd.img")
def test_fuzix_micropython_phase1_gc_and_phase2_posix_pipes(tmp_path: Path):
    """Verify multi-bank GC stress (>160 KiB), silent pipes, sys.argv, r+/w+/a+ seek/tell, and os ops."""
    sd_img = tmp_path / "fuzix_sd.img"
    shutil.copy2(FUZIX_SD, sd_img)

    cmds = [
        # Silent pipe execution & multi-stage shell pipeline (no banner or >>> prompts)
        "echo 'print(\"SILENT_PIPE\", 6 * 7)' | /bin/python",
        "/bin/echo 'print(\"PIPE3\", 21 * 2)' | /bin/python | /bin/cat; echo PIPE_RC=$?",
        # Write test script with sys.argv, multi-bank GC stress, POSIX r+/w+/a+/seek/tell, and os ops
        "echo 'import sys, os, gc' > /tmp/p2.py",
        "echo 'print(\"ARGV\", sys.argv[1:])' >> /tmp/p2.py",
        # Allocate ~170 KiB across multiple 4 KiB chunks (spans multiple 32 KiB split heap slices)
        "echo 'chunks = [bytearray(4096) for _ in range(42)]' >> /tmp/p2.py",
        "echo 'for i, c in enumerate(chunks): c[0] = i & 0xFF; c[-1] = (i * 3) & 0xFF' >> /tmp/p2.py",
        "echo 'before_free = gc.mem_free()' >> /tmp/p2.py",
        "echo 'n_gc = gc.collect()' >> /tmp/p2.py",
        "echo 'ok_roots = all(c[0] == (i & 0xFF) and c[-1] == ((i * 3) & 0xFF) for i, c in enumerate(chunks))' >> /tmp/p2.py",
        "echo 'chunks = None; gc.collect()' >> /tmp/p2.py",
        "echo 'print(\"GC_STRESS\", ok_roots, gc.mem_free() > before_free)' >> /tmp/p2.py",
        # POSIX file open modes (w+, r+, a+, seek, tell, fileno)
        "echo 'f = open(\"/tmp/rw.txt\", \"w+\")' >> /tmp/p2.py",
        "echo 'f.write(\"abcdef\")' >> /tmp/p2.py",
        "echo 'f.seek(2); f.write(\"XY\")' >> /tmp/p2.py",
        "echo 'f.seek(0); s1 = f.read()' >> /tmp/p2.py",
        "echo 'f.close()' >> /tmp/p2.py",
        "echo 'f = open(\"/tmp/rw.txt\", \"a+\")' >> /tmp/p2.py",
        "echo 'f.write(\"!\"); pos_end = f.tell()' >> /tmp/p2.py",
        "echo 'f.seek(0); s2 = f.read(); f.close()' >> /tmp/p2.py",
        "echo 'print(\"RW\", s1, s2, pos_end)' >> /tmp/p2.py",
        # os module ops: mkdir, chdir, getcwd, rename, stat, getenv, rmdir/remove
        "echo 'os.mkdir(\"/tmp/p2d\")' >> /tmp/p2.py",
        "echo 'os.rename(\"/tmp/rw.txt\", \"/tmp/p2d/rw2.txt\")' >> /tmp/p2.py",
        "echo 'os.chdir(\"/tmp/p2d\")' >> /tmp/p2.py",
        "echo 'cwd = os.getcwd(); sz = os.stat(\"rw2.txt\")[6]' >> /tmp/p2.py",
        "echo 'os.chdir(\"/\")' >> /tmp/p2.py",
        "echo 'os.remove(\"/tmp/p2d/rw2.txt\"); os.rmdir(\"/tmp/p2d\")' >> /tmp/p2.py",
        "echo 'print(\"OS\", cwd, sz, os.getenv(\"NO_SUCH_VAR_XYZ\", \"DEF\"))' >> /tmp/p2.py",
        "/bin/python /tmp/p2.py alpha beta",
    ]
    out, _ = _run_shell_cmds(
        sd_img,
        cmds,
        enable_teensy_fpu=True,
        max_steps=280_000_000,
        stall_limit=120_000_000,
    )

    assert "SILENT_PIPE 42" in out
    assert "PIPE3 42" in out
    assert "PIPE_RC=0" in out
    assert "MicroPython v1.29.0-dirty" not in out.split("SILENT_PIPE 42")[0].splitlines()[-1]
    assert "ARGV ['alpha', 'beta']" in out
    assert "GC_STRESS True True" in out
    assert "RW abXYef abXYef! 7" in out
    assert "OS /tmp/p2d 7 DEF" in out


@pytest.mark.skipif(not PYTHON_BIN.is_file() or not FUZIX_SD.is_file(), reason="Requires python.bin and fuzix_sd.img")
def test_fuzix_micropython_interactive_repl_and_sigint(tmp_path: Path):
    """Verify interactive REPL, Ctrl-C KeyboardInterrupt recovery, multi-line def, and Ctrl-D exit."""
    sd_img = tmp_path / "fuzix_sd.img"
    shutil.copy2(FUZIX_SD, sd_img)

    cpu, via, console, _bus = _boot_fuzix_math_vm(sd_img, enable_teensy_fpu=True)
    cpu_step = cpu.step
    via_tick = via.tick
    full_text = console.full_text
    send_keys = console.send_keys

    stage = 0
    last_len = 0
    last_prog = 0

    for step in range(150_000_000):
        cycles = cpu_step()
        via_tick(cycles if cycles > 0 else 4)
        if step & 0x3FF:
            continue
        out = full_text()
        if len(out) != last_len:
            last_len = len(out)
            last_prog = step
        elif step - last_prog > 120_000_000:
            pytest.fail(f"REPL/SIGINT test stalled at stage={stage} PC=${cpu.pc:06X}\n{out[-1000:]}")

        if stage == 0 and "bootdev:" in out:
            send_keys("hda1\r")
            stage = 1
            last_prog = step
        elif stage == 1 and "login: " in out:
            send_keys("root\r")
            stage = 15
            last_prog = step
        elif stage == 15 and "# " in out:
            send_keys("/bin/python\r")
            stage = 2
            last_prog = step
        elif stage == 2 and ">>> " in out:
            send_keys("print('REPL_SUM', sum(range(11)))\r")
            stage = 3
            last_prog = step
        elif stage == 3 and "REPL_SUM 55" in out and out.count(">>> ") >= 2:
            # Start an infinite loop and interrupt it with Ctrl-C (0x03)
            send_keys("while True: pass\r")
            stage = 4
            last_prog = step
        elif stage == 4 and out.count("... ") >= 1:
            send_keys("\x08\r")
            stage = 5
            last_prog = step
        elif stage == 5 and step - last_prog >= 1_500_000:
            send_keys("\x03")
            stage = 6
            last_prog = step
        elif stage == 6 and "KeyboardInterrupt" in out and out.count(">>> ") >= 3:
            send_keys("def sq(x):\r")
            stage = 7
            last_prog = step
        elif stage == 7 and out.count("... ") >= 2:
            send_keys("return x * x\r")
            stage = 8
            last_prog = step
        elif stage == 8 and out.count("... ") >= 3:
            send_keys("\x08\r")
            stage = 9
            last_prog = step
        elif stage == 9 and out.count(">>> ") >= 4:
            send_keys("print('SQ', sq(9))\r")
            stage = 10
            last_prog = step
        elif stage == 10 and "SQ 81" in out and out.count(">>> ") >= 5:
            send_keys("\x04")
            stage = 11
            last_prog = step
        elif stage == 11 and out.count("# ") >= 2:
            send_keys("echo AFTER_REPL_OK\r")
            stage = 12
            last_prog = step
        elif stage == 12 and "AFTER_REPL_OK" in out and out.count("# ") >= 3:
            break
    else:
        pytest.fail(f"REPL/SIGINT test timed out at stage={stage}\n{full_text()[-1000:]}")

    out = full_text()
    assert "REPL_SUM 55" in out
    assert "KeyboardInterrupt" in out
    assert "SQ 81" in out
    assert "AFTER_REPL_OK" in out


@pytest.mark.skipif(not PYTHON_BIN.is_file() or not FUZIX_SD.is_file(), reason="Requires python.bin and fuzix_sd.img")
def test_fuzix_micropython_phase3_machine_hal(tmp_path: Path):
    """Verify Phase 3 machine module: freq, unique_id, /dev/rtc RTC, Pin, Signal, SoftSPI, memX guards, reset."""
    sd_img = tmp_path / "fuzix_sd.img"
    shutil.copy2(FUZIX_SD, sd_img)

    cmds = [
        "echo 'import machine, neo' > /tmp/p3_hal.py",
        # freq & unique_id
        "echo 'f0 = machine.freq(); machine.freq(8000000); f1 = machine.freq(); machine.freq(f0)' >> /tmp/p3_hal.py",
        "echo 'print(\"INFO\", f0, f1, machine.unique_id())' >> /tmp/p3_hal.py",
        # RTC read + write round-trip through /dev/rtc -> DS3231M
        "echo 'rtc = machine.RTC()' >> /tmp/p3_hal.py",
        "echo 'dt0 = rtc.datetime()' >> /tmp/p3_hal.py",
        "echo 'rtc.datetime((2026, 7, 4, 5, 12, 34, 56, 0))' >> /tmp/p3_hal.py",
        "echo 'dt1 = rtc.datetime()' >> /tmp/p3_hal.py",
        "echo 'print(\"RTC\", dt0[0] >= 2025, 1 <= dt0[1] <= 12, dt1[:6])' >> /tmp/p3_hal.py",
        # Pin GPIO on VIA PB0 + PA6 SD-CD guard
        "echo 'p = machine.Pin(\"PB0\", machine.Pin.OUT, value=0)' >> /tmp/p3_hal.py",
        "echo 'v0 = p.value(); p.on(); v1 = p.value(); p.toggle(); v2 = p.value(); p.off()' >> /tmp/p3_hal.py",
        "echo 'pa6_err = False' >> /tmp/p3_hal.py",
        "echo 'try:' >> /tmp/p3_hal.py",
        "echo '    machine.Pin(\"PA6\", machine.Pin.OUT)' >> /tmp/p3_hal.py",
        "echo 'except ValueError:' >> /tmp/p3_hal.py",
        "echo '    pa6_err = True' >> /tmp/p3_hal.py",
        "echo 'print(\"PIN\", repr(p), v0, v1, v2, pa6_err)' >> /tmp/p3_hal.py",
        # Signal with invert=True on PB1
        "echo 'pb1 = machine.Pin(\"PB1\", machine.Pin.OUT, value=1)' >> /tmp/p3_hal.py",
        "echo 'sig = machine.Signal(pb1, invert=True)' >> /tmp/p3_hal.py",
        "echo 'sig.on(); raw_on = pb1.value(); sig.off(); raw_off = pb1.value()' >> /tmp/p3_hal.py",
        "echo 'print(\"SIG\", raw_on, raw_off)' >> /tmp/p3_hal.py",
        # SoftSPI on PB2/PB3/PB4
        "echo 'spi = machine.SoftSPI(baudrate=100000, sck=machine.Pin(\"PB2\"), mosi=machine.Pin(\"PB3\"), miso=machine.Pin(\"PB4\"))' >> /tmp/p3_hal.py",
        "echo 'rx = bytearray(4); spi.write_readinto(b\"\\xAA\\x55\\x0F\\xF0\", rx)' >> /tmp/p3_hal.py",
        "echo 'print(\"SPI\", \"sck=PB2\" in repr(spi), \"mosi=PB3\" in repr(spi), len(rx))' >> /tmp/p3_hal.py",
        # mem8/mem16/mem32 safety guard rails
        "echo 'mi = neo.mem_info(); owned = set(mi[\"phys_banks\"])' >> /tmp/p3_hal.py",
        "echo 'unowned = [b for b in range(1, 31) if b not in owned][0]' >> /tmp/p3_hal.py",
        "echo 'guards = []' >> /tmp/p3_hal.py",
        "echo 'for a in (0x000100, 0x00A80E, 0x00A900, 0x200000, (unowned << 16) | 0x2000):' >> /tmp/p3_hal.py",
        "echo '    try:' >> /tmp/p3_hal.py",
        "echo '        machine.mem8[a] = 0' >> /tmp/p3_hal.py",
        "echo '        guards.append(False)' >> /tmp/p3_hal.py",
        "echo '    except ValueError:' >> /tmp/p3_hal.py",
        "echo '        guards.append(True)' >> /tmp/p3_hal.py",
        "echo 'rom_b = machine.mem8[0x250000]' >> /tmp/p3_hal.py",
        "echo 'print(\"MEM\", all(guards), len(guards), isinstance(rom_b, int))' >> /tmp/p3_hal.py",
        # machine.reset() raises SystemExit safely
        "echo 'reset_ok = False' >> /tmp/p3_hal.py",
        "echo 'try:' >> /tmp/p3_hal.py",
        "echo '    machine.reset()' >> /tmp/p3_hal.py",
        "echo 'except SystemExit:' >> /tmp/p3_hal.py",
        "echo '    reset_ok = True' >> /tmp/p3_hal.py",
        "echo 'print(\"RESET\", reset_ok)' >> /tmp/p3_hal.py",
        "/bin/python /tmp/p3_hal.py",
    ]
    out, _ = _run_shell_cmds(
        sd_img,
        cmds,
        enable_teensy_fpu=True,
        max_steps=220_000_000,
        stall_limit=120_000_000,
    )

    assert "INFO 4000000 8000000 b'AIM65NEO'" in out
    assert "RTC True True (2026, 7, 4, 5, 12, 34)" in out
    assert "PIN Pin(8, port='PB0') 0 1 0 True" in out
    assert "SIG 0 1" in out
    assert "SPI True True 4" in out
    assert "MEM True 5 True" in out
    assert "RESET True" in out


@pytest.mark.skipif(not PYTHON_BIN.is_file() or not FUZIX_SD.is_file(), reason="Requires python.bin and fuzix_sd.img")
def test_fuzix_micropython_phase3_concurrent_multitasking(tmp_path: Path):
    """Run two concurrent /bin/python processes with disjoint RAM banks and shared Bank $25 Math ROM."""
    sd_img = tmp_path / "fuzix_sd.img"
    shutil.copy2(FUZIX_SD, sd_img)

    cmds = [
        "echo 'import sys, time, math, neo' > /tmp/worker.py",
        "echo 'tag = int(sys.argv[1])' >> /tmp/worker.py",
        "echo 'mi = neo.mem_info()' >> /tmp/worker.py",
        "echo 'bufs = [bytearray(4096) for _ in range(20)]' >> /tmp/worker.py",
        "echo 'for i, b in enumerate(bufs): b[0] = tag; b[-1] = (tag * 17 + i) & 0xFF' >> /tmp/worker.py",
        "echo 'acc = 0.0' >> /tmp/worker.py",
        "echo 'for k in range(1, 5):' >> /tmp/worker.py",
        "echo '    time.sleep_ms(30)' >> /tmp/worker.py",
        "echo '    acc += math.sqrt(float(k * k + tag))' >> /tmp/worker.py",
        "echo 'ok = all(b[0] == tag and b[-1] == ((tag * 17 + i) & 0xFF) for i, b in enumerate(bufs))' >> /tmp/worker.py",
        "echo 'f = open(\"/tmp/w\" + str(tag) + \".out\", \"w\")' >> /tmp/worker.py",
        "echo 'f.write(\"W\" + str(tag) + \" \" + str(ok) + \" \" + str(int(acc * 100)) + \" \" + str(list(mi[\"phys_banks\"])) + \"\\n\")' >> /tmp/worker.py",
        "echo 'f.close()' >> /tmp/worker.py",
        "/bin/python /tmp/worker.py 1 & /bin/python /tmp/worker.py 2 & wait",
        "cat /tmp/w1.out /tmp/w2.out",
    ]
    out, _ = _run_shell_cmds(
        sd_img,
        cmds,
        enable_teensy_fpu=True,
        max_steps=260_000_000,
        stall_limit=160_000_000,
    )

    m1 = re.search(r"W1 True (\d+) \[([0-9, ]+)\]", out)
    m2 = re.search(r"W2 True (\d+) \[([0-9, ]+)\]", out)
    assert m1 is not None, f"Worker 1 output missing or corrupted:\n{out[-1200:]}"
    assert m2 is not None, f"Worker 2 output missing or corrupted:\n{out[-1200:]}"

    import math
    exp1 = int(sum(math.sqrt(float(k * k + 1)) for k in range(1, 5)) * 100)
    exp2 = int(sum(math.sqrt(float(k * k + 2)) for k in range(1, 5)) * 100)
    assert abs(int(m1.group(1)) - exp1) <= 2
    assert abs(int(m2.group(1)) - exp2) <= 2

    banks1 = {int(x.strip()) for x in m1.group(2).split(",")}
    banks2 = {int(x.strip()) for x in m2.group(2).split(",")}
    assert len(banks1) >= 6 and len(banks2) >= 6
    assert banks1.isdisjoint(banks2), f"Concurrent processes overlapped banks: {banks1} vs {banks2}"
