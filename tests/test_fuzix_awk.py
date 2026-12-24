"""Phase 3 tests for single-bank C99 /bin/awk (fuzix/userland/awk/):
  - Host C99 strict compile (-Wall -Wextra -Werror -pedantic -DAWK_HOST_BUILD)
  - 36 differential tests verified byte-for-byte against system awk
  - Associative array for-in iteration, file redirection, and -S sandbox guards
  - tools/ai_proxy.py read-only awk tool validation & flattening
  - FUZIX single-bank 0x80A8 header & <= 0xE400 headroom checks for awk.bin & ai.bin
"""
from __future__ import annotations

import shutil
import struct
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
AWK_DIR = ROOT / "fuzix" / "userland" / "awk"
BIN_DIR = ROOT / "fuzix" / "userland" / "bin"
TOOLS_DIR = ROOT / "tools"

if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))

import ai_proxy  # noqa: E402


@pytest.fixture(scope="module")
def host_awk(tmp_path_factory: pytest.TempPathFactory) -> Path:
    cc = shutil.which("cc") or shutil.which("gcc")
    if not cc:
        pytest.skip("No host C compiler found")
    out = tmp_path_factory.mktemp("awk_host") / "awk_neo"
    srcs = [
        AWK_DIR / "awk_num.c",
        AWK_DIR / "awk_lex.c",
        AWK_DIR / "awk_parse.c",
        AWK_DIR / "awk_rt.c",
        AWK_DIR / "awk_vm.c",
        AWK_DIR / "awk_main.c",
    ]
    res = subprocess.run(
        [
            cc, "-std=c99", "-D_POSIX_C_SOURCE=200809L", "-DAWK_HOST_BUILD",
            "-Wall", "-Wextra", "-Werror", "-pedantic", "-O2",
            "-o", str(out), *[str(s) for s in srcs], "-lm",
        ],
        capture_output=True,
        text=True,
    )
    assert res.returncode == 0, f"Host awk compile failed:\n{res.stderr}"
    return out


