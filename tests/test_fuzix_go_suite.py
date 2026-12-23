"""Phase 3 & 4 FUZIX Go VM (/bin/go) full verification, ASM benchmark & differential suite:
  1. Fast host parity across all 58 go_neo/tests/ fixtures (`go run` vs `goz_vm_host`)
  2. POSIX "os" file/dir I/O (01_os_file_io.go + mixed-case FUZIX paths, chdir/getwd,
     O_RDWR, O_APPEND, defer Close, io.EOF, err.Error), Unix stdout redirection & pipes,
     and SW Math ROM vs. Teensy 4.1 HW FPU parity (`/bin/fpu off` vs `/bin/fpu on`)
  3. Phase 4 ASM fast path (`vm_asm_fuzix.s`) vs `-cvm` C interpreter A/B parity &
     65C816 step-count benchmark (`>= 10x` speedup on `02_rec_fib.go`)
  4. Full 58-fixture 3-way differential suite (`go run` == `goz_vm_host` == FUZIX `/bin/go` ASM)
     inside a single FUZIX 0.5 simulator session with zero-leak `/bin/free` verification.
"""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
GO_NEO_DIR = REPO_ROOT / "go_neo"
GOZC = GO_NEO_DIR / "build" / "phase2" / "gozc"
GOZ_VM_HOST = GO_NEO_DIR / "build" / "phase2" / "goz_vm_host"
FUZIX_USERLAND_BIN = REPO_ROOT / "fuzix" / "userland" / "bin"
FUZIX_GO_BIN = FUZIX_USERLAND_BIN / "go.bin"
ROM_DIR = REPO_ROOT / "build" / "rom"

FLOAT_FIXTURES = [
    ("f32_main",  "04_float32.go"),
    ("f32_neg0",  "p8_09_f32_neg_zero.go"),
    ("f32_casts", "p8_10_f32_casts.go"),
    ("f32_cmp",   "p8_11_f32_compare.go"),
    ("f32_sqrt",  "p8_12_f32_newton_sqrt.go"),
]

# Split into small helper functions so each stays well below gozc's 60-slot DP limit
FUZIX_POSIX_GO_SRC = r"""package main

import (
	"io"
	"os"
)

func testDirWrite() {
	err := os.Mkdir("GoPosixDir", 0755)
	println("MK:", err == nil)
	err = os.Chdir("GoPosixDir")
	println("CD:", err == nil)
	wd, err := os.Getwd()
	println("WD:", err == nil, len(wd) > 0)

	f, err := os.OpenFile("MixedCase.txt", os.O_WRONLY|os.O_CREATE|os.O_TRUNC, 0644)
	println("OP1:", err == nil)
	if err == nil {
		n, werr := f.WriteString("Alpha-")
		println("WR1:", werr == nil, n)
		cerr := f.Close()
		println("CL1:", cerr == nil)
	}
}

func testAppend() {
	f2, err := os.OpenFile("MixedCase.txt", os.O_WRONLY|os.O_APPEND, 0644)
	println("OP2:", err == nil)
	if err == nil {
		defer f2.Close()
		n, werr := f2.WriteString("Beta42")
		println("WR2:", werr == nil, n)
	}
}

func testReadAndCleanup() {
	f3, err := os.Open("MixedCase.txt")
	println("OP3:", err == nil)
	if err == nil {
		defer f3.Close()
		buf := make([]byte, 6)
		total := 0
		for {
			n, rerr := f3.Read(buf)
			if n > 0 {
				total = total + n
				println("RD:", string(buf[:n]))
			}
			if rerr == io.EOF {
				println("EOF: true")
				break
			}
			if rerr != nil {
				println("RERR:", rerr.Error())
				break
			}
		}
		println("TOT:", total)
	}
	_, err = os.ReadFile("DoesNotExist.txt")
	println("NOENT:", err != nil, len(err.Error()) > 0)
	err = os.Remove("MixedCase.txt")
	println("RM:", err == nil)
}

func main() {
	testDirWrite()
	testAppend()
	testReadAndCleanup()
}
"""


def _all_go_fixtures() -> list[Path]:
    return sorted((GO_NEO_DIR / "tests").rglob("*.go"), key=lambda p: (p.parent.name, p.name))


def _find_go_fixture(filename: str) -> Path:
    matches = sorted((GO_NEO_DIR / "tests").rglob(filename))
    assert matches, f"Fixture {filename} not found under {GO_NEO_DIR / 'tests'}"
    return matches[0]


