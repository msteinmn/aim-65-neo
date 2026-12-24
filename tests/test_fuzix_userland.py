"""Runtime verification suite for FUZIX large-model userland utilities on AIM-65 NEO."""
from __future__ import annotations

import shutil
import sys
from pathlib import Path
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

REPO_ROOT = Path(__file__).resolve().parents[1]
BIN_DIR = REPO_ROOT / "fuzix" / "userland" / "bin"
PREBUILT_FUZIX_SD = REPO_ROOT / "build" / "fuzix_sd.img"


def _prepare_userland_sd(tmp_path: Path) -> Path:
    sd_img = tmp_path / "userland_sd.img"
    if PREBUILT_FUZIX_SD.is_file():
        shutil.copy2(PREBUILT_FUZIX_SD, sd_img)
        return sd_img

    sys.path.insert(0, str((REPO_ROOT / "fuzix" / "tools").resolve()))
    from mk_sdcard import build_sd_image

    assert BIN_DIR.is_dir(), "Run `make fuzix` or `python3 fuzix/tools/build_userland.py --batch` first"
    extra = {p.stem: p.read_bytes() for p in sorted(BIN_DIR.glob("*.bin"))}
    assert "sh" in extra, "sh.bin missing from fuzix/userland/bin/"
    build_sd_image(sd_img, fs_blocks=8192, extra_bins=extra)
    return sd_img


def _run_userland_session(
    tmp_path: Path,
    cmds: list[str],
    max_steps: int = 40_000_000,
    stall_limit: int = 12_000_000,
) -> str:
    sd_img = _prepare_userland_sd(tmp_path)
    hex_path = _ensure_fuzix_hex()

    bus = MemoryBus(system="neo")
    console = MemoryConsoleAdapter()
    uart = XR68M752(base=0xA900, console=console, host_terminal=False)
    via = VIA6522(base=0xA800)
    sd = SDControllerCPLD(base=0xA0E0, image_path=str(sd_img))
    bus.register_device(uart)
    bus.register_device(via)
    bus.register_device(sd)
    _load_intel_hex(hex_path, bus)

    cpu = CPU65C816(bus)
    bus.set_cpu(cpu)
    cpu.irq_check = lambda: via.irq_active
    cpu.reset()
    cpu.pc = bus.ram[0xFFFC] | (bus.ram[0xFFFD] << 8)

    cpu_step = cpu.step
    via_tick = via.tick
    full_text = console.full_text
    send_keys = console.send_keys

    sent_bootdev = False
    sent_login = False
    cmd_idx = 0
    num_cmds = len(cmds)
    last_out_len = 0
    last_progress_step = 0

    for step in range(max_steps):
        cycles = cpu_step()
        via_tick(cycles if cycles > 0 else 4)
        if step & 0x3FF:
            continue
        out = full_text()
        cur_len = len(out)
        if cur_len != last_out_len:
            last_out_len = cur_len
            last_progress_step = step
        elif step - last_progress_step > stall_limit:
            pytest.fail(
                f"FUZIX userland stalled for {stall_limit} steps at cmd_idx={cmd_idx}/{num_cmds} "
                f"(PC=${cpu.pc:06X}). Recent console:\n{out[-600:]}"
            )

        if not sent_bootdev and "bootdev:" in out:
            send_keys("hda1\r")
            sent_bootdev = True
            last_progress_step = step
        elif sent_bootdev and not sent_login and "login: " in out:
            send_keys("root\r")
            sent_login = True
        elif sent_login and cmd_idx < num_cmds and out.count("# ") > cmd_idx:
            send_keys(cmds[cmd_idx] + "\r")
            cmd_idx += 1
            last_progress_step = step
        if cmd_idx >= num_cmds and out.count("# ") > num_cmds:
            break
        if cpu.halted:
            break

    return full_text()


@pytest.mark.slow
def test_userland_filesystem_utils(tmp_path: Path) -> None:
    """Verify ls, cat, cp, mv, ln, rm, mkdir, rmdir, chmod, touch, pwd, df, du, sync."""
    cmds = [
        "echo PATH_IS:$PATH",
        "mkdir /tmp/tdir",
        "cd /tmp/tdir && pwd",
        "echo hello_fs > a.txt",
        "cat a.txt",
        "cp a.txt b.txt && cat b.txt",
        "mv b.txt c.txt && ls",
        "ln c.txt d.txt && cat d.txt",
        "touch e.txt && chmod 600 e.txt && ls -l e.txt",
        "rm a.txt c.txt d.txt e.txt",
        "cd / && rmdir /tmp/tdir && echo RMDIR_OK",
        "df",
        "du /etc",
        "sync && echo FS_ALL_DONE",
    ]
    out = _run_userland_session(tmp_path, cmds)
    assert "PATH_IS:/bin:/usr/bin:." in out, out
    assert "/tmp/tdir" in out, out
    assert "hello_fs" in out, out
    assert "-rw-------" in out, out
    assert "RMDIR_OK" in out, out
    assert "cannot open /etc/mtab" not in out, out
    assert "/dev/hda1" in out, out
    assert "FS_ALL_DONE" in out, out


@pytest.mark.slow
def test_userland_text_filter_utils(tmp_path: Path) -> None:
    """Verify echo, wc, grep, sed, sort, uniq, tr."""
    cmds = [
        "echo beta > /tmp/f1",
        "echo alpha >> /tmp/f1",
        "echo alpha >> /tmp/f1",
        "echo gamma >> /tmp/f1",
        "wc -l /tmp/f1",
        "grep alp /tmp/f1",
        "sed s/beta/BETA/ /tmp/f1",
        "sort /tmp/f1 | uniq",
        "echo abc | tr '[a-z]' '[A-Z]'",
        "echo FILTER_DONE",
    ]
    out = _run_userland_session(tmp_path, cmds)
    assert "4 /tmp/f1" in out or "       4" in out, out
    assert "BETA" in out, out
    assert "ABC" in out, out
    assert "FILTER_DONE" in out, out


