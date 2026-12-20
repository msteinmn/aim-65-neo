"""Hardening & stress tests for FUZIX 0.5 on AIM-65 NEO (Gaps 1-7)."""
from __future__ import annotations

from collections import Counter
import fcntl
from pathlib import Path
import shutil
import struct
import subprocess
import sys
import pytest

from tests.test_fuzix_boot import (
    _ensure_fuzix_hex,
    _load_intel_hex,
    MemoryBus,
    MemoryConsoleAdapter,
    XR68M752,
    VIA6522,
    SDControllerCPLD,
    CPU65C816,
)
from tests.test_fuzix_userland import _prepare_userland_sd, _run_userland_session

REPO_ROOT = Path(__file__).resolve().parents[1]
FUZIX_DIR = REPO_ROOT / "fuzix"
COMPILE_LOCK = FUZIX_DIR / "build" / ".hardening_compile.lock"


def _has_calypsi_toolchain() -> bool:
    return (
        shutil.which("cc65816") is not None
        and shutil.which("as65816") is not None
        and shutil.which("ln65816") is not None
        and (FUZIX_DIR / "build" / "libc" / "libc.a").is_file()
    )


def _compile_c_user_bin(bin_name: str, c_code: str, out_bin: Path) -> None:
    """Compile a standalone 24-bit large-model FUZIX C binary using Calypsi (xdist-safe)."""
    tmp_c = out_bin.with_suffix(".c")
    tmp_c.write_text(c_code, encoding="utf-8")
    COMPILE_LOCK.parent.mkdir(parents=True, exist_ok=True)
    with COMPILE_LOCK.open("w") as lock_f:
        fcntl.flock(lock_f, fcntl.LOCK_EX)
        try:
            subprocess.run(
                [
                    sys.executable,
                    str(FUZIX_DIR / "tools" / "build_userland.py"),
                    bin_name,
                    str(out_bin),
                    str(tmp_c),
                ],
                check=True,
            )
        finally:
            fcntl.flock(lock_f, fcntl.LOCK_UN)


def _boot_fuzix_vm(sd_img: Path):
    hex_path = _ensure_fuzix_hex()
    bus = MemoryBus(system="neo")
    console = MemoryConsoleAdapter()
    uart = XR68M752(base=0xA900, console=console, host_terminal=False)
    via = VIA6522(base=0xA800)
    sd = SDControllerCPLD(base=0xA0E0, image_path=str(sd_img))
    bus.register_device(uart)
    bus.register_device(via)
    bus.register_device(sd)
    math_rom = REPO_ROOT / "build" / "rom" / "Math_ROM.raw"
    if math_rom.is_file():
        bus.load_binary(math_rom.read_bytes(), 0x250000)
    _load_intel_hex(hex_path, bus)

    cpu = CPU65C816(bus)
    bus.set_cpu(cpu)
    cpu.irq_check = lambda: via.irq_active
    cpu.reset()
    cpu.pc = bus.ram[0xFFFC] | (bus.ram[0xFFFD] << 8)
    return cpu, via, console


def _run_with_extra_bin(
    tmp_path: Path,
    bin_name: str,
    c_code: str,
    cmds: list[str],
    max_steps: int = 35_000_000,
    stall_limit: int = 12_000_000,
) -> str:
    sys.path.insert(0, str((FUZIX_DIR / "tools").resolve()))
    from mk_sdcard import build_sd_image

    bin_dir = FUZIX_DIR / "userland" / "bin"
    extra = {p.stem: p.read_bytes() for p in sorted(bin_dir.glob("*.bin"))}
    custom_bin = tmp_path / f"{bin_name}.bin"
    _compile_c_user_bin(bin_name, c_code, custom_bin)
    extra[bin_name] = custom_bin.read_bytes()

    sd_img = tmp_path / f"{bin_name}_sd.img"
    build_sd_image(sd_img, fs_blocks=4096, extra_bins=extra)
    cpu, via, console = _boot_fuzix_vm(sd_img)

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
                f"{bin_name} stalled for {stall_limit} steps at cmd_idx={cmd_idx}/{num_cmds} "
                f"(PC=${cpu.pc:06X}). Recent console:\n{out[-600:]}"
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
            break
    return full_text()


