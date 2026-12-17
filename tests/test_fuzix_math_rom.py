"""Phase 3 end-to-end FUZIX Shared Math ROM (Bank $25) & Teensy 4.1 HW FPU tests."""
from __future__ import annotations

import math
import re
import struct
import sys
from pathlib import Path

import pytest

from aim65_neo_sim.cpu.cpu_65c816 import CPU65C816
from aim65_neo_sim.hal.neo.sd_card import SDControllerCPLD
from aim65_neo_sim.hal.neo.teensy_fpu import (
    FPU_BASE,
    FPU_SIZE,
    OpenBusDevice,
    TeensyFPUDevice,
)
from aim65_neo_sim.hal.neo.uart_xr68m752 import MemoryConsoleAdapter, XR68M752
from aim65_neo_sim.hal.neo.via_6522 import VIA6522
from aim65_neo_sim.memory import MemoryBus
from test_fuzix_boot import _ensure_fuzix_hex, _load_intel_hex

REPO_ROOT = Path(__file__).resolve().parents[1]
FUZIX_DIR = REPO_ROOT / "fuzix"
LIBC_DIR = FUZIX_DIR / "build" / "libc"
LIBM_A = LIBC_DIR / "libm.a"
MATH_ROM = REPO_ROOT / "build" / "rom" / "Math_ROM.raw"


def _f32_bits(val: float) -> int:
    return struct.unpack("<I", struct.pack("<f", val))[0]


def _bits_f32(bits: int) -> float:
    return struct.unpack("<f", struct.pack("<I", bits & 0xFFFFFFFF))[0]


def _ulp_diff(got_bits: int, ref_val: float) -> int:
    ref_bits = _f32_bits(ref_val)
    if (got_bits & 0x7FFFFFFF) == 0 and (ref_bits & 0x7FFFFFFF) == 0:
        return 0
    g = got_bits if (got_bits & 0x80000000) == 0 else (0x80000000 - (got_bits & 0x7FFFFFFF))
    r = ref_bits if (ref_bits & 0x80000000) == 0 else (0x80000000 - (ref_bits & 0x7FFFFFFF))
    return abs(g - r)


def _boot_fuzix_math_vm(sd_img: Path, enable_teensy_fpu: bool = True):
    assert MATH_ROM.is_file(), f"Missing {MATH_ROM}; run 'make math-rom'"
    hex_path = _ensure_fuzix_hex()
    bus = MemoryBus(system="neo")
    console = MemoryConsoleAdapter()
    uart = XR68M752(base=0xA900, console=console, host_terminal=False)
    via = VIA6522(base=0xA800)
    sd = SDControllerCPLD(base=0xA0E0, image_path=str(sd_img))
    bus.register_device(uart)
    bus.register_device(via)
    bus.register_device(sd)
    if enable_teensy_fpu:
        bus.register_device(TeensyFPUDevice(base=FPU_BASE, name="TEENSY_FPU"))
    else:
        bus.register_device(OpenBusDevice(base=FPU_BASE, size=FPU_SIZE, name="TEENSY_FPU_ABSENT"))
    bus.load_binary(MATH_ROM.read_bytes(), 0x250000)
    _load_intel_hex(hex_path, bus.ram)

    cpu = CPU65C816(bus)
    bus.set_cpu(cpu)
    cpu.irq_check = lambda: via.irq_active
    cpu.reset()
    cpu.pc = bus.ram[0xFFFC] | (bus.ram[0xFFFD] << 8)
    return cpu, via, console, bus


