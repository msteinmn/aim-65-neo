"""Milestone 3 Phase 1 tests: multi-bank (>56 KiB) executables, double-indirect files,
far-pointer syscalls, multi-bank fork(), and zero bank leaks."""
from __future__ import annotations

import subprocess
import struct
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))
FUZIX_TOOLS = REPO_ROOT / "fuzix" / "tools"
if str(FUZIX_TOOLS) not in sys.path:
    sys.path.insert(0, str(FUZIX_TOOLS))

from tests.test_fuzix_hardening import (
    _audit_fuzix_v1_fs,
    _boot_fuzix_vm,
    _has_calypsi_toolchain,
)


MBTEST_B1_C = r"""
#include <stdint.h>

/* 62 KiB read-only payload in extra code/cfar bank (two <=32 KiB arrays for 16-bit ptrdiff_t) */
const uint8_t mb_ro_bank1[31744] = {
    0x11, 0x22, 0x33, 0x44, 0x55, 0x66, 0x77, 0x88,
    [28672] = 0xA5
};
const uint8_t mb_ro_bank1_hi[31744] = {
    [31743] = 0x5A
};

const char mb_far_path[] = "/tmp/mb_far_io.txt";
const char mb_far_msg[]  = "MULTIBANK_FAR_SYSCALL_PAYLOAD_OK";

uint32_t mb_bank1_sum(uint32_t seed) {
    uint32_t s = seed;
    s += mb_ro_bank1[0];
    s += mb_ro_bank1[7];
    s += mb_ro_bank1[28672];
    s += mb_ro_bank1_hi[31743];
    return s;
}
"""

MBTEST_B2_C = r"""
#include <stdint.h>

/* 62 KiB read-only payload in extra code/cfar bank 2 (pushes binary > 140 KiB -> double-indirect!) */
const uint8_t mb_ro_bank2[31744] = {
    0x99, 0xAA, 0xBB, 0xCC, 0xDD, 0xEE, 0xF0, 0x0F,
    [30000] = 0x3C
};
const uint8_t mb_ro_bank2_hi[31744] = {
    [31743] = 0xC3
};

/* 32 KiB zero-initialized far BSS placed in dedicated BssBank3 */
uint8_t mb_zfar_buf[32768];

extern uint32_t mb_bank1_sum(uint32_t seed);

uint32_t mb_bank2_chain(uint32_t seed) {
    uint32_t s = mb_bank1_sum(seed);
    s += mb_ro_bank2[0];
    s += mb_ro_bank2[7];
    s += mb_ro_bank2[30000];
    s += mb_ro_bank2_hi[31743];
    return s;
}
"""