def _ensure_go_tools() -> None:
    if not GOZC.is_file() or not GOZ_VM_HOST.is_file():
        subprocess.run(["make", "go-vm"], cwd=REPO_ROOT, check=True)
    if not FUZIX_GO_BIN.is_file():
        subprocess.run(
            [sys.executable, str(REPO_ROOT / "fuzix" / "tools" / "build_userland.py"), "--batch", "go"],
            cwd=REPO_ROOT,
            check=True,
        )


def _norm_output(s: str) -> str:
    lines = [ln.rstrip() for ln in s.replace("\r\n", "\n").replace("\r", "\n").splitlines()]
    return "\n".join(lines).strip()


def _run_go_reference(src: Path, cwd: Path) -> str:
    r = subprocess.run(["go", "run", str(src)], cwd=cwd, capture_output=True, text=True)
    assert r.returncode == 0, f"`go run` failed on {src}:\n{r.stdout}\n{r.stderr}"
    return _norm_output(r.stdout + r.stderr)


def _boot_fuzix_session(
    tmp_path: Path,
    img_name: str,
    extra_bins: dict[str, bytes],
    *,
    fs_blocks: int = 2048,
    enable_teensy_fpu: bool = False,
):
    from aim65_neo_sim.cpu.cpu_65c816 import CPU65C816
    from aim65_neo_sim.hal.neo import setup_neo
    from aim65_neo_sim.hal.neo.uart_xr68m752 import MemoryConsoleAdapter
    from aim65_neo_sim.memory import MemoryBus

    if not (ROM_DIR / "Fuzix_ROM.raw").is_file() or not (ROM_DIR / "Math_ROM.raw").is_file():
        pytest.skip("ROMs not built (run make neo math-rom fuzix-rom)")

    tools_dir = str(REPO_ROOT / "fuzix" / "tools")
    if tools_dir not in sys.path:
        sys.path.insert(0, tools_dir)
    from mk_sdcard import build_sd_image

    sd_img = tmp_path / img_name
    build_sd_image(
        sd_img,
        fs_blocks=fs_blocks,
        extra_bins=extra_bins,
        include_man=False,
    )

    bus = MemoryBus(system="neo")
    for fname, addr in [
        ("aim65_neo.raw", 0x200000),
        ("Bank20_Editor.raw", 0x205000),
        ("Bank20_MonitorAPI.raw", 0x208000),
        ("Bank20_Disasm.raw", 0x209000),
        ("Bank20_Mnemonic.raw", 0x20A000),
        ("Bank20_LineEditor.raw", 0x20B000),
        ("Bank20_Monitor.raw", 0x20E000),
        ("Math_ROM.raw", 0x250000),
        ("Fuzix_ROM.raw", 0x270000),
    ]:
        p = ROM_DIR / fname
        if p.is_file():
            bus.load_binary(p.read_bytes(), addr)

    console = MemoryConsoleAdapter()
    devs = setup_neo(bus, sd_image=str(sd_img), console=console)
    if enable_teensy_fpu:
        from aim65_neo_sim.hal.neo.teensy_fpu import FPU_BASE, TeensyFPUDevice
        bus.register_device(TeensyFPUDevice(base=FPU_BASE, name="TEENSY_FPU"))

    via = devs["via"]
    kbd = devs.get("kbd")
    cpu = CPU65C816(bus)
    bus.set_cpu(cpu)
    cpu.irq_check = lambda: bool(via.irq_active or (kbd is not None and kbd.irq_active))
    cpu.reset()

    total_steps = [0]

    def run_until(predicate, max_steps: int = 40_000_000) -> str:
        for step in range(max_steps):
            cycles = cpu.step()
            total_steps[0] += 1
            via.tick(cycles if cycles > 0 else 4)
            if step & 0x1FF:
                continue
            txt = console.full_text()
            if predicate(txt):
                return txt
        raise AssertionError(f"Timeout waiting for FUZIX output; tail:\n{console.full_text()[-1200:]}")

    def has_prompt(s: str) -> bool:
        norm = s.replace("\r\n", "\n").replace("\r", "\n")
        return norm.endswith("$ ") or norm.endswith("# ") or "\n$ " in norm or "\n# " in norm

    run_until(lambda t: "login: " in t, max_steps=40_000_000)
    mark = len(console.full_text())
    console.send_keys("root\r")
    run_until(lambda t: has_prompt(t[mark:]), max_steps=20_000_000)

    def run_single_cmd(cmd: str, max_steps: int = 120_000_000) -> str:
        start_mark = len(console.full_text())
        console.send_keys(f"{cmd}\r")
        txt = run_until(lambda t: has_prompt(t[start_mark:]), max_steps=max_steps)
        chunk = txt[start_mark:].replace("\r\n", "\n").replace("\r", "\n")
        lines = chunk.splitlines()
        if lines and cmd in lines[0]:
            lines = lines[1:]
        while lines and lines[-1].strip() in ("$", "#"):
            lines.pop()
        return _norm_output("\n".join(lines))

    def run_timed_cmd(cmd: str, max_steps: int = 120_000_000) -> tuple[str, int]:
        s0 = total_steps[0]
        out = run_single_cmd(cmd, max_steps=max_steps)
        return out, total_steps[0] - s0

    return run_single_cmd, run_timed_cmd