def _run_shell_cmds(
    sd_img: Path,
    cmds: list[str],
    enable_teensy_fpu: bool = True,
    max_steps: int = 45_000_000,
    stall_limit: int = 12_000_000,
) -> tuple[str, MemoryBus]:
    cpu, via, console, bus = _boot_fuzix_math_vm(sd_img, enable_teensy_fpu=enable_teensy_fpu)
    cpu_step = cpu.step
    via_tick = via.tick
    full_text = console.full_text
    send_keys = console.send_keys

    sent_bootdev = False
    sent_login = False
    cmd_idx = 0
    num_cmds = len(cmds)
    last_out_len = 0
    last_progress = 0

    for step in range(max_steps):
        cycles = cpu_step()
        via_tick(cycles if cycles > 0 else 4)
        if step & 0x3FF:
            continue
        out = full_text()
        if len(out) != last_out_len:
            last_out_len = len(out)
            last_progress = step
        elif step - last_progress > stall_limit:
            pytest.fail(
                f"FUZIX stalled for {stall_limit} steps at cmd_idx={cmd_idx}/{num_cmds} "
                f"(PC=${cpu.pc:06X}). Recent console:\n{out[-800:]}"
            )
        if not sent_bootdev and "bootdev:" in out:
            send_keys("hda1\r")
            sent_bootdev = True
            last_progress = step
        elif sent_bootdev and not sent_login and "login: " in out:
            send_keys("root\r")
            sent_login = True
        elif sent_login and cmd_idx < num_cmds and out.count("# ") > cmd_idx:
            send_keys(cmds[cmd_idx] + "\r")
            cmd_idx += 1
            last_progress = step
        if cmd_idx >= num_cmds and out.count("# ") > num_cmds:
            break
        if cpu.halted:
            pytest.fail(f"CPU halted unexpectedly at PC=${cpu.pc:06X}. Console:\n{out[-800:]}")
    else:
        pytest.fail(f"Timed out after {max_steps} steps. Console:\n{full_text()[-800:]}")

    return full_text(), bus


def _build_math_bin(tmp_path: Path, name: str, c_code: str, use_libm: bool = True) -> tuple[Path, dict]:
    sys.path.insert(0, str((FUZIX_DIR / "tools").resolve()))
    import build_userland

    src = tmp_path / f"{name}.c"
    src.write_text(c_code, encoding="utf-8")
    out = tmp_path / f"{name}.bin"
    info = build_userland.build_app(
        name,
        [src],
        out,
        extra_libs=[LIBM_A] if use_libm else None,
    )
    return out, info


ACCURACY_C = r"""
#include <stdio.h>
#include <stdlib.h>
#include <stdint.h>
#include <neo_math.h>
#include <math.h>

static uint32_t fb(float x) {
    union { float f; uint32_t u; } v;
    v.f = x;
    return v.u;
}

static void emit(const char *tag, float x) {
    printf("M %s %08lx\n", tag, (unsigned long)fb(x));
}

int main(void) {
    volatile float a = 3.14159265f;
    volatile float b = 2.71828183f;
    volatile float neg0 = -0.0f;
    int e = 0;

    /* Plain C float operators -> _Float32Add/Sub/Mul/Div -> Bank $25 */
    emit("op_add", a + b);
    emit("op_sub", a - b);
    emit("op_mul", a * b);
    emit("op_div", a / b);

    /* Core & transcendental <math.h> functions */
    emit("sqrt2",   sqrtf(2.0f));
    emit("sin1",    sinf(1.0f));
    emit("cos1",    cosf(1.0f));
    emit("tan1",    tanf(1.0f));
    emit("exp1",    expf(1.0f));
    emit("log_e",   logf(2.71828183f));
    emit("log10",   log10f(1000.0f));
    emit("atan07",  atanf(0.7f));
    emit("atan2",   atan2f(2.0f, 3.0f));
    emit("pow_i",   powf(1.5f, 5.0f));
    emit("pow_f",   powf(2.0f, 2.5f));
    emit("asin05",  asinf(0.5f));
    emit("acos05",  acosf(0.5f));
    emit("sinh1",   sinhf(1.0f));
    emit("cosh1",   coshf(1.0f));
    emit("tanh1",   tanhf(1.0f));
    emit("hypot",   hypotf(3.0f, 4.0f));
    emit("cbrt27",  cbrtf(27.0f));
    emit("floor_n", floorf(-2.3f));
    emit("ceil_p",  ceilf(2.3f));
    emit("trunc_n", truncf(-2.9f));
    emit("round_n", roundf(-2.6f));
    emit("fmod",    fmodf(7.5f, 2.0f));
    emit("fabs",    fabsf(-4.25f));
    emit("ldexp",   ldexpf(1.5f, 3));
    emit("frexp_m", frexpf(12.0f, &e));
    printf("I frexp_e %d\n", e);

    /* IEEE-754 edge cases */
    emit("nan_sqrt", sqrtf(-1.0f));
    emit("ninf_log", logf(0.0f));
    emit("nan_log",  logf(-2.0f));
    emit("pinf_exp", expf(100.0f));
    emit("neg0_sin", sinf(neg0));
    printf("I edge_flags %d %d %d %d\n",
           isnan(sqrtf(-1.0f)), isinf(logf(0.0f)), isfinite(1.0f), signbit(neg0));

    /* 32-bit integer Bank $25 helpers */
    printf("I i32 %ld %ld %ld %ld %d %d\n",
           (long)neo_i32_mul(-12345L, 678L),
           (long)neo_i32_div(-100000L, 7L),
           (long)neo_i32_mod(-100000L, 7L),
           (long)neo_i32_pow(3L, 9L),
           neo_i32_cmp(-5L, 5L),
           neo_fcmpf(1.5f, 2.5f));

    /* Floating-point printf / sprintf / sscanf / atof / strtod */
    {
        char sbuf[48];
        float sf1 = 0.0f, sf2 = 0.0f, sf3 = 0.0f;
        double sd = 0.0;
        char *ep = NULL;
        int nscan = 0;
        printf("FPF %.4f %.2f %.2f\n", 3.14159265, -123.456, -0.0);
        printf("FPE %.2e %.2E %g %g\n", 1234.5, 0.0001234, 3.1400, 1.0e-5);
        sprintf(sbuf, "%s:%f:%E", "SPC", (double)sqrtf(-1.0f), (double)expf(100.0f));
        printf("FPS %s\n", sbuf);
        nscan = sscanf("-42.25 1.5e-2 0.123456", "%f %e %g", &sf1, &sf2, &sf3);
        sd = strtod("6.75xyz", &ep);
        printf("FPI %d %.2f %.4f %.6f %.2f %.2f %c\n",
               nscan, (double)sf1, (double)sf2, (double)sf3, sd, atof("12.5"), ep ? *ep : '?');
    }

    printf("ACCURACY_DONE\n");
    return 0;
}
"""


