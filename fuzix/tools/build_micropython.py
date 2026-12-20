#!/usr/bin/env python3
"""Build MicroPython v1.29.0 as a multi-bank FUZIX 0x80A8 executable (/bin/python)."""
from __future__ import annotations
import concurrent.futures
import os
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
FUZIX_ROOT = REPO_ROOT / "fuzix"
PY_ROOT = REPO_ROOT / "Python"
MPTOP = PY_ROOT / "micropython"
PORT_SDDOS = PY_ROOT / "port"
PORT_FUZIX = PY_ROOT / "port-fuzix"
BUILD = FUZIX_ROOT / "build" / "micropython"
GENHDR = BUILD / "genhdr"

LIBC_DIR = FUZIX_ROOT / "build" / "libc"
LIBC_INC = LIBC_DIR / "include"
UPSTREAM_LIB_INC = FUZIX_ROOT / "upstream" / "fuzix-65816" / "Library" / "include"

sys.path.insert(0, str(FUZIX_ROOT / "tools"))
import build_userland as bu  # noqa: E402

PY_SRC_NAMES = [
    "mpstate.c", "nlr.c", "malloc.c", "gc.c", "pystack.c", "qstr.c", "vstr.c",
    "mpprint.c", "unicode.c", "mpz.c", "reader.c", "lexer.c", "parse.c", "scope.c", "compile.c",
    "emitcommon.c", "emitbc.c", "asmbase.c", "emitndebug.c", "formatfloat.c",
    "parsenumbase.c", "parsenum.c", "emitglue.c", "persistentcode.c", "runtime.c",
    "runtime_utils.c", "scheduler.c", "nativeglue.c", "pairheap.c", "ringbuf.c",
    "cstack.c", "stackctrl.c", "argcheck.c", "warning.c", "profile.c", "map.c", "obj.c",
    "objarray.c", "objattrtuple.c", "objbool.c", "objboundmeth.c", "objcell.c",
    "objclosure.c", "objcode.c", "objcomplex.c", "objdeque.c", "objdict.c",
    "objenumerate.c", "objexcept.c", "objfilter.c", "objfloat.c", "objfun.c",
    "objgenerator.c", "objgetitemiter.c", "objint.c", "objint_longlong.c",
    "objint_mpz.c", "objlist.c", "objmap.c", "objmodule.c", "objobject.c",
    "objpolyiter.c", "objproperty.c", "objnone.c", "objnamedtuple.c", "objrange.c",
    "objreversed.c", "objringio.c", "objset.c", "objsingleton.c", "objslice.c",
    "objstr.c", "objstrunicode.c", "objstringio.c", "objtemplate.c", "objtuple.c",
    "objtype.c", "objzip.c", "opmethods.c", "sequence.c", "stream.c", "binary.c",
    "builtinimport.c", "builtinevex.c", "builtinhelp.c", "modarray.c", "modbuiltins.c",
    "modcollections.c", "modgc.c", "modio.c", "modmath.c", "modcmath.c",
    "modmicropython.c", "modstring.c", "modstruct.c", "modsys.c", "moderrno.c",
    "modthread.c", "modweakref.c", "vm.c", "bc.c", "showbc.c", "repl.c", "smallint.c",
    "frozenmod.c",
]

SHARED_SRC_NAMES = [
    "readline/readline.c",
    "runtime/pyexec.c",
    "runtime/stdout_helpers.c",
    "runtime/interrupt_char.c",
    "runtime/sys_stdio_mphal.c",
]

EXTMOD_SRC_NAMES = [
    "modtime.c",
    "modmachine.c",
    "machine_mem.c",
    "machine_signal.c",
    "virtpin.c",
]

DRIVERS_SRC_NAMES = [
    "bus/softspi.c",
]

PORT_FUZIX_SRCS = [
    "main.c",
    "mphalport.c",
    "file_fuzix.c",
    "modos_fuzix.c",
    "modneo_fuzix.c",
    "machine_pin_fuzix.c",
    "modsocket_fuzix.c",
]

PORT_SHARED_SRCS = [
    "gccollect.c",
    "nlr_65816_c.c",
    "machine_spi_neo.c",
]


def ensure_micropython_tree() -> None:
    if not (MPTOP / ".patched").is_file():
        subprocess.run(["make", "-C", str(PY_ROOT), "deps"], check=True)