@pytest.mark.skipif(not _has_calypsi_toolchain(), reason="Requires Calypsi 65816 + libc.a")
def test_valaddr_rejects_null_low_straddle_and_upper_bounds(tmp_path: Path) -> None:
    """Gap 1: valaddr() enforces disjoint [$0700,$1000) and [$1000,u_top) windows."""
    code = r"""
#include <errno.h>
#include <fcntl.h>
#include <stdint.h>
#include <stdio.h>
#include <unistd.h>

static char bss_buf[8];

int main(void) {
    char stk_buf[8];
    int fd = open("/etc/motd", O_RDONLY);
    int r_ok_bss = read(fd, bss_buf, 4);
    int r_ok_stk = read(fd, stk_buf, 4);

    errno = 0;
    int r_null = read(fd, (void *)0x0000U, 4);
    int e_null = errno;

    errno = 0;
    int r_low = read(fd, (void *)0x0300U, 4);
    int e_low = errno;

    /* Straddles $0FFF -> $1000 Bank 0 / u_page boundary */
    errno = 0;
    int r_strad = read(fd, (void *)0x0FF8U, 16);
    int e_strad = errno;

    /* Above PROGTOP ($F000) */
    errno = 0;
    int r_hi = read(fd, (void *)0xF000U, 4);
    int e_hi = errno;

    if (fd >= 0) close(fd);
    printf("VALADDR:ok=%d,%d|bad=%d:%d,%d:%d,%d:%d,%d:%d\n",
           r_ok_bss, r_ok_stk,
           r_null, e_null, r_low, e_low, r_strad, e_strad, r_hi, e_hi);
    return 0;
}
"""
    out = _run_with_extra_bin(tmp_path, "t_valaddr", code, ["/bin/t_valaddr"])
    assert "VALADDR:ok=4,4|bad=" in out, out
    line = next(ln for ln in out.splitlines() if ln.startswith("VALADDR:"))
    bad_part = line.split("|bad=", 1)[1].strip()
    for pair in bad_part.split(","):
        ret_s, err_s = pair.split(":")
        assert int(ret_s) == -1, f"Expected -1 return, got {line}"
        assert int(err_s) == 14, f"Expected EFAULT (14), got {line}"


@pytest.mark.skipif(not _has_calypsi_toolchain(), reason="Requires Calypsi 65816 + libc.a")
def test_24bit_signal_return_longjmp_ctrlc_and_sigpipe(tmp_path: Path) -> None:
    """Gap 2: 24-bit signal RTL return, longjmp unwind, SIGPIPE, and DUART Ctrl-C."""
    code = r"""
#include <setjmp.h>
#include <signal.h>
#include <stdint.h>
#include <stdio.h>
#include <unistd.h>

static jmp_buf env;
static volatile int usr1_ok = 0;
static volatile int int_ok = 0;

static void on_usr1(int s) {
    /* Exercise DP scratch inside handler before returning via RTL trampoline */
    volatile uint32_t tmp = 0x12345678UL;
    tmp ^= 0x00FF00FFUL;
    usr1_ok = (s == SIGUSR1 && tmp == 0x12CB5687UL) ? 1 : 0;
}

static void on_int(int s) {
    int_ok = (s == SIGINT) ? 1 : 0;
    longjmp(env, 42);
}

int main(void) {
    volatile double acc = 1.5;
    int v;
    signal(SIGUSR1, on_usr1);
    kill(getpid(), SIGUSR1);
    acc = acc * 2.0 + 0.5;
    printf("SIG_RET:usr1=%d,acc10=%d\n", usr1_ok, (int)(acc * 10.0));

    signal(SIGINT, on_int);
    v = setjmp(env);
    if (v == 0) {
        kill(getpid(), SIGINT);
        printf("SIG_FAIL_NO_JUMP\n");
    } else {
        printf("SIG_JMP:int=%d,v=%d,acc10=%d\n", int_ok, v, (int)(acc * 10.0));
    }
    return 0;
}
"""
    out = _run_with_extra_bin(
        tmp_path,
        "t_sigjmp",
        code,
        [
            "/bin/t_sigjmp",
            "seq 1 200 | head -2",
            "echo AFTER_SIGPIPE",
        ],
    )
    assert "SIG_RET:usr1=1,acc10=35" in out, out
    assert "SIG_JMP:int=1,v=42,acc10=35" in out, out
    assert "AFTER_SIGPIPE" in out, out

    # Hardware DUART Ctrl-C (0x03) interrupting a foreground sleep 5
    sd_img = _prepare_userland_sd(tmp_path)
    cpu, via, console = _boot_fuzix_vm(sd_img)
    sent_bootdev = False
    sent_login = False
    sent_sleep = False
    sent_ctrlc = False
    sent_echo = False
    sleep_step = 0
    for step in range(25_000_000):
        cycles = cpu.step()
        via.tick(cycles if cycles > 0 else 4)
        if step & 0x3FF:
            continue
        out2 = console.full_text()
        if not sent_bootdev and "bootdev:" in out2:
            console.send_keys("hda1\r")
            sent_bootdev = True
        elif sent_bootdev and not sent_login and "login: " in out2:
            console.send_keys("root\r")
            sent_login = True
        elif sent_login and not sent_sleep and out2.count("# ") >= 1:
            console.send_keys("sleep 5\r")
            sent_sleep = True
            sleep_step = step
        elif sent_sleep and not sent_ctrlc and (step - sleep_step) > 200_000:
            console.send_keys("\x03")
            sent_ctrlc = True
        elif sent_ctrlc and not sent_echo and out2.count("# ") >= 2:
            console.send_keys("echo CTRLC_OK\r")
            sent_echo = True
        elif sent_echo and out2.count("# ") >= 3:
            break
    out2 = console.full_text()
    assert "CTRLC_OK" in out2, out2