STRESS_C = r"""
#include <stdio.h>
#include <stdlib.h>
#include <stdint.h>
#include <unistd.h>
#include <math.h>
#include <neo_math.h>

int main(int argc, char **argv) {
    int wid = (argc > 1) ? atoi(argv[1]) : 1;
    int iters = (argc > 2) ? atoi(argv[2]) : 35;
    int i, errs = 0;
    float base = 0.23f * (float)wid;

    for (i = 0; i < iters; i++) {
        float x = base + 0.031f * (float)i;
        float s = sinf(x);
        float c = cosf(x);
        float id = (s * s + c * c) - 1.0f;
        float y = 0.5f + 0.07f * (float)(i + wid);
        float el = expf(logf(y)) - y;
        float sq = sqrtf(y * y) - y;
        float r = atan2f(s, c);
        float sr = sinf(r) - s;

        if (fabsf(id) > 1.0e-5f || fabsf(el) > 1.0e-4f ||
            fabsf(sq) > 1.0e-5f || fabsf(sr) > 1.0e-5f) {
            errs++;
        }
    }
    printf("WORKER wid=%d pid=%d mode=%u iters=%d errs=%d\n",
           wid, getpid(), (unsigned)neo_fpu_get_mode(), iters, errs);
    return errs ? 1 : 0;
}
"""