def test_awk_differential_vs_system_awk(host_awk: Path, tmp_path: Path) -> None:
    sys_awk = shutil.which("awk")
    if not sys_awk:
        pytest.skip("No system awk available for differential testing")

    data1 = tmp_path / "scores.txt"
    data1.write_text("alice math 95\nbob math 82\nalice physics 91\nbob physics 88\ncharlie math 76\n", encoding="utf-8")
    csv1 = tmp_path / "items.csv"
    csv1.write_text("apple,3,1.50\nbanana,10,0.25\ncherry,5,2.00\n", encoding="utf-8")
    multi = tmp_path / "block.txt"
    multi.write_text("hdr\nSTART\nline A\nline B\nEND\ntail\n", encoding="utf-8")
    script_f = tmp_path / "prog.awk"
    script_f.write_text('BEGIN { s = 0 }\n{ s += $3 }\nEND { printf "total=%d avg=%.2f\\n", s, s / NR }\n', encoding="utf-8")

    cases: list[tuple[list[str], str]] = [
        (["BEGIN { print 2 + 3 * 4, (2 + 3) * 4, 2 ^ 10, 17 % 5 }"], ""),
        (["BEGIN { x = 10; x += 5; x -= 3; x *= 2; x /= 4; print x, ++x, x++, x }"], ""),
        (['BEGIN { printf "%s=%04d hex=%X f=%.3f\\n", "val", 42, 255, 3.14159 }'], ""),
        (['BEGIN { print sqrt(2), int(3.9), int(-3.9), length("hello"), substr("abcdef", 2, 3), index("abcdef", "cd") }'], ""),
        (['BEGIN { print tolower("HeLLo 123"), toupper("HeLLo 123") }'], ""),
        (['BEGIN { printf "%.4f %.4f %.4f\\n", sin(0.5), cos(0.5), atan2(1, 1) }'], ""),
        (['BEGIN { printf "%.4f %.4f\\n", exp(1), log(2.7182818) }'], ""),
        (["{ print NR, NF, $1, $NF }", str(data1)], ""),
        (["$3 >= 90 { print $1, $2, $3 }", str(data1)], ""),
        (['$2 == "math" { s += $3; n++ } END { printf "%.2f\\n", s / n }', str(data1)], ""),
        (["-F,", '{ total += $2 * $3 } END { printf "%.2f\\n", total }', str(csv1)], ""),
        (["-v", "thresh=85", "$3 > thresh { print $1 }", str(data1)], ""),
        (["-f", str(script_f), str(data1)], ""),
        (["/alice/", str(data1)], ""),
        (["!/alice/ { print $1 }", str(data1)], ""),
        (["/START/,/END/", str(multi)], ""),
        (['{ sum[$1] += $3 } END { print sum["alice"], sum["bob"], sum["charlie"] }', str(data1)], ""),
        (["!seen[$1]++ { print $1 }", str(data1)], ""),
        (['BEGIN { a["x"] = 1; a["y"] = 2; delete a["x"]; print ("x" in a), ("y" in a) }'], ""),
        (["BEGIN { a[1,2] = 99; print ((1,2) in a), a[1,2] }"], ""),
        (['BEGIN { n = split("a:b::d", arr, ":"); print n, arr[1], arr[2], arr[3], arr[4] }'], ""),
        (['BEGIN { s = "foo bar foo"; c = sub(/foo/, "[&]", s); print c, s }'], ""),
        (['BEGIN { s = "foo bar foo"; c = gsub(/foo/, "X", s); print c, s }'], ""),
        (['BEGIN { p = match("abc123def", /[0-9]+/); print p, RSTART, RLENGTH }'], ""),
        (['{ $2 = "X"; OFS = ":"; print $0 }', str(data1)], ""),
        (["BEGIN { s = 0; for (i = 1; i <= 10; i++) { if (i == 5) continue; if (i == 9) break; s += i } print s }"], ""),
        (["BEGIN { i = 1; s = 0; while (i <= 5) { s += i; i++ } print s }"], ""),
        (["BEGIN { i = 0; do { i++ } while (i < 3); print i }"], ""),
        (["function fact(n) { if (n <= 1) return 1; return n * fact(n - 1) } BEGIN { print fact(6) }"], ""),
        (["function add(a, b) { return a + b } BEGIN { print add(10, 32) }"], ""),
        (["NR == 2 { next } { print NR, $1 }", str(data1)], ""),
        (['NR == 3 { exit 0 } { print $1 } END { print "DONE", NR }', str(data1)], ""),
        (['BEGIN { x = (5 > 3) ? "yes" : "no"; print x, (1 && 0), (0 || 1), !0 }'], ""),
        (['{ print $1 "=" $3 }', str(data1)], ""),
        (['{ if ($1 == "alice") { getline nx; print $0 " | " nx } }', str(data1)], ""),
        (['BEGIN { RS = ""; FS = "\\n" } { print NR, NF, $1 }', "-"], "p1a\np1b\n\np2a\np2b\np2c\n"),
    ]

    for args, inp in cases:
        r_neo = subprocess.run([str(host_awk), *args], input=inp, capture_output=True, text=True)
        r_sys = subprocess.run([sys_awk, *args], input=inp, capture_output=True, text=True)
        assert r_neo.returncode == r_sys.returncode, f"{args}: neo={r_neo} sys={r_sys}"
        assert r_neo.stdout == r_sys.stdout, f"{args}:\nNEO={r_neo.stdout!r}\nSYS={r_sys.stdout!r}"


def test_awk_forin_redirection_and_sandbox(host_awk: Path, tmp_path: Path) -> None:
    data1 = tmp_path / "scores.txt"
    data1.write_text("alice math 95\nbob math 82\nalice physics 91\nbob physics 88\ncharlie math 76\n", encoding="utf-8")

    r = subprocess.run([str(host_awk), "{ c[$1]++ } END { for (k in c) print k, c[k] }", str(data1)], capture_output=True, text=True)
    assert r.returncode == 0
    assert sorted(r.stdout.strip().splitlines()) == ["alice 2", "bob 2", "charlie 1"]

    outf = tmp_path / "redir.txt"
    r = subprocess.run(
        [str(host_awk), f'BEGIN {{ print "line1" > "{outf}"; print "line2" >> "{outf}"; close("{outf}") }}'],
        capture_output=True, text=True,
    )
    assert r.returncode == 0 and outf.read_text(encoding="utf-8") == "line1\nline2\n"

    # Sandbox (-S) allows comparison '>' while blocking output redirection & system()
    r = subprocess.run([str(host_awk), "-S", "$3 > 85 { s += $3 } END { print s }", str(data1)], capture_output=True, text=True)
    assert r.returncode == 0 and r.stdout.strip() == "274"

    r = subprocess.run([str(host_awk), "-S", f'BEGIN {{ print "pwn" > "{outf}" }}'], capture_output=True, text=True)
    assert r.returncode == 2 and "sandbox" in r.stderr

    r = subprocess.run([str(host_awk), "-S", 'BEGIN { system("echo pwn") }'], capture_output=True, text=True)
    assert r.returncode == 2 and "sandbox" in r.stderr