def generate_headers() -> None:
    GENHDR.mkdir(parents=True, exist_ok=True)
    py = sys.executable

    mpver = GENHDR / "mpversion.h"
    subprocess.run([py, str(MPTOP / "py" / "makeversionhdr.py"), str(mpver)], check=True)

    src_qstr = (
        [MPTOP / "py" / s for s in PY_SRC_NAMES if not s.startswith("nlr")]
        + [MPTOP / "shared" / "readline" / "readline.c", MPTOP / "shared" / "runtime" / "pyexec.c"]
        + [MPTOP / "extmod" / s for s in EXTMOD_SRC_NAMES]
        + [MPTOP / "drivers" / s for s in DRIVERS_SRC_NAMES]
        + [PORT_FUZIX / s for s in PORT_FUZIX_SRCS]
        + [PORT_SDDOS / s for s in PORT_SHARED_SRCS]
    )

    qstr_i_last = GENHDR / "qstr.i.last"
    if qstr_i_last.exists():
        qstr_i_last.unlink()

    subprocess.run(
        [
            py, str(MPTOP / "py" / "makeqstrdefs.py"), "pp", "cc", "-E",
            "output", str(qstr_i_last),
            "cflags",
            f"-I{PORT_FUZIX}", f"-I{MPTOP}", f"-I{BUILD}",
            "-DNO_QSTR", "-DMICROPY_PREVIEW_VERSION_2=0",
            "cxxflags",
            "sources", *[str(p) for p in src_qstr],
            "dependencies", str(PORT_FUZIX / "mpconfigport.h"),
            "changed_sources", *[str(p) for p in src_qstr],
        ],
        check=True,
    )

    for kind, out_name in [
        ("qstr", "qstrdefs.collected.h"),
        ("module", "moduledefs.collected"),
        ("root_pointer", "root_pointers.collected"),
    ]:
        split_dir = GENHDR / kind
        subprocess.run([py, str(MPTOP / "py" / "makeqstrdefs.py"), "split", kind, str(qstr_i_last), str(split_dir), "_"], check=True)
        subprocess.run([py, str(MPTOP / "py" / "makeqstrdefs.py"), "cat", kind, "_", str(split_dir), str(GENHDR / out_name)], check=True)

    # Generate qstrdefs.generated.h
    cat_txt = (
        (MPTOP / "py" / "qstrdefs.h").read_text(encoding="utf-8") + "\n"
        + (PORT_FUZIX / "qstrdefsport.h").read_text(encoding="utf-8") + "\n"
        + (GENHDR / "qstrdefs.collected.h").read_text(encoding="utf-8") + "\n"
    )
    quoted = "\n".join(
        f'"{ln}"' if ln.startswith("Q(") else ln
        for ln in cat_txt.splitlines()
    ) + "\n"
    pp = subprocess.run(
        ["cc", "-E", f"-I{PORT_FUZIX}", f"-I{MPTOP}", f"-I{BUILD}", "-DNO_QSTR", "-DMICROPY_PREVIEW_VERSION_2=0", "-"],
        input=quoted, capture_output=True, text=True, check=True,
    ).stdout
    unquoted = "\n".join(
        ln[1:-1] if (ln.startswith('"Q(') and ln.endswith('"')) else ln
        for ln in pp.splitlines()
    ) + "\n"
    pre_h = GENHDR / "qstrdefs.preprocessed.h"
    pre_h.write_text(unquoted, encoding="utf-8")

    qgen = subprocess.run(
        [py, str(MPTOP / "py" / "makeqstrdata.py"), str(pre_h)],
        capture_output=True, text=True, check=True,
    ).stdout
    (GENHDR / "qstrdefs.generated.h").write_text(qgen, encoding="utf-8")

    mgen = subprocess.run(
        [py, str(MPTOP / "py" / "makemoduledefs.py"), str(GENHDR / "moduledefs.collected")],
        capture_output=True, text=True, check=True,
    ).stdout
    (GENHDR / "moduledefs.h").write_text(mgen, encoding="utf-8")

    rgen = subprocess.run(
        [py, str(MPTOP / "py" / "make_root_pointers.py"), str(GENHDR / "root_pointers.collected")],
        capture_output=True, text=True, check=True,
    ).stdout
    (GENHDR / "root_pointers.h").write_text(rgen, encoding="utf-8")