@pytest.mark.skipif(not _has_calypsi_toolchain(), reason="Requires Calypsi 65816 + libc.a")
def test_three_gen_fork_no_exec_reloc_and_binary_integrity(tmp_path: Path) -> None:
    """Gap 3: 3-level fork() without execve() relocates real pointers and preserves non-pointer binary data."""
    code = r"""
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <unistd.h>
#include <sys/wait.h>

int main(void) {
    uint8_t *buf = (uint8_t *)malloc(256);
    uint8_t *alias;
    uint8_t pbank;
    int i, st;
    pid_t p1, p2;
    if (!buf) return 1;

    pbank = (uint8_t)(((uintptr_t)buf >> 16) & 0xFFU);
    for (i = 0; i < 256; i++) buf[i] = (uint8_t)((i * 17) & 0xFFU);
    alias = &buf[64];
    *alias = 0xA5;

    /* Non-pointer binary patterns carrying parent bank byte:
     *  (a) odd-aligned tuple at buf[9..12]
     *  (b) even-aligned tuple with offset >= u_break (0xEA00) at buf[16..19]
     *  (c) even-aligned tuple with byte3 != 0 at buf[24..27] */
    buf[9]  = 0x34; buf[10] = 0x12; buf[11] = pbank; buf[12] = 0x00;
    buf[16] = 0x00; buf[17] = 0xEA; buf[18] = pbank; buf[19] = 0x00;
    buf[24] = 0x34; buf[25] = 0x12; buf[26] = pbank; buf[27] = 0x01;

    p1 = fork();
    if (p1 == 0) {
        *alias = 0x5A;
        p2 = fork();
        if (p2 == 0) {
            uint8_t gbank = (uint8_t)(((uintptr_t)buf >> 16) & 0xFFU);
            uint8_t abank = (uint8_t)(((uintptr_t)alias >> 16) & 0xFFU);
            int ptr_ok = (gbank != pbank && abank == gbank && *alias == 0x5A);
            int bin_ok = (
                buf[9] == 0x34 && buf[10] == 0x12 && buf[11] == pbank && buf[12] == 0x00 &&
                buf[16] == 0x00 && buf[17] == 0xEA && buf[18] == pbank && buf[19] == 0x00 &&
                buf[24] == 0x34 && buf[25] == 0x12 && buf[26] == pbank && buf[27] == 0x01 &&
                buf[255] == (uint8_t)((255 * 17) & 0xFFU)
            );
            printf("FORK3:ptr=%d,bin=%d,pb=%u,gb=%u\n", ptr_ok, bin_ok, pbank, gbank);
            _exit((ptr_ok && bin_ok) ? 0 : 2);
        }
        waitpid(p2, &st, 0);
        _exit(WEXITSTATUS(st));
    }
    waitpid(p1, &st, 0);
    /* Parent copy must remain isolated */
    printf("PARENT_ISO:%d\n", (*alias == 0xA5));
    free(buf);
    return WEXITSTATUS(st);
}
"""
    out = _run_with_extra_bin(tmp_path, "t_fork3", code, ["/bin/t_fork3"])
    assert "FORK3:ptr=1,bin=1," in out, out
    assert "PARENT_ISO:1" in out, out