MBTEST_MAIN_C = r"""
#include <fcntl.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <sys/wait.h>
#include <unistd.h>

extern uint16_t __get_dbr(void);
extern const uint8_t mb_ro_bank1[31744];
extern const uint8_t mb_ro_bank2[31744];
extern const char mb_far_path[];
extern const char mb_far_msg[];
extern uint8_t mb_zfar_buf[32768];
extern uint32_t mb_bank2_chain(uint32_t seed);

struct neo_mb_info {
    uint16_t magic;
    uint8_t  total_banks;
    uint8_t  code_banks;
    uint8_t  ram_banks;
    uint8_t  flags;
    uint16_t reloc_cached;
    uint8_t  phys_bank[16];
    uint8_t  pad[8];
};

static const uint8_t mb_ro_extra_pad[20480] = { 0x01, [20479] = 0x02 };

static uint8_t ptr_bank(const void *p) {
    volatile uintptr_t v = (uintptr_t)p;
    return (uint8_t)(v >> 16);
}

int main(void) {
    uint16_t dbr = __get_dbr();
    const struct neo_mb_info *info = (const struct neo_mb_info *)((uintptr_t)dbr << 16);
    uint8_t *ram_bank;
    uint32_t sum;
    int fd, pfd[2], st = 0;
    struct stat sb;
    pid_t pid;
    uint8_t b_ro1, b_ro2, b_zfar, b_ram;

    if (info->magic != 0x424DU || info->total_banks != 5U || info->ram_banks != 1U) {
        printf("MB_FAIL_INFO magic=%04x tot=%u ram=%u\n",
               info->magic, info->total_banks, info->ram_banks);
        return 1;
    }

    b_ro1  = ptr_bank(mb_ro_bank1);
    b_ro2  = ptr_bank(mb_ro_bank2);
    b_zfar = ptr_bank(mb_zfar_buf);
    b_ram  = info->phys_bank[4];

    if (b_ro1 == dbr || b_ro2 == dbr || b_ro1 == b_ro2 || b_zfar == dbr || b_ram == 0U || b_ram == dbr) {
        printf("MB_FAIL_BANKS dbr=%u ro1=%u ro2=%u zfar=%u ram=%u\n",
               dbr, b_ro1, b_ro2, b_zfar, b_ram);
        return 2;
    }

    /* 1. Cross-bank JSL chain + cfar verification */
    sum = mb_bank2_chain(100UL);
    /* 100 + (0x11+0x88+0xA5+0x5A=0x198=408) + (0x99+0x0F+0x3C+0xC3=0x1A7=423) = 931 */
    sum += (uint32_t)mb_ro_extra_pad[0] + (uint32_t)mb_ro_extra_pad[20479];
    if (sum != 934UL) {
        printf("MB_FAIL_SUM %lu\n", (unsigned long)sum);
        return 3;
    }

    /* 2. Verify zfar BSS bank and pure-RAM bank were zeroed on exec */
    ram_bank = (uint8_t *)((uintptr_t)b_ram << 16);
    if (mb_zfar_buf[0] != 0U || mb_zfar_buf[32767] != 0U || ram_bank[0] != 0U || ram_bank[32767] != 0U) {
        printf("MB_FAIL_ZERO\n");
        return 4;
    }

    /* 3. Far-pointer syscalls: open/write/lseek/read/stat/unlink with far path & far buffers */
    fd = open(mb_far_path, O_CREAT | O_TRUNC | O_RDWR, 0644);
    if (fd < 0) { printf("MB_FAIL_OPEN\n"); return 5; }
    if (write(fd, mb_far_msg, (int)strlen(mb_far_msg)) != (int)strlen(mb_far_msg)) {
        printf("MB_FAIL_WRITE\n");
        return 6;
    }
    if (lseek(fd, 0L, SEEK_SET) != 0L) { printf("MB_FAIL_SEEK\n"); return 7; }
    /* Read into pure-RAM extra bank (bank 4) and into zfar BSS bank (bank 3) */
    memset(ram_bank, 0, 64);
    if (read(fd, ram_bank, 64) != (int)strlen(mb_far_msg)) { printf("MB_FAIL_READ\n"); return 8; }
    close(fd);
    if (strcmp((const char *)ram_bank, mb_far_msg) != 0) { printf("MB_FAIL_CMP\n"); return 9; }
    if (stat(mb_far_path, &sb) != 0 || sb.st_size != (off_t)strlen(mb_far_msg)) {
        printf("MB_FAIL_STAT\n");
        return 10;
    }
    if (unlink(mb_far_path) != 0) { printf("MB_FAIL_UNLINK\n"); return 11; }

    /* 4. Multi-bank fork() isolation + far-buffer pipe IPC */
    mb_zfar_buf[12345] = 0x42U;
    ram_bank[24000] = 0x77U;
    if (pipe(pfd) != 0) { printf("MB_FAIL_PIPE\n"); return 12; }

    pid = fork();
    if (pid < 0) { printf("MB_FAIL_FORK\n"); return 13; }
    if (pid == 0) {
        const struct neo_mb_info *cinfo = (const struct neo_mb_info *)((uintptr_t)__get_dbr() << 16);
        uint8_t *cram = (uint8_t *)((uintptr_t)cinfo->phys_bank[4] << 16);
        uint32_t csum = mb_bank2_chain(200UL); /* 1031 */
        close(pfd[0]);
        if (mb_zfar_buf[12345] != 0x42U || cram[24000] != 0x77U || csum != 1031UL) {
            printf("CHILD_FAIL zfar=%02x cram=%02x csum=%lu\n",
                   mb_zfar_buf[12345], cram[24000], (unsigned long)csum);
            fflush(stdout);
            _exit(20);
        }
        /* Mutate child's own extra banks; must NOT affect parent */
        mb_zfar_buf[12345] = 0x99U;
        cram[24000] = 0xEEU;
        memcpy(cram + 100, "CHILD_MB_FORK_OK", 16);
        {
            int wr = (int)write(pfd[1], cram + 100, 16);
            printf("CHILD_W fd=%d wr=%d\n", pfd[1], wr);
            fflush(stdout);
            if (wr != 16) _exit(21);
        }
        close(pfd[1]);
        _exit(0);
    }

    close(pfd[1]);
    memset(mb_zfar_buf + 512, 0, 32);
    {
        int pr = read(pfd[0], mb_zfar_buf + 512, 16);
        if (pr != 16) {
            {
                pid_t wr = waitpid(pid, &st, 0);
                printf("MB_FAIL_PREAD pid=%d fds=%d,%d r=%d wr=%d st=%x\n",
                       (int)pid, pfd[0], pfd[1], pr, (int)wr, st);
            }
            return 14;
        }
    }
    close(pfd[0]);
    waitpid(pid, &st, 0);
    if (!WIFEXITED(st) || WEXITSTATUS(st) != 0) {
        printf("MB_FAIL_CHILD st=%x\n", st);
        return 15;
    }
    if (mb_zfar_buf[12345] != 0x42U || ram_bank[24000] != 0x77U) {
        printf("MB_FAIL_ISOLATION zfar=%02x ram=%02x\n", mb_zfar_buf[12345], ram_bank[24000]);
        return 16;
    }
    if (memcmp(mb_zfar_buf + 512, "CHILD_MB_FORK_OK", 16) != 0) {
        printf("MB_FAIL_IPC\n");
        return 17;
    }

    printf("MBTEST_ALL_OK banks=%u sum=%lu\n", info->total_banks, (unsigned long)sum);
    return 0;
}
"""