@pytest.mark.slow
def test_userland_pipe_and_slice_utils(tmp_path: Path) -> None:
    """Verify head, tail, tee, cut, cmp, od."""
    cmds = [
        "echo line1 > /tmp/f1",
        "echo line2 >> /tmp/f1",
        "echo line3 >> /tmp/f1",
        "head -2 /tmp/f1",
        "tail -n 1 /tmp/f1",
        "echo tee_val | tee /tmp/f2",
        "echo x:y:z | cut -d: -f2",
        "cp /tmp/f1 /tmp/f1c && cmp /tmp/f1 /tmp/f1c && echo CMP_OK",
        "echo AB | od -x",
        "echo SLICE_DONE",
    ]
    out = _run_userland_session(tmp_path, cmds)
    assert "line3" in out, out
    assert "tee_val" in out, out
    assert "\ny\n" in out or "\r\ny\r\n" in out or "\ny\r" in out, out
    assert "CMP_OK" in out, out
    assert "SLICE_DONE" in out, out


@pytest.mark.slow
def test_userland_shell_builtins_and_env(tmp_path: Path) -> None:
    """Verify eval, test, [, true, false, basename, dirname, uname, env, fsh."""
    cmds = [
        "eval echo EVAL_OK",
        "test -d /tmp && echo TEST_OK",
        "[ -f /README.txt ] && echo BRACKET_OK",
        "true && echo TRUE_OK",
        "false || echo FALSE_OK",
        "basename /etc/profile",
        "dirname /etc/profile",
        "uname -a",
        "env",
        "fsh -c '/bin/echo FSH_OK'",
        "echo SHELL_DONE",
    ]
    out = _run_userland_session(tmp_path, cmds)
    assert "EVAL_OK" in out, out
    assert "TEST_OK" in out, out
    assert "BRACKET_OK" in out, out
    assert "TRUE_OK" in out, out
    assert "FALSE_OK" in out, out
    assert "profile" in out, out
    assert "FUZIX" in out or "fuzix" in out.lower(), out
    assert "\nFSH_OK" in out, out
    assert "SHELL_DONE" in out, out


@pytest.mark.slow
def test_userland_process_and_timer_utils(tmp_path: Path) -> None:
    """Verify ps, kill, sleep, free, uptime, stty."""
    cmds = [
        "free",
        "uptime",
        "ps",
        "stty",
        "sleep 1 && echo SLEEP_OK",
        "sleep 5 &",
        "kill $! && echo KILL_OK",
        "echo PROC_DONE",
    ]
    out = _run_userland_session(tmp_path, cmds)
    assert "SLEEP_OK" in out, out
    assert "KILL_OK" in out, out
    assert "/dev/null: cannot open" not in out, out
    assert "ps: Unknown error" not in out, out
    assert ("-fsh" in out or "-sh" in out) and "PID" in out, out
    assert "PROC_DONE" in out, out


@pytest.mark.slow
def test_userland_archive_and_editor_utils(tmp_path: Path) -> None:
    """Verify ed, more, dd, tar."""
    cmds = [
        "echo abc_ed > /tmp/e",
        "echo s/abc/xyz/ > /tmp/ec",
        "echo w >> /tmp/ec",
        "echo q >> /tmp/ec",
        "ed /tmp/e < /tmp/ec",
        "cat /tmp/e",
        "echo MORE_OK | more",
        "dd if=/etc/motd of=/tmp/dd.out bs=16 count=2",
        "ls -l /tmp/dd.out",
        "tar -cf /tmp/a.tar /etc/motd",
        "tar -tf /tmp/a.tar",
        "echo ARCHIVE_DONE",
    ]
    out = _run_userland_session(tmp_path, cmds)
    assert "xyz_ed" in out, out
    assert "MORE_OK" in out, out
    assert "32" in out, out
    assert "etc/motd" in out, out
    assert "ARCHIVE_DONE" in out, out


@pytest.mark.slow
def test_userland_search_and_checksum_utils(tmp_path: Path) -> None:
    """Verify which, xargs, fgrep, tree, date, cal, id, whoami, seq, sum, cksum."""
    cmds = [
        "which sh",
        "echo /etc/profile | xargs fgrep PATH",
        "tree /etc",
        "date",
        "cal 12 2026",
        "id",
        "whoami",
        "seq 1 3",
        "sum /etc/motd",
        "cksum /etc/motd",
        "echo SEARCH_DONE",
    ]
    out = _run_userland_session(tmp_path, cmds)
    assert "/bin/sh" in out, out
    assert "PATH=/bin:/usr/bin:." in out, out
    assert "2026" in out, out
    assert "uid=0" in out and "root" in out, out
    assert "SEARCH_DONE" in out, out


@pytest.mark.slow
def test_userland_mount_and_fsck_utils(tmp_path: Path) -> None:
    """Verify mount, umount, fsck, fsck-fuzix."""
    cmds = [
        "mount",
        "umount /nonexistent; echo UMOUNT_RAN",
        "echo n | fsck -a /dev/hda1; echo FSCK_RAN",
        "echo MOUNT_DONE",
    ]
    out = _run_userland_session(tmp_path, cmds)
    assert "/dev/hda1" in out, out
    assert "UMOUNT_RAN" in out, out
    assert "FSCK_RAN" in out, out
    assert "MOUNT_DONE" in out, out