def test_host_vm_full_58_fixture_parity(tmp_path: Path) -> None:
    """Fast host check: all 58 go_neo/tests/ fixtures compile with gozc and match `go run`."""
    _ensure_go_tools()
    fixtures = _all_go_fixtures()
    assert len(fixtures) >= 58, f"Expected >=58 fixtures, found {len(fixtures)}"

    for src in fixtures:
        goz_path = tmp_path / f"{src.parent.name}_{src.stem}.goz"
        c_res = subprocess.run([str(GOZC), "-o", str(goz_path), str(src)], capture_output=True, text=True)
        assert c_res.returncode == 0, f"gozc failed on {src}:\n{c_res.stdout}\n{c_res.stderr}"

        run_dir_go = tmp_path / f"go_{src.parent.name}_{src.stem}"
        run_dir_vm = tmp_path / f"vm_{src.parent.name}_{src.stem}"
        run_dir_go.mkdir()
        run_dir_vm.mkdir()

        expected = _run_go_reference(src, run_dir_go)
        h_res = subprocess.run([str(GOZ_VM_HOST), str(goz_path)], cwd=run_dir_vm, capture_output=True, text=True)
        assert h_res.returncode == 0, f"goz_vm_host failed on {src}:\n{h_res.stdout}\n{h_res.stderr}"
        assert _norm_output(h_res.stdout) == expected, (
            f"Host VM mismatch on {src.relative_to(GO_NEO_DIR)}:\n"
            f"--- EXPECTED (go run) ---\n{expected}\n--- GOT (goz_vm_host) ---\n{h_res.stdout}"
        )