def compile_unit(task: tuple[Path, Path, list[str]]) -> tuple[str, bool, str]:
    src, obj, extra_flags = task
    obj.parent.mkdir(parents=True, exist_ok=True)
    cfg_mtime = max(
        (PORT_FUZIX / "mpconfigport.h").stat().st_mtime,
        (PORT_FUZIX / "mphalport.h").stat().st_mtime,
        (PORT_FUZIX / "modmachine_fuzix.c").stat().st_mtime,
        (GENHDR / "qstrdefs.generated.h").stat().st_mtime,
        (LIBC_INC / "math.h").stat().st_mtime if (LIBC_INC / "math.h").is_file() else 0.0,
    )
    if obj.is_file() and obj.stat().st_mtime >= max(src.stat().st_mtime, cfg_mtime):
        return (src.name, True, "")

    opt = "-O0" if src.name == "lexer.c" else "-O1"
    cmd = [
        "cc65816", "--core=65816",
        "--code-model=large", "--data-model=large",
        opt, "--no-cross-call",
        "-DNDEBUG", "-D__STDC__", "-D__SIZE_T_DEFINED", "-D__NO_INLINE_ASM",
        "-Wno-unknown-attributes",
        f"-I{PORT_FUZIX}",
        f"-I{MPTOP}",
        f"-I{BUILD}",
        f"-I{LIBC_INC}",
        f"-I{UPSTREAM_LIB_INC}",
        *extra_flags,
        "-o", str(obj), str(src),
    ]
    res = subprocess.run(cmd, capture_output=True, text=True)
    if res.returncode != 0:
        return (src.name, False, res.stderr.strip()[-1200:])
    return (src.name, True, "")


def main() -> None:
    ensure_micropython_tree()
    print("[1/3] Generating MicroPython FUZIX QSTR & module headers...")
    generate_headers()

    tasks: list[tuple[Path, Path, list[str]]] = []
    for s in PY_SRC_NAMES:
        ef = ["--force-switch", "if-else"] if s == "vm.c" else []
        tasks.append((MPTOP / "py" / s, BUILD / "py" / (s[:-2] + ".o"), ef))
    for s in SHARED_SRC_NAMES:
        tasks.append((MPTOP / "shared" / s, BUILD / "shared" / (s[:-2] + ".o"), []))
    for s in EXTMOD_SRC_NAMES:
        tasks.append((MPTOP / "extmod" / s, BUILD / "extmod" / (s[:-2] + ".o"), []))
    for s in DRIVERS_SRC_NAMES:
        tasks.append((MPTOP / "drivers" / s, BUILD / "drivers" / (s[:-2] + ".o"), []))
    for s in PORT_FUZIX_SRCS:
        tasks.append((PORT_FUZIX / s, BUILD / "port-fuzix" / (s[:-2] + ".o"), []))
    for s in PORT_SHARED_SRCS:
        tasks.append((PORT_SDDOS / s, BUILD / "port-shared" / (s[:-2] + ".o"), []))

    print(f"[2/3] Compiling {len(tasks)} MicroPython C modules with Calypsi 65816...")
    failures = []
    workers = min(8, os.cpu_count() or 4)
    with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as ex:
        for name, ok, err in ex.map(compile_unit, tasks):
            if not ok:
                failures.append((name, err))

    if failures:
        for name, err in failures:
            print(f"[FAIL] {name}:\n{err}", file=sys.stderr)
        sys.exit(1)

    nlr_o = BUILD / "port-shared" / "nlr_65816.o"
    nlr_o.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        ["as65816", "--core=65816", "--code-model=large", "--data-model=large",
         "-o", str(nlr_o), str(PORT_SDDOS / "nlr_65816.s")],
        check=True,
    )

    all_objs = [t[1] for t in tasks] + [nlr_o]
    out_bin = FUZIX_ROOT / "userland" / "bin" / "python.bin"
    libm_a = LIBC_DIR / "libm.a"

    print("[3/3] Linking multi-bank FUZIX /bin/python (code + 4 x 64 KiB GC RAM banks)...")
    last_err = None
    info = None
    for code_extra in (5, 6, 7):
        try:
            info = bu.build_app_multibank(
                "python",
                c_sources=[],
                out_bin=out_bin,
                num_code_extra=code_extra,
                num_bss_extra=0,
                num_ram_extra=4,
                extra_libs=[libm_a, LIBC_DIR / "libsocket.a"],
                extra_objs=all_objs,
            )
            print(
                f"[OK] Built {out_bin} ({info['file_bytes']} bytes, "
                f"code_extra={code_extra}, ram_extra=4 [256 KiB GC heap], "
                f"relocs={info.get('relocs')})"
            )
            break
        except subprocess.CalledProcessError as exc:
            last_err = exc
            if exc.stdout:
                sys.stderr.write(exc.stdout)
            if exc.stderr:
                sys.stderr.write(exc.stderr)
            continue

    if info is None:
        if last_err is not None:
            if last_err.stdout:
                sys.stderr.write(last_err.stdout)
            if last_err.stderr:
                sys.stderr.write(last_err.stderr)
            raise last_err
        sys.exit(1)


if __name__ == "__main__":
    main()