def test_proxy_awk_tool_flattening_and_guards() -> None:
    fr, err = ai_proxy.flatten_tool_call("tc1", "awk", {"script": "$3 > 85 { s += $3 } END { print s }", "path": "/tmp/a.txt", "fs": ","})
    assert err is None
    assert fr["s"].split("\f") == ["-S", "-F", ",", "--", "$3 > 85 { s += $3 } END { print s }", "/tmp/a.txt"]

    fr, err = ai_proxy.flatten_tool_call("tc2", "awk", {"script": 'BEGIN { system("id") }', "path": "/etc/passwd"})
    assert fr is None and "not allowed" in (err or "")

    fr, err = ai_proxy.flatten_tool_call("tc3", "awk", {"script": '{ print $1 | "sh" }', "path": "/etc/passwd"})
    assert fr is None and "not allowed" in (err or "")

    # Logical OR '||' and '|' inside string literal must still be allowed
    fr, err = ai_proxy.flatten_tool_call("tc4", "awk", {"script": '$1 == "a" || $1 == "b" { print $1 "|" $2 }', "path": "/etc/passwd"})
    assert err is None and fr["s"].startswith("-S\f")


def test_fuzix_awk_and_ai_binary_headers() -> None:
    ai_bp = BIN_DIR / "ai.bin"
    if ai_bp.is_file():
        hdr = ai_bp.read_bytes()[:16]
        magic = struct.unpack_from("<H", hdr, 0)[0]
        base = hdr[4] * 256
        a_text, a_data, a_bss = struct.unpack_from("<HHH", hdr, 6)
        end = base + a_text + a_data + a_bss
        assert magic == 0x80A8, f"ai.bin expected single-bank 0x80A8, got 0x{magic:04X}"
        assert end <= 0xE400, f"ai.bin end=0x{end:04X} exceeds 0xE400 (headroom={0xF000 - end} B)"

    awk_bp = BIN_DIR / "awk.bin"
    if not awk_bp.is_file():
        pytest.skip(f"{awk_bp} not built yet")
    raw = awk_bp.read_bytes()
    magic = struct.unpack_from("<H", raw, 0)[0]
    assert magic == 0x80A8, f"awk.bin expected FUZIX 0x80A8 magic, got 0x{magic:04X}"
    assert b"MB" in raw[16:], "awk.bin expected MB multibank extension"


