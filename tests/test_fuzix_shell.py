"""Regression tests for FUZIX interactive shell (fsh, BS/DEL, TAB, wildcards, su/sudo/exit)."""
from __future__ import annotations

from pathlib import Path
import sys
import pytest

TESTS_DIR = Path(__file__).resolve().parent
if str(TESTS_DIR) not in sys.path:
    sys.path.insert(0, str(TESTS_DIR))

from test_fuzix_net import _boot_to_mux_shell  # noqa: E402

REPO_ROOT = TESTS_DIR.parent
FUZIX_ROM = REPO_ROOT / "build" / "rom" / "Fuzix_ROM.raw"
FUZIX_SD = REPO_ROOT / "build" / "fuzix_sd.img"


@pytest.mark.skipif(
    not FUZIX_ROM.is_file() or not FUZIX_SD.is_file(),
    reason="Requires build/rom/Fuzix_ROM.raw and build/fuzix_sd.img",
)
def test_fuzix_shell_fsh_tab_wildcards_su_sudo_exit(tmp_path: Path) -> None:
    con, step_until = _boot_to_mux_shell(tmp_path)

    def run_cmd(cmd: str, marker: str, max_steps: int = 20_000_000) -> str:
        s0 = len(con.tty_text(1))
        con.send_tty(1, f'{cmd}; echo {marker[:2]}""{marker[2:]}\r')
        ok = step_until(lambda: marker in con.tty_text(1)[s0:], max_steps=max_steps)
        out = con.tty_text(1)[s0:]
        assert ok, f"Timed out waiting for {marker} after `{cmd}`.\nOutput:\n{out}"
        return out

    # 1. Default login shell is /bin/fsh and root lands in /root
    out = run_cmd("echo SHELL=$SHELL PWD=`pwd`", "M1_DONE")
    assert "SHELL=/bin/fsh" in out, out
    assert "PWD=/root" in out, out

    # 2. Both DEL (0x7F) and BS (0x08) erase characters cleanly
    s0 = len(con.tty_text(1))
    con.send_tty(1, 'echo fooX\x7fY\x08Z; echo M2""_DONE\r')
    assert step_until(lambda: "M2_DONE" in con.tty_text(1)[s0:], max_steps=15_000_000)
    out = con.tty_text(1)[s0:]
    assert "fooZ" in out and "fooXY" not in out, out

    # 3. TAB completion: unique /bin command (`httpg<TAB>` -> `httpget `)
    s0 = len(con.tty_text(1))
    con.send_tty(1, "httpg\t")
    assert step_until(lambda: "httpget " in con.tty_text(1)[s0:], max_steps=15_000_000), con.tty_text(1)[s0:]
    run_cmd("\x15echo CLR1", "M3_DONE")

    # 4. Double-TAB listing in /bin (`h<TAB><TAB>`)
    s0 = len(con.tty_text(1))
    con.send_tty(1, "h\t\t")
    assert step_until(
        lambda: "httpget" in con.tty_text(1)[s0:] and "head" in con.tty_text(1)[s0:],
        max_steps=15_000_000,
    ), con.tty_text(1)[s0:]
    run_cmd("\x15echo CLR2", "M4_DONE")

    # 5. Wildcards in both absolute path (/bin/h*) and current directory (cd /etc; echo *)
    out = run_cmd("echo /bin/h*", "M5A_DONE")
    assert "/bin/head" in out and "/bin/httpget" in out, out
    out = run_cmd("cd /etc; echo *", "M5B_DONE")
    assert "passwd" in out and "inittab" in out, out

    # 6. Passwordless `su neo` -> `sudo id` -> interactive `exit` back to root
    s0 = len(con.tty_text(1))
    con.send_tty(1, "su neo\r")
    assert step_until(lambda: "$ " in con.tty_text(1)[s0:], max_steps=20_000_000), con.tty_text(1)[s0:]

    out = run_cmd("echo U=$USER H=$HOME P=$PATH; ls -l /bin/id; sudo /bin/id", "M6_DONE")
    assert "U=neo" in out and "H=/home/neo" in out, out
    assert "uid=0" in out, out

    s0 = len(con.tty_text(1))
    con.send_tty(1, "exit\r")
    assert step_until(lambda: "# " in con.tty_text(1)[s0:], max_steps=15_000_000), con.tty_text(1)[s0:]

    out = run_cmd("id", "M7_DONE")
    assert "uid=0" in out, out