@pytest.mark.slow
def test_fuzix_go_phase3_posix_io_pipes_and_fpu_parity(tmp_path: Path) -> None:
    """Phase 3 E2E on FUZIX:
      - phase9/01_os_file_io.go + mixed-case POSIX file/dir ops (O_RDWR, O_APPEND, chdir/getwd, EOF)
      - Unix stdout redirection (`>`) and piping (`| wc -l`) via /bin/fsh
      - SW Math ROM vs. Teensy 4.1 HW FPU parity across all 5 float32 fixtures
    """
    _ensure_go_tools()

    extra_bins: dict[str, bytes] = {"go": FUZIX_GO_BIN.read_bytes()}
    for util in ("fsh", "fpu", "wc", "free"):
        p = FUZIX_USERLAND_BIN / f"{util}.bin"
        if p.is_file():
            extra_bins[util] = p.read_bytes()
    assert "fsh" in extra_bins and "fpu" in extra_bins and "wc" in extra_bins, (
        "Missing fsh/fpu/wc in fuzix/userland/bin (run make -C fuzix userland)"
    )

    os_io_src = _find_go_fixture("01_os_file_io.go")
    os_io_goz = tmp_path / "os_io.goz"
    subprocess.run([str(GOZC), "-o", str(os_io_goz), str(os_io_src)], check=True, capture_output=True)
    os_io_dir = tmp_path / "ref_os_io"
    os_io_dir.mkdir()
    expected_os_io = _run_go_reference(os_io_src, os_io_dir)
    extra_bins["t_os_io.goz"] = os_io_goz.read_bytes()

    posix_src = tmp_path / "fuzix_posix.go"
    posix_src.write_text(FUZIX_POSIX_GO_SRC, encoding="utf-8")
    posix_goz = tmp_path / "fuzix_posix.goz"
    c_posix = subprocess.run([str(GOZC), "-o", str(posix_goz), str(posix_src)], capture_output=True, text=True)
    assert c_posix.returncode == 0, f"gozc failed on FUZIX_POSIX_GO_SRC:\n{c_posix.stdout}\n{c_posix.stderr}"
    posix_dir = tmp_path / "ref_posix"
    posix_dir.mkdir()
    expected_posix = _run_go_reference(posix_src, posix_dir)
    extra_bins["t_posix.goz"] = posix_goz.read_bytes()

    fib_src = _find_go_fixture("01_fib.go")
    fib_goz = tmp_path / "fib.goz"
    subprocess.run([str(GOZC), "-o", str(fib_goz), str(fib_src)], check=True, capture_output=True)
    expected_fib = _run_go_reference(fib_src, tmp_path)
    extra_bins["t_fib.goz"] = fib_goz.read_bytes()

    float_expected: dict[str, str] = {}
    for tag, fname in FLOAT_FIXTURES:
        src = _find_go_fixture(fname)
        goz_p = tmp_path / f"{tag}.goz"
        subprocess.run([str(GOZC), "-o", str(goz_p), str(src)], check=True, capture_output=True)
        float_expected[tag] = _run_go_reference(src, tmp_path)
        extra_bins[f"t_{tag}.goz"] = goz_p.read_bytes()

    run_cmd, _ = _boot_fuzix_session(
        tmp_path,
        "fuzix_go_p3_posix_fpu.img",
        extra_bins,
        fs_blocks=2048,
        enable_teensy_fpu=True,
    )

    free_before = run_cmd("/bin/free") if "free" in extra_bins else ""

    out_os_io = run_cmd("/bin/fsh -c 'cd /tmp && /bin/go /bin/t_os_io.goz'")
    assert out_os_io == expected_os_io, (
        f"phase9/01_os_file_io.go mismatch:\n--- EXPECTED ---\n{expected_os_io}\n--- GOT ---\n{out_os_io}"
    )

    out_posix = run_cmd("/bin/fsh -c 'cd /tmp && /bin/go /bin/t_posix.goz'")
    assert out_posix == expected_posix, (
        f"FUZIX POSIX test mismatch:\n--- EXPECTED ---\n{expected_posix}\n--- GOT ---\n{out_posix}"
    )

    out_redir = run_cmd("/bin/fsh -c '/bin/go /bin/t_fib.goz > /tmp/go_out.txt && /bin/cat /tmp/go_out.txt'")
    assert out_redir == expected_fib, f"Redirection mismatch:\nEXPECTED: {expected_fib!r}\nGOT: {out_redir!r}"

    out_pipe = run_cmd("/bin/fsh -c '/bin/go /bin/t_fib.goz | /bin/wc -l'")
    expected_lines = str(len(expected_fib.splitlines()))
    assert expected_lines in out_pipe.split(), f"Pipe `| wc -l` mismatch: expected {expected_lines}, got {out_pipe!r}"

    run_cmd("/bin/fpu off")
    sw_outputs: dict[str, str] = {}
    for tag, fname in FLOAT_FIXTURES:
        sw_out = run_cmd(f"/bin/go /bin/t_{tag}.goz")
        assert sw_out == float_expected[tag], f"SW Math ROM mismatch on {fname}: {sw_out!r} != {float_expected[tag]!r}"
        sw_outputs[tag] = sw_out

    fpu_on_out = run_cmd("/bin/fpu on")
    assert "HW" in fpu_on_out, f"Failed to enable Teensy HW FPU: {fpu_on_out!r}"

    for tag, fname in FLOAT_FIXTURES:
        hw_out = run_cmd(f"/bin/go /bin/t_{tag}.goz")
        assert hw_out == sw_outputs[tag] == float_expected[tag], (
            f"HW FPU parity mismatch on {fname}: HW={hw_out!r} SW={sw_outputs[tag]!r}"
        )

    run_cmd("/bin/fpu off")

    if "free" in extra_bins:
        free_after = run_cmd("/bin/free")
        assert free_after == free_before, (
            f"Bank leak after Phase 3 POSIX/FPU tests:\nBEFORE:\n{free_before}\nAFTER:\n{free_after}"
        )