MB_FORK_SIG_MAIN_C = r"""
#include <stdio.h>
#include <stdint.h>
#include <signal.h>
#include <unistd.h>
#include <sys/wait.h>
#include <math.h>
#include <neo_math.h>

extern float mb_extra_trig(float x);

static volatile int sig_hits = 0;

static void on_sig(int s) {
    signal(s, on_sig);
    sig_hits++;
}

int main(void) {
    float pre0 = sinf(0.7f) * sinf(0.7f) + cosf(0.7f) * cosf(0.7f);
    float pre1 = mb_extra_trig(1.1f);
    int pfd[2];
    pid_t pid;
    int st = 0;
    uint8_t prev_mode, hw_mode;

    if (fabsf(pre0 - 1.0f) > 1.0e-5f || fabsf(pre1 - 1.0f) > 1.0e-5f) {
        printf("MB_PRE_FAIL\n");
        return 1;
    }

    /* Verify programmatic API toggle + restore (boot default must be SW=0) */
    prev_mode = neo_fpu_get_mode();
    hw_mode = neo_fpu_enable();
    printf("API_MODE prev=%u hw=%u\n", (unsigned)prev_mode, (unsigned)hw_mode);
    neo_fpu_set_mode(prev_mode);

    if (pipe(pfd) < 0) {
        printf("PIPE_FAIL\n");
        return 2;
    }

    pid = fork();
    if (pid < 0) {
        printf("FORK_FAIL\n");
        return 2;
    }

    if (pid == 0) {
        int i, errs = 0;
        char ch = 'R';
        close(pfd[0]);
        signal(SIGINT, on_sig);
        write(pfd[1], &ch, 1);
        close(pfd[1]);
        /* Loop until both >= 40 math iterations AND >= 2 SIGINTs delivered (cap at 300) */
        for (i = 0; i < 300 && (i < 40 || sig_hits < 2); i++) {
            float x = 0.15f + 0.02f * (float)i;
            float v0 = expf(logf(1.2f + x)) - (1.2f + x);
            float v1 = mb_extra_trig(x) - 1.0f;
            if (fabsf(v0) > 1.0e-4f || fabsf(v1) > 1.0e-5f)
                errs++;
        }
        printf("CHILD_DONE errs=%d sigs=%d iters=%d\n", errs, sig_hits, i);
        _exit(errs ? 1 : 0);
    } else {
        int k;
        char ch = 0;
        float p0, p1;
        close(pfd[1]);
        read(pfd[0], &ch, 1);
        close(pfd[0]);
        p0 = sqrtf(16.0f);
        p1 = mb_extra_trig(0.4f);
        /* Fire async SIGINTs across separate scheduler ticks so they don't coalesce */
        {
            extern int _pause(unsigned int dsecs);
            for (k = 0; k < 3; k++) {
                _pause(1);
                kill(pid, SIGINT);
            }
        }
        waitpid(pid, &st, 0);
        printf("PARENT_DONE p0=%d p1ok=%d child_rc=%d\n",
               (int)(p0 + 0.5f),
               (fabsf(p1 - 1.0f) <= 1.0e-5f) ? 1 : 0,
               (st >> 8) & 0xFF);
        return ((int)(p0 + 0.5f) == 4 && fabsf(p1 - 1.0f) <= 1.0e-5f && st == 0) ? 0 : 1;
    }
}
"""

MB_FORK_SIG_B1_C = r"""
#include <math.h>

float mb_extra_trig(float x) {
    float s = sinf(x);
    float c = cosf(x);
    return s * s + c * c;
}
"""


