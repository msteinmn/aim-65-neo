import os
import pytest
from aim65_neo_sim.testing.harness import AIM65TestHarness
from tests.test_python_machine_m0 import RawReplSession

ROM_DIR = os.path.join(os.path.dirname(__file__), "..", "build", "rom")
SD_IMAGE = os.path.join(os.path.dirname(__file__), "..", "build", "os_sd.img")


@pytest.fixture(scope="module")
def python_repl():
    h = AIM65TestHarness.from_rom_dir(ROM_DIR, sd_image=SD_IMAGE)
    h.boot()
    h.send(">")
    h.expect("SD>", max_steps=5_000_000)
    h.send("PYTHON\r")
    h.expect(">>>", max_steps=20_000_000)
    sess = RawReplSession(h)
    sess.enter_raw_repl()
    yield sess


def test_neo_info_constants_and_sd_flags(python_repl: RawReplSession) -> None:
    code = """
import neo

si = neo.sys_info()
print("SYS:", si["ram_banks"], hex(si["rom_rev"]))

mi = neo.mem_info()
print("MEM:", mi["heap_banks"], mi["code_bank"], mi["sd_dos_bank"],
      mi["heap_total"] > 0, mi["heap_free"] > 0, mi["heap_alloc"] > 0)

print("CONST:", hex(neo.CONFIG_REG_1), hex(neo.CONFIG_REG_2),
      hex(neo.CPLD_SHADOW), hex(neo.CFG1_SHADOW), hex(neo.IRQV4_FAR),
      neo.FLASH_WR, neo.STEP_NMI, neo.BRK_TRAP, neo.SLOW_MODE)

print("SD:", neo.sd_present(), neo.sd_media_changed())
"""
    stdout, stderr = python_repl.exec_raw(code)
    assert stderr == "", f"Unexpected stderr: {stderr}"
    assert "SYS: 32 0xb01" in stdout
    assert "MEM: (16, 29) 2 31 True True True" in stdout
    assert "CONST: 0xa000 0xa040 0xa482 0xa483 0xa4ea 1 2 4 8" in stdout
    assert "SD: True False" in stdout


def test_neo_cpld_shadow_and_freq_integration(python_repl: RawReplSession) -> None:
    code = """
import neo, machine

orig = neo.config2()
print("ORIG_SLOW:", neo.slow_mode(), "FREQ:", machine.freq())

# Toggle slow_mode and verify machine.freq() reflects 1 Hz
neo.slow_mode(True)
print("SLOW_ON:", neo.slow_mode(), "FREQ1:", machine.freq(),
      "BIT:", bool(neo.config2() & neo.SLOW_MODE))
neo.slow_mode(False)
print("SLOW_OFF:", neo.slow_mode(), "FREQ4M:", machine.freq())

# Toggle brk_trap without disturbing other bits
neo.brk_trap(True)
print("BRK_ON:", neo.brk_trap(), bool(neo.config2() & neo.BRK_TRAP))
neo.brk_trap(False)
print("BRK_OFF:", neo.brk_trap(), neo.config2() == orig)

# Exit code validation
try:
    neo.exit(300)
    print("EXIT_ERR: NONE")
except ValueError as e:
    print("EXIT_ERR:", e)
"""
    stdout, stderr = python_repl.exec_raw(code)
    assert stderr == "", f"Unexpected stderr: {stderr}"
    assert "ORIG_SLOW: False FREQ: 4000000" in stdout
    assert "SLOW_ON: True FREQ1: 1 BIT: True" in stdout
    assert "SLOW_OFF: False FREQ4M: 4000000" in stdout
    assert "BRK_ON: True True" in stdout
    assert "BRK_OFF: False True" in stdout
    assert "EXIT_ERR: exit code must be 0..255" in stdout


def test_neo_exit_returns_to_sddos() -> None:
    h = AIM65TestHarness.from_rom_dir(ROM_DIR, sd_image=SD_IMAGE)
    h.boot()
    h.send(">")
    h.expect("SD>", max_steps=5_000_000)
    h.send("PYTHON\r")
    h.expect(">>>", max_steps=20_000_000)

    h.send("import neo; neo.exit(0)\r")
    out = h.expect("SD>", max_steps=2_000_000)
    assert "SD>" in out


def test_neo_monitor_returns_to_monitor_prompt() -> None:
    h = AIM65TestHarness.from_rom_dir(ROM_DIR, sd_image=SD_IMAGE)
    h.boot()
    h.send(">")
    h.expect("SD>", max_steps=5_000_000)
    h.send("PYTHON\r")
    h.expect(">>>", max_steps=20_000_000)

    h.send("import neo; neo.monitor()\r")
    out = h.expect("\r\n<", max_steps=2_000_000)
    assert "Traceback" not in out