@pytest.mark.skipif(not _has_calypsi_toolchain(), reason="Requires Calypsi 65816 + libc.a")
def test_bank_exhaustion_no_leak_and_sbrk_progtop_cap(tmp_path: Path) -> None:
    """Gap 4: Exhaust all MAX_MAPS=16 banks cleanly, reap with zero leaks, and cap sbrk < PROGTOP."""
    code = r"""
#include <errno.h>
#include <stdint.h>
#include <stdio.h>
#include <unistd.h>
#include <sys/wait.h>

int main(void) {
    int pfd[2];
    int spawned = 0, limit_err = 0, st;
    pid_t pids[36];
    int brk_fail = 0;
    uint16_t max_brk = 0;

    if (pipe(pfd) < 0) return 1;
    for (int i = 0; i < 36; i++) {
        errno = 0;
        pid_t p = fork();
        if (p == 0) {
            char c;
            close(pfd[1]);
            (void)read(pfd[0], &c, 1);
            _exit(0);
        } else if (p < 0) {
            limit_err = errno;
            break;
        }
        pids[spawned++] = p;
    }
    /* Release and reap all children */
    close(pfd[1]);
    close(pfd[0]);
    for (int i = 0; i < spawned; i++) waitpid(pids[i], &st, 0);

    /* Wave 2: spawn again to prove zero banks leaked */
    int wave2 = 0;
    for (int i = 0; i < 4; i++) {
        pid_t p = fork();
        if (p == 0) _exit(0);
        if (p > 0) {
            waitpid(p, &st, 0);
            wave2++;
        }
    }

    /* Increment heap in positive signed 16-bit steps until PROGTOP rejects it */
    for (int i = 0; i < 24; i++) {
        void *r = sbrk(4096);
        if (r == (void *)-1L) {
            brk_fail = 1;
            break;
        }
        max_brk = (uint16_t)((uintptr_t)sbrk(0) & 0xFFFFU);
    }
    printf("LIMITS:spawned=%d,err=%d,wave2=%d,brk_fail=%d,top_ok=%d\n",
           spawned, limit_err, wave2, brk_fail, (max_brk < 0xF000U));
    return 0;
}
"""
    out = _run_with_extra_bin(tmp_path, "t_limits", code, ["/bin/t_limits"], max_steps=60_000_000)
    assert "LIMITS:" in out, out
    line = next(ln for ln in out.splitlines() if ln.startswith("LIMITS:"))
    kv = dict(item.split("=") for item in line.split("LIMITS:", 1)[1].strip().split(","))
    assert 24 <= int(kv["spawned"]) <= 30, line
    assert int(kv["err"]) in (11, 12), f"Expected EAGAIN(11) or ENOMEM(12), got {line}"
    assert int(kv["wave2"]) == 4, line
    assert int(kv["brk_fail"]) == 1, line
    assert int(kv["top_ok"]) == 1, line


@pytest.mark.slow
def test_concurrent_disk_and_pipeline_preemption(tmp_path: Path) -> None:
    """Gap 5: Concurrent background disk workers + 3-stage foreground pipeline under 100 Hz preemption."""
    cmds = [
        "echo z > /tmp/p1 && echo a >> /tmp/p1 && echo m >> /tmp/p1 && echo a >> /tmp/p1",
        "cp /tmp/p1 /tmp/p2 &",
        "dd if=/etc/motd of=/tmp/p3 bs=32 count=2 &",
        "cksum /tmp/p1 > /tmp/p1.sum &",
        "cat /tmp/p1 | sort | uniq > /tmp/p1.sorted",
        "wait",
        "cat /tmp/p1.sorted && cmp /tmp/p1 /tmp/p2 && cat /tmp/p1.sum && echo CONC_OK",
    ]
    out = _run_userland_session(tmp_path, cmds, max_steps=50_000_000)
    assert "CONC_OK" in out, out