@pytest.mark.skipif(not LIBM_A.is_file() or not MATH_ROM.is_file(), reason="Requires libm.a and Math_ROM.raw")
def test_fuzix_math_rom_accuracy_and_operators(tmp_path: Path):
    sys.path.insert(0, str((FUZIX_DIR / "tools").resolve()))
    from mk_sdcard import build_sd_image

    # Build accuracy binary with libm.a AND compare size of pure-operator binary with vs without libm.a
    acc_bin, acc_info = _build_math_bin(tmp_path, "mathacc", ACCURACY_C, use_libm=True)

    op_only_c = """
#include <unistd.h>
int main(void) {
    volatile float a = 3.5f, b = 1.25f;
    float r = (a + b) * (a - b) / b;
    char ch = (char)('0' + ((int)r & 7));
    write(1, &ch, 1);
    return 0;
}
"""
    _, info_libm = _build_math_bin(tmp_path, "op_libm", op_only_c, use_libm=True)
    _, info_calypsi = _build_math_bin(tmp_path, "op_calypsi", op_only_c, use_libm=False)
    assert info_libm["file_bytes"] < info_calypsi["file_bytes"], (
        f"Expected libm.a _Float32 overrides to shrink binary "
        f"(libm={info_libm['file_bytes']}B vs calypsi={info_calypsi['file_bytes']}B)"
    )

    bin_dir = FUZIX_DIR / "userland" / "bin"
    extra = {p.stem: p.read_bytes() for p in sorted(bin_dir.glob("*.bin"))}
    extra["mathacc"] = acc_bin.read_bytes()

    sd_img = tmp_path / "math_acc_sd.img"
    build_sd_image(sd_img, fs_blocks=4096, extra_bins=extra)

    out, _ = _run_shell_cmds(
        sd_img,
        [
            "ls /usr/include",
            "/bin/mathacc",
        ],
    )

    assert "math_syms.inc" in out and "math.h" in out and "neo_math.h" in out
    assert "ACCURACY_DONE" in out

    got: dict[str, int] = {}
    for m in re.finditer(r"M (\S+) ([0-9a-fA-F]{8})", out):
        got[m.group(1)] = int(m.group(2), 16)

    a = _bits_f32(_f32_bits(3.14159265))
    b = _bits_f32(_f32_bits(2.71828183))
    checks = [
        ("op_add",  a + b,                    1),
        ("op_sub",  a - b,                    1),
        ("op_mul",  a * b,                    1),
        ("op_div",  a / b,                    1),
        ("sqrt2",   math.sqrt(2.0),           1),
        ("sin1",    math.sin(1.0),            2),
        ("cos1",    math.cos(1.0),            2),
        ("tan1",    math.tan(1.0),            2),
        ("exp1",    math.exp(1.0),            2),
        ("log_e",   math.log(b),              2),
        ("log10",   math.log10(1000.0),       2),
        ("atan07",  math.atan(0.7),           2),
        ("atan2",   math.atan2(2.0, 3.0),     2),
        ("pow_i",   1.5 ** 5,                 2),
        ("pow_f",   2.0 ** 2.5,               4),
        ("asin05",  math.asin(0.5),           3),
        ("acos05",  math.acos(0.5),           3),
        ("sinh1",   math.sinh(1.0),           4),
        ("cosh1",   math.cosh(1.0),           4),
        ("tanh1",   math.tanh(1.0),           4),
        ("hypot",   5.0,                      1),
        ("cbrt27",  3.0,                      4),
        ("floor_n", -3.0,                     0),
        ("ceil_p",  3.0,                      0),
        ("trunc_n", -2.0,                     0),
        ("round_n", -3.0,                     0),
        ("fmod",    1.5,                      0),
        ("fabs",    4.25,                     0),
        ("ldexp",   12.0,                     0),
        ("frexp_m", 0.75,                     0),
    ]
    for tag, ref, max_ulp in checks:
        assert tag in got, f"Missing output for {tag}"
        ulp = _ulp_diff(got[tag], ref)
        assert ulp <= max_ulp, (
            f"{tag}: got=0x{got[tag]:08X} ({_bits_f32(got[tag])}), "
            f"ref=0x{_f32_bits(ref):08X} ({ref}), ulp={ulp} > {max_ulp}"
        )

    assert (got["nan_sqrt"] & 0x7FFFFFFF) > 0x7F800000
    assert got["ninf_log"] == 0xFF800000
    assert (got["nan_log"] & 0x7FFFFFFF) > 0x7F800000
    assert got["pinf_exp"] == 0x7F800000
    assert got["neg0_sin"] == 0x80000000
    assert "I frexp_e 4" in out
    assert "I edge_flags 1 1 1 1" in out
    assert "I i32 -8369910 -14285 -5 19683 -1 -1" in out
    assert "FPF 3.1416 -123.46 -0.00" in out
    assert "FPE 1.23e+03 1.23E-04 3.14 1e-05" in out
    assert "FPS SPC:nan:INF" in out
    assert "FPI 3 -42.25 0.0150 0.123456 6.75 12.50 x" in out