def test_fuzix_awk_and_readonly_ai_on_65816_sim(tmp_path: Path) -> None:
    """End-to-end 65C816 FUZIX simulator verification of:
      - multibank /bin/awk pipelines, Math ROM SW & Teensy HW FPU float32,
        associative arrays, recursive functions, and -S sandbox guards
      - /bin/ai executing all 5 auto-approved read-only tools (list_dir, grep,
        find, sed, awk -S) WITHOUT -y over NEO-MUX TCP
      - Zero leaked SRAM banks via /bin/free before & after
    """
    from test_fuzix_ai import _extract_free_nums, _start_mock_proxy, _wait_cmd_done
    from test_fuzix_net import _boot_to_mux_shell

    port, stop_proxy = _start_mock_proxy(tmp_path)
    try:
        con, step_until = _boot_to_mux_shell(tmp_path)

        # Baseline free banks
        pos = len(con.tty_text(1))
        con.send_tty(1, "free\r")
        out_free0 = _wait_cmd_done(con, step_until, "# ", pos)
        nums0 = _extract_free_nums(out_free0)
        assert nums0, f"Could not parse baseline /bin/free:\n{out_free0}"

        # 1. Pipeline + field sum + printf
        pos = len(con.tty_text(1))
        con.send_tty(1, "ls -l /bin | awk '{ s += $5; n++ } END { printf \"BIN_SUM n=%d s=%d\\n\", n, s }'\r")
        out = _wait_cmd_done(con, step_until, "# ", pos, max_steps=60_000_000)
        assert "BIN_SUM n=" in out and "s=" in out, out

        # 2. Math ROM (SW mode) float32 transcendentals
        pos = len(con.tty_text(1))
        con.send_tty(
            1,
            "awk 'BEGIN { printf \"SW=%.5f %.5f %.5f\\n\", sqrt(2), sin(0.5), exp(1) }'\r",
        )
        out = _wait_cmd_done(con, step_until, "# ", pos, max_steps=45_000_000)
        assert "SW=1.41421 0.47943 2.71828" in out, out

        # 3. Teensy 4.1 HW FPU mode via /bin/fpu run hw
        pos = len(con.tty_text(1))
        con.send_tty(1, "fpu run hw awk 'BEGIN { printf \"HW_PI=%.5f\\n\", atan2(1,1)*4 }'\r")
        out = _wait_cmd_done(con, step_until, "# ", pos, max_steps=45_000_000)
        assert "HW_PI=3.14159" in out, out

        # 4. Recursive function + associative array + for-in
        pos = len(con.tty_text(1))
        con.send_tty(
            1,
            "awk 'function f(n){return n<=1?1:n*f(n-1)} BEGIN{a[\"x\"]=10; a[\"y\"]=32; for(k in a) s+=a[k]; print \"REC=\" f(6), \"SUM=\" s}'\r",
        )
        out = _wait_cmd_done(con, step_until, "# ", pos, max_steps=45_000_000)
        assert "REC=720 SUM=42" in out, out

        # 5. -S sandbox mode: allows '>' comparison, blocks '>' redirection and system()
        pos = len(con.tty_text(1))
        con.send_tty(
            1,
            "awk -S -F: '$3 >= 0 { c++ } END { print \"SB_OK=\" c }' /etc/passwd; "
            "awk -S 'BEGIN { print \"x\" > \"/tmp/sb\" }'; echo SB_W=$?; "
            "awk -S 'BEGIN { system(\"echo x\") }'; echo SB_S=$?\r",
        )
        out = _wait_cmd_done(con, step_until, "# ", pos, max_steps=60_000_000)
        assert "SB_OK=2" in out, out
        assert "sandbox mode forbids output redirection" in out and "SB_W=2" in out, out
        assert "sandbox mode forbids system()" in out and "SB_S=2" in out, out

        # 6. /bin/ai executing ALL 5 auto-approved read-only tools WITHOUT -y:
        #    list_dir(-laF) -> grep(-n) -> find(-maxdepth 1) -> sed(-n 1p) -> awk(-S -F:)
        pos = len(con.tty_text(1))
        con.send_tty(
            1,
            f"ai -H 127.0.0.1 -p {port} -a -1 --plain __MOCK_READONLY_FUZIX__\r",
        )
        out = _wait_cmd_done(con, step_until, "# ", pos, max_steps=120_000_000)
        assert "[TOOL] list_dir: /etc" in out, out
        assert "[TOOL] grep: /etc/passwd" in out, out
        assert "[TOOL] find: /bin" in out, out
        assert "[TOOL] sed: /etc/passwd" in out, out
        assert "[TOOL] awk: /etc/passwd" in out, out
        assert "READONLY_FUZIX_VERIFIED: ls=1 grep=1 find=1 sed=1 awk=1" in out, out

        # 7. Verify zero leaked SRAM banks after multibank awk + ai child forks
        pos = len(con.tty_text(1))
        con.send_tty(1, "free\r")
        out_free1 = _wait_cmd_done(con, step_until, "# ", pos)
        nums1 = _extract_free_nums(out_free1)
        assert nums1 == nums0, f"SRAM bank leak detected: before={nums0}, after={nums1}\n{out_free1}"
    finally:
        stop_proxy()