def _audit_fuzix_v1_fs(raw: bytes, part_lba: int) -> None:
    """Full offline FUZIX v1 fsck: superblock, inode blocks, link counts, and free-block chain."""
    def rd_blk(blk_num: int) -> bytes:
        off = (part_lba + blk_num) * 512
        return raw[off : off + 512]

    sb = rd_blk(1)
    s_mounted, s_isize, s_fsize, s_nfree = struct.unpack_from("<HHHH", sb, 0)
    assert s_mounted == 0x31C6, f"Bad FUZIX superblock magic: 0x{s_mounted:04X}"
    assert 2 < s_isize < s_fsize <= 65535, f"Invalid geometry: isize={s_isize}, fsize={s_fsize}"
    assert 0 <= s_nfree <= 50, f"Invalid s_nfree: {s_nfree}"

    max_inodes = (s_isize - 2) * 8
    alloc_blocks: set[int] = set()
    dir_links: Counter[int] = Counter()
    inode_nlink: dict[int, int] = {}

    def claim(b: int, ctx: str) -> None:
        assert s_isize <= b < s_fsize, f"{ctx}: block {b} out of [{s_isize}, {s_fsize})"
        assert b not in alloc_blocks, f"{ctx}: duplicate block claim {b}"
        alloc_blocks.add(b)

    for ino in range(1, max_inodes):
        iblk = rd_blk(2 + (ino // 8))
        ioff = (ino % 8) * 64
        mode, nlink, _uid, _gid, size = struct.unpack_from("<HHHHI", iblk, ioff)
        if mode == 0:
            continue
        inode_nlink[ino] = nlink
        ftype = mode & 0xF000
        if ftype not in (0x8000, 0x4000):
            continue

        direct = struct.unpack_from("<18H", iblk, ioff + 24)
        ind1, ind2 = struct.unpack_from("<HH", iblk, ioff + 60)
        file_data_blks: list[int] = []

        for b in direct:
            if b:
                claim(b, f"ino {ino} direct")
                file_data_blks.append(b)
        if ind1:
            claim(ind1, f"ino {ino} ind1")
            for b in struct.unpack_from("<256H", rd_blk(ind1), 0):
                if b:
                    claim(b, f"ino {ino} ind1 leaf")
                    file_data_blks.append(b)
        if ind2:
            claim(ind2, f"ino {ino} ind2")
            for ib in struct.unpack_from("<256H", rd_blk(ind2), 0):
                if ib:
                    claim(ib, f"ino {ino} ind2 mid")
                    for b in struct.unpack_from("<256H", rd_blk(ib), 0):
                        if b:
                            claim(b, f"ino {ino} ind2 leaf")
                            file_data_blks.append(b)

        if ftype == 0x4000:
            rem = size
            for b in file_data_blks:
                if rem <= 0:
                    break
                buf = rd_blk(b)
                take = min(512, rem)
                for doff in range(0, take, 32):
                    d_ino = struct.unpack_from("<H", buf, doff)[0]
                    if d_ino:
                        dir_links[d_ino] += 1
                rem -= take

    for ino, expected_nlink in inode_nlink.items():
        assert dir_links[ino] == expected_nlink, (
            f"Inode {ino} nlink mismatch: header={expected_nlink}, dir_refs={dir_links[ino]}"
        )

    free_blocks: set[int] = set()
    nfree = s_nfree
    entries = struct.unpack_from("<50H", sb, 8)
    while nfree > 0:
        assert nfree <= 50, f"Corrupt free-list block nfree={nfree}"
        for b in entries[1:nfree]:
            if b:
                assert s_isize <= b < s_fsize, f"Free block {b} out of range"
                assert b not in free_blocks, f"Duplicate free block {b}"
                free_blocks.add(b)
        nxt = entries[0]
        if nxt == 0:
            break
        assert s_isize <= nxt < s_fsize, f"Free-chain link block {nxt} out of range"
        assert nxt not in free_blocks, f"Cycle in free-block chain at {nxt}"
        free_blocks.add(nxt)
        blk = rd_blk(nxt)
        nfree = struct.unpack_from("<H", blk, 0)[0]
        entries = struct.unpack_from("<50H", blk, 2)

    overlap = alloc_blocks & free_blocks
    assert not overlap, f"Blocks both allocated and free: {sorted(overlap)[:10]}"
    total_data_blocks = s_fsize - s_isize
    assert len(alloc_blocks) + len(free_blocks) == total_data_blocks, (
        f"Orphaned/leaked blocks: alloc={len(alloc_blocks)} + free={len(free_blocks)} != {total_data_blocks}"
    )


@pytest.mark.slow
def test_offline_fuzix_fs_consistency_after_churn(tmp_path: Path) -> None:
    """Gap 6: Full offline FUZIX v1 fsck after file, link, and directory churn."""
    sd_img = _prepare_userland_sd(tmp_path)
    cmds = [
        "mkdir /tmp/audit",
        "echo churn_data > /tmp/audit/item1",
        "cp /tmp/audit/item1 /tmp/audit/item2",
        "ln /tmp/audit/item2 /tmp/audit/item2_lnk",
        "rm /tmp/audit/item1 /tmp/audit/item2 /tmp/audit/item2_lnk",
        "rmdir /tmp/audit",
        "sync && echo AUDIT_SYNC_DONE",
    ]
    cpu, via, console = _boot_fuzix_vm(sd_img)
    sent_bootdev = False
    sent_login = False
    cmd_idx = 0
    for step in range(45_000_000):
        cycles = cpu.step()
        via.tick(cycles if cycles > 0 else 4)
        if step & 0x3FF:
            continue
        out = console.full_text()
        if not sent_bootdev and "bootdev:" in out:
            console.send_keys("hda1\r")
            sent_bootdev = True
        elif sent_bootdev and not sent_login and "login: " in out:
            console.send_keys("root\r")
            sent_login = True
        elif sent_login and cmd_idx < len(cmds) and out.count("# ") > cmd_idx:
            console.send_keys(cmds[cmd_idx] + "\r")
            cmd_idx += 1
        if cmd_idx >= len(cmds) and out.count("# ") > len(cmds):
            break
    assert "AUDIT_SYNC_DONE" in console.full_text(), console.full_text()

    raw = sd_img.read_bytes()
    p1_start = struct.unpack_from("<I", raw, 0x1BE + 8)[0]
    _audit_fuzix_v1_fs(raw, p1_start)


@pytest.mark.skipif(not _has_calypsi_toolchain(), reason="Requires Calypsi 65816 + libc.a")
def test_fp_and_uint64_context_switch_integrity(tmp_path: Path) -> None:
    """Gap 7a: Concurrent IEEE-754 double & uint64_t loops survive 100 Hz timer preemptions."""
    code = r"""
#include <stdint.h>
#include <stdio.h>
#include <unistd.h>
#include <sys/wait.h>

static int run_work(uint64_t seed, double bias) {
    uint64_t h = seed;
    double acc = bias;
    int i;
    for (i = 0; i < 400; i++) {
        h = (h * 6364136223846793005ULL) + 1442695040888963407ULL;
        acc = (acc * 1.0005) + 0.125;
    }
    uint64_t h_exp = seed;
    double a_exp = bias;
    for (i = 0; i < 400; i++) {
        h_exp = (h_exp * 6364136223846793005ULL) + 1442695040888963407ULL;
        a_exp = (a_exp * 1.0005) + 0.125;
    }
    return (h == h_exp) && (acc == a_exp);
}

int main(void) {
    int st = 0;
    pid_t p = fork();
    if (p == 0) {
        int ok_c = run_work(0xCAFEBABE12345678ULL, 2.25);
        printf("FP64_CHILD:%d\n", ok_c);
        _exit(ok_c ? 0 : 1);
    }
    int ok_p = run_work(0x0123456789ABCDEFULL, 1.5);
    waitpid(p, &st, 0);
    printf("FP64_PARENT:%d,CHILD_RC:%d\n", ok_p, WEXITSTATUS(st));
    return 0;
}
"""
    out = _run_with_extra_bin(tmp_path, "t_fp64", code, ["/bin/t_fp64"], max_steps=50_000_000)
    assert "FP64_CHILD:1" in out, out
    assert "FP64_PARENT:1,CHILD_RC:0" in out, out


@pytest.mark.slow
def test_interactive_fsh_line_editing_and_sh_heredoc(tmp_path: Path) -> None:
    """Gap 7b: sh here-documents + interactive /bin/fsh libreadline editing & history."""
    sd_img = _prepare_userland_sd(tmp_path)
    cpu, via, console = _boot_fuzix_vm(sd_img)

    stage = 0
    stage_step = 0
    for step in range(45_000_000):
        cycles = cpu.step()
        via.tick(cycles if cycles > 0 else 4)
        if step & 0x3FF:
            continue
        out = console.full_text()
        if stage == 0 and "bootdev:" in out:
            console.send_keys("hda1\r")
            stage = 1
        elif stage == 1 and "login: " in out:
            console.send_keys("root\r")
            stage = 11
        elif stage == 11 and out.count("# ") >= 1:
            console.send_keys("cat <<EOF> /tmp/hd.txt\rHEREDOC_LINE_1\rHEREDOC_LINE_2\rEOF\r")
            stage = 2
        elif stage == 2 and out.count("# ") >= 2:
            console.send_keys("cat /tmp/hd.txt\r")
            stage = 3
        elif stage == 3 and "HEREDOC_LINE_2" in out and out.count("# ") >= 3:
            console.send_keys("fsh\r")
            stage = 4
            stage_step = step
        elif stage == 4 and out.count("# ") >= 4 and (step - stage_step) > 50_000:
            console.send_keys("echo FSH_FIRST\r")
            stage = 5
            stage_step = step
        elif stage == 5 and "FSH_FIRST" in out and out.count("# ") >= 5:
            console.send_keys("echo FSH_XXXX\x08\x08\x08\x08EDIT\r")
            stage = 6
            stage_step = step
        elif stage == 6 and "FSH_EDIT" in out and out.count("# ") >= 6:
            console.send_keys("\x10\r")
            stage = 7
            stage_step = step
        elif stage == 7 and out.count("FSH_EDIT") >= 3 and out.count("# ") >= 7:
            console.send_keys("exit\r")
            stage = 8
        elif stage == 8 and out.count("# ") >= 8:
            break
        if cpu.halted:
            break

    out = console.full_text()
    assert "HEREDOC_LINE_1" in out and "HEREDOC_LINE_2" in out, out
    assert "FSH_FIRST" in out, out
    assert out.count("FSH_EDIT") >= 2, out


@pytest.mark.slow
def test_sh_trap_and_ed_async_ctrlc_recovery(tmp_path: Path) -> None:
    """Item 1 closure: async DUART Ctrl-C (0x03) recovers sh trap loop and ed cleanly."""
    sd_img = _prepare_userland_sd(tmp_path)
    cpu, via, console = _boot_fuzix_vm(sd_img)

    stage = 0
    stage_step = 0
    for step in range(45_000_000):
        cycles = cpu.step()
        via.tick(cycles if cycles > 0 else 4)
        if step & 0x3FF:
            continue
        out = console.full_text()

        if stage == 0 and "bootdev:" in out:
            console.send_keys("hda1\r")
            stage = 1
        elif stage == 1 and "login: " in out:
            console.send_keys("root\r")
            stage = 11
        elif stage == 11 and out.count("# ") >= 1:
            # Busy user-space loop with SIGINT trap that breaks out cleanly on ^C
            console.send_keys("stop=0; trap 'echo TRAP_CAUGHT; stop=1' 2\r")
            stage = 2
        elif stage == 2 and out.count("# ") >= 2:
            console.send_keys("while test $stop = 0; do :; done\r")
            stage = 3
            stage_step = step
        elif stage == 3 and (step - stage_step) > 250_000:
            # Deliver async Ctrl-C mid-loop
            console.send_keys("\x03")
            stage = 4
            stage_step = step
        elif stage == 4 and out.count("# ") >= 3:
            console.send_keys("echo AFTER_SH_TRAP\r")
            stage = 5
        elif stage == 5 and "AFTER_SH_TRAP" in out and out.count("# ") >= 4:
            # Launch ed, enter append mode, interrupt with Ctrl-C, then quit cleanly
            console.send_keys("ed\r")
            stage = 6
            stage_step = step
        elif stage == 6 and (step - stage_step) > 250_000:
            console.send_keys("a\rhello ed\r")
            stage = 7
            stage_step = step
        elif stage == 7 and (step - stage_step) > 150_000:
            console.send_keys("\x03")
            stage = 8
            stage_step = step
        elif stage == 8 and "Interrupt" in out and (step - stage_step) > 50_000:
            console.send_keys("q\r")
            stage = 9
            stage_step = step
        elif stage == 9 and out.count("# ") >= 5:
            console.send_keys("echo AFTER_ED_INTR\r")
            stage = 10
            stage_step = step
        elif stage == 10 and "AFTER_ED_INTR" in out and out.rstrip().endswith("#"):
            break
        if cpu.halted:
            break

    out = console.full_text()
    assert "TRAP_CAUGHT" in out, out
    assert "AFTER_SH_TRAP" in out, out
    assert "AFTER_ED_INTR" in out, out