@pytest.mark.skipif(not _has_calypsi_toolchain(), reason="Requires Calypsi 65816 + libc.a")
def test_m3_multibank_exec_double_indirect_far_syscalls_and_fork(tmp_path: Path) -> None:
    """Milestone 3 Phase 1: 5-bank (>140 KiB, double-indirect) C binary with far syscalls, fork(), and zero bank leaks."""
    import build_userland
    import mk_sdcard

    src_main = tmp_path / "mbtest_main.c"
    src_b1 = tmp_path / "mbtest_b1.c"
    src_b2 = tmp_path / "mbtest_b2.c"
    src_main.write_text(MBTEST_MAIN_C, encoding="utf-8")
    src_b1.write_text(MBTEST_B1_C, encoding="utf-8")
    src_b2.write_text(MBTEST_B2_C, encoding="utf-8")

    out_bin = tmp_path / "mbtest"
    meta = build_userland.build_app_multibank(
        "mbtest",
        [src_main, src_b1, src_b2],
        out_bin,
        num_code_extra=2,
        num_bss_extra=1,
        num_ram_extra=1,
    )
    assert meta["total_banks"] == 5
    # Must exceed 137 KiB (18 + 256 blocks = 140,288 B) to exercise FUZIX v1 double-indirect blocks!
    assert meta["file_bytes"] > 140_288, f"Expected >137 KiB double-indirect binary, got {meta['file_bytes']}B"

    # Build SD image containing standard userland + our >140 KiB multi-bank mbtest binary
    extra_bins: dict[str, bytes] = {}
    ubin_dir = REPO_ROOT / "fuzix" / "userland" / "bin"
    if not all((ubin_dir / f"{cmd}.bin").is_file() for cmd in ("sh", "free", "sync")):
        subprocess.run(
            [sys.executable, str(FUZIX_TOOLS / "build_userland.py"), "--batch"],
            check=True,
        )
    for f in sorted(ubin_dir.glob("*.bin")):
        if f.is_file():
            extra_bins[f.stem] = f.read_bytes()
    assert "sh" in extra_bins and "free" in extra_bins
    extra_bins["mbtest"] = out_bin.read_bytes()

    sd_img = tmp_path / "m3_mbtest_sd.img"
    mk_sdcard.build_sd_image(sd_img, fs_blocks=4096, extra_bins=extra_bins)

    # Verify offline fsck accepts the newly written double-indirect inode
    raw = sd_img.read_bytes()
    p1_start = struct.unpack_from("<I", raw, 0x1BE + 8)[0]
    _audit_fuzix_v1_fs(raw, p1_start)

    cmds = [
        "sleep 1",
        "free",
        "mbtest && echo MB_EXIT_0",
        "free",
        "sync && echo M3_P1_DONE",
    ]
    cpu, via, console = _boot_fuzix_vm(sd_img)
    sent_bootdev = False
    sent_login = False
    cmd_idx = 0
    last_out_len = 0
    last_progress_step = 0
    stall_limit = 25_000_000
    for step in range(90_000_000):
        cycles = cpu.step()
        via.tick(cycles if cycles > 0 else 4)
        if step & 0x3FF:
            continue
        out = console.full_text()
        if len(out) != last_out_len:
            last_out_len = len(out)
            last_progress_step = step
        elif step - last_progress_step > stall_limit:
            raise AssertionError(
                f"FUZIX stalled for {stall_limit} steps at cmd_idx={cmd_idx}/{len(cmds)} "
                f"(PC=${cpu.pc:06X}). Recent console:\n{out[-800:]}"
            )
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

    out = console.full_text()
    assert "MBTEST_ALL_OK banks=5 sum=934" in out, out
    assert "MB_EXIT_0" in out, out
    assert "M3_P1_DONE" in out, out

    # Confirm zero bank leaks: free memory reported before and after mbtest must be identical
    mem_lines = [ln.strip() for ln in out.splitlines() if ln.strip().startswith("Mem:")]
    assert len(mem_lines) >= 2, out
    assert mem_lines[0] == mem_lines[-1], f"Bank leak detected: before={mem_lines[0]!r}, after={mem_lines[-1]!r}"