@pytest.mark.skipif(not LIBM_A.is_file() or not MATH_ROM.is_file(), reason="Requires libm.a and Math_ROM.raw")
def test_fuzix_math_rom_preemption_and_teensy_fpu(tmp_path: Path):
    sys.path.insert(0, str((FUZIX_DIR / "tools").resolve()))
    from mk_sdcard import build_sd_image

    stress_bin, _ = _build_math_bin(tmp_path, "mathstress", STRESS_C, use_libm=True)
    bin_dir = FUZIX_DIR / "userland" / "bin"
    extra = {p.stem: p.read_bytes() for p in sorted(bin_dir.glob("*.bin"))}
    extra["mathstress"] = stress_bin.read_bytes()

    sd_img = tmp_path / "math_stress_sd.img"
    build_sd_image(sd_img, fs_blocks=4096, extra_bins=extra)

    # 1. With Teensy 4.1 HW FPU present: test SW concurrent preemption, toggle ON, HW concurrent preemption, toggle OFF
    out, bus = _run_shell_cmds(
        sd_img,
        [
            "/bin/fpu status",
            "/bin/fpu check; echo CHECK_RC=$?",
            "/bin/mathstress 1 30 & /bin/mathstress 2 30 & /bin/mathstress 3 30 & /bin/mathstress 4 30 & wait",
            "/bin/fpu run hw /bin/mathstress 9 25",
            "/bin/fpu status",
            "/bin/fpu on",
            "/bin/fpu status",
            "/bin/mathstress 1 120 & /bin/mathstress 2 120 & /bin/mathstress 3 120 & /bin/mathstress 4 120 & wait",
            "/bin/fpu off",
            "/bin/fpu status",
        ],
        enable_teensy_fpu=True,
        max_steps=60_000_000,
    )

    assert "Math ROM: Bank $25 (16KiB, SW mode; Teensy FPU: present)" in out
    assert "Math ROM: Bank $25 present" in out
    assert "Teensy FPU: present ($00:A840)" in out
    assert "Math ROM mode set to: HW (Teensy 4.1 FPU)" in out
    assert "CHECK_RC=0" in out
    assert re.search(r"WORKER wid=9 pid=\d+ mode=1 iters=25 errs=0", out)
    assert "Math ROM mode set to: SW (65C816 Math ROM)" in out
    assert bus.ram[0x105F] == 0

    sw_workers = re.findall(r"WORKER wid=(\d+) pid=\d+ mode=0 iters=30 errs=(\d+)", out)
    hw_workers = re.findall(r"WORKER wid=(\d+) pid=\d+ mode=1 iters=120 errs=(\d+)", out)
    assert len(sw_workers) == 4, f"Expected 4 SW workers, got {sw_workers}\n{out[-1000:]}"
    assert len(hw_workers) == 4, f"Expected 4 HW workers, got {hw_workers}\n{out[-1000:]}"
    assert all(e == "0" for _, e in sw_workers), f"SW preemption corruption: {sw_workers}"
    assert all(e == "0" for _, e in hw_workers), f"HW FPU preemption corruption: {hw_workers}"

    # 2. Without Teensy FPU hardware (OpenBus fallback): fpu on must stay safely in SW mode
    out_no_hw, bus_no_hw = _run_shell_cmds(
        sd_img,
        [
            "/bin/fpu status",
            "/bin/fpu check; echo CHECK_RC=$?",
            "/bin/fpu on; echo ON_RC=$?",
            "/bin/fpu run hw /bin/mathstress 1 10",
        ],
        enable_teensy_fpu=False,
    )
    assert "Math ROM: Bank $25 (16KiB, SW mode; Teensy FPU: absent)" in out_no_hw
    assert "Teensy FPU: not detected" in out_no_hw
    assert "CHECK_RC=1" in out_no_hw
    assert "ON_RC=1" in out_no_hw
    assert "remaining in SW mode" in out_no_hw
    assert "running in SW mode" in out_no_hw
    assert "WORKER wid=1" in out_no_hw and "mode=0 iters=10 errs=0" in out_no_hw
    assert bus_no_hw.ram[0x105F] == 0


@pytest.mark.skipif(not LIBM_A.is_file() or not MATH_ROM.is_file(), reason="Requires libm.a and Math_ROM.raw")
def test_fuzix_math_rom_signal_and_multibank_fork(tmp_path: Path):
    sys.path.insert(0, str((FUZIX_DIR / "tools").resolve()))
    import build_userland
    from mk_sdcard import build_sd_image

    src_main = tmp_path / "mbmath_main.c"
    src_b1 = tmp_path / "mbmath_b1.c"
    src_main.write_text(MB_FORK_SIG_MAIN_C, encoding="utf-8")
    src_b1.write_text(MB_FORK_SIG_B1_C, encoding="utf-8")

    out_bin = tmp_path / "mbmath.bin"
    meta = build_userland.build_app_multibank(
        "mbmath",
        [src_main, src_b1],
        out_bin,
        num_code_extra=1,
        num_bss_extra=0,
        num_ram_extra=0,
        extra_libs=[LIBM_A],
    )
    assert meta["total_banks"] == 2

    bin_dir = FUZIX_DIR / "userland" / "bin"
    extra = {p.stem: p.read_bytes() for p in sorted(bin_dir.glob("*.bin"))}
    extra["mbmath"] = out_bin.read_bytes()

    sd_img = tmp_path / "mb_math_sd.img"
    build_sd_image(sd_img, fs_blocks=4096, extra_bins=extra)

    out, _ = _run_shell_cmds(sd_img, ["/bin/mbmath"], enable_teensy_fpu=True)
    assert "MB_PRE_FAIL" not in out
    assert "FORK_FAIL" not in out
    m_child = re.search(r"CHILD_DONE errs=(\d+) sigs=(\d+)", out)
    assert m_child, f"Missing CHILD_DONE in output:\n{out[-1000:]}"
    assert int(m_child.group(1)) == 0, f"Signal/fork corrupted Math ROM calculation: {out[-1000:]}"
    assert "API_MODE prev=0 hw=1" in out
    assert int(m_child.group(2)) >= 2, f"Expected >= 2 SIGINTs delivered to child: {out[-1000:]}"
    assert "PARENT_DONE p0=4 p1ok=1 child_rc=0" in out