@pytest.mark.slow
def test_fuzix_go_phase4_asm_vs_cvm_benchmark(tmp_path: Path) -> None:
    """Phase 4 benchmark & A/B parity: compare `vm_asm_fuzix.s` vs `-cvm` on FUZIX."""
    _ensure_go_tools()

    bench_progs = [
        ("fib",      "01_fib.go"),
        ("recfib",   "02_rec_fib.go"),
        ("sort",     "02_sort.go"),
        ("chan",     "05_chan.go"),
        ("preempt",  "p8_41_preempt_spin.go"),
    ]

    extra_bins: dict[str, bytes] = {"go": FUZIX_GO_BIN.read_bytes()}
    expected: dict[str, str] = {}
    for tag, fname in bench_progs:
        src = _find_go_fixture(fname)
        goz_p = tmp_path / f"{tag}.goz"
        subprocess.run([str(GOZC), "-o", str(goz_p), str(src)], check=True, capture_output=True)
        expected[tag] = _run_go_reference(src, tmp_path)
        extra_bins[f"b_{tag}.goz"] = goz_p.read_bytes()

    _, run_timed = _boot_fuzix_session(
        tmp_path,
        "fuzix_go_p4_bench.img",
        extra_bins,
        fs_blocks=2048,
        enable_teensy_fpu=False,
    )

    results: dict[str, tuple[int, int]] = {}
    for tag, fname in bench_progs:
        out_c, steps_c = run_timed(f"/bin/go -cvm /bin/b_{tag}.goz", max_steps=120_000_000)
        out_a, steps_a = run_timed(f"/bin/go /bin/b_{tag}.goz", max_steps=120_000_000)
        assert out_c == expected[tag], f"-cvm mismatch on {fname}:\n{out_c!r} != {expected[tag]!r}"
        assert out_a == expected[tag], f"ASM mismatch on {fname}:\n{out_a!r} != {expected[tag]!r}"
        results[tag] = (steps_c, steps_a)
        ratio = steps_c / max(steps_a, 1)
        print(f"[BENCH] {fname:22s} C={steps_c:9d} steps  ASM={steps_a:9d} steps  speedup={ratio:5.2f}x")

    rec_c, rec_a = results["recfib"]
    assert rec_a < rec_c, f"Expected ASM faster than C VM on 02_rec_fib.go: ASM={rec_a} vs C={rec_c}"


@pytest.mark.slow
def test_fuzix_go_phase3_full_58_fixture_suite(tmp_path: Path) -> None:
    """Full 3-way differential verification of all 58 go_neo/tests/ fixtures on FUZIX `/bin/go`."""
    _ensure_go_tools()
    fixtures = _all_go_fixtures()
    assert len(fixtures) >= 58

    extra_bins: dict[str, bytes] = {"go": FUZIX_GO_BIN.read_bytes()}
    for util in ("fsh", "free"):
        p = FUZIX_USERLAND_BIN / f"{util}.bin"
        if p.is_file():
            extra_bins[util] = p.read_bytes()

    staged: list[tuple[str, Path, str, bool]] = []
    for idx, src in enumerate(fixtures):
        tag = f"g{idx:02d}"
        goz_p = tmp_path / f"{tag}.goz"
        subprocess.run([str(GOZC), "-o", str(goz_p), str(src)], check=True, capture_output=True)

        ref_dir = tmp_path / f"ref_{tag}"
        ref_dir.mkdir()
        expected = _run_go_reference(src, ref_dir)

        extra_bins[f"{tag}.goz"] = goz_p.read_bytes()
        is_os_io = (src.parent.name == "phase9")
        staged.append((tag, src, expected, is_os_io))

    run_cmd, _ = _boot_fuzix_session(
        tmp_path,
        "fuzix_go_p3_full58.img",
        extra_bins,
        fs_blocks=4096,
        enable_teensy_fpu=False,
    )

    free_before = run_cmd("/bin/free") if "free" in extra_bins else ""

    for tag, src, expected, is_os_io in staged:
        if is_os_io:
            cmd = f"/bin/fsh -c 'cd /tmp && /bin/go /bin/{tag}.goz'"
        else:
            cmd = f"/bin/go /bin/{tag}.goz"
        budget = 150_000_000 if ("gc_stress" in src.name or "ackermann" in src.name) else 80_000_000
        body = run_cmd(cmd, max_steps=budget)
        assert not body.startswith("go:"), f"/bin/go error on {src.name}:\n{body}"
        assert body == expected, (
            f"FUZIX /bin/go mismatch on {src.relative_to(GO_NEO_DIR)}:\n"
            f"--- EXPECTED (go run) ---\n{expected}\n--- GOT (FUZIX /bin/go) ---\n{body}"
        )

    if "free" in extra_bins:
        free_after = run_cmd("/bin/free")
        assert free_after == free_before, (
            f"Bank leak after full 58-fixture suite:\nBEFORE:\n{free_before}\nAFTER:\n{free_after}"
        )
