#!/usr/bin/env python3
"""Build upstream FUZIX libc.a and libreadline.a with Calypsi cc65816/as65816/nlib."""
import concurrent.futures
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
UPSTREAM = ROOT / "upstream" / "fuzix-65816"
LIBS_DIR = UPSTREAM / "Library" / "libs"
INC_DIR = UPSTREAM / "Library" / "include"
BUILD_DIR = ROOT / "build" / "libc"
OBJ_DIR = BUILD_DIR / "obj"
INC_OVERLAY = BUILD_DIR / "include"

CC_FLAGS = [
    "cc65816", "--core=65816", "--code-model=large", "--data-model=large",
    "-O1", "--no-cross-call", "-D__STDC__", "-D__SIZE_T_DEFINED",
    f"-I{INC_OVERLAY}",
    f"-I{INC_DIR}",
]

SETJMP_H = """#ifndef __SETJMP_H
#define __SETJMP_H
#ifndef __TYPES_H
#include <types.h>
#endif

typedef unsigned int jmp_buf[12];
extern int _setjmp(jmp_buf __env);
extern int setjmp(jmp_buf __env);
extern void longjmp(jmp_buf __env, int __rv);

#endif
"""

def parse_sources():
    mk = (LIBS_DIR / "Makefile.common").read_text(encoding="utf-8")
    src_c, src_rl = [], []
    for line in mk.splitlines():
        line = line.split("#", 1)[0].strip()
        if line.startswith("SRC_C +="):
            for tok in line.split("+=", 1)[1].split():
                if tok.endswith(".c") or tok.endswith(".o"):
                    src_c.append(tok[:-2] + ".c")
        elif line.startswith("SRC_RL"):
            rhs = line.split("=", 1)[1]
            for tok in rhs.split():
                if tok.endswith(".c") or tok.endswith(".o"):
                    src_rl.append(tok[:-2] + ".c")
    for extra in ("htons.c", "htonl.c"):
        if (LIBS_DIR / extra).is_file() and extra not in src_c:
            src_c.append(extra)
    # Provided by libsocket.a (/dev/sock0..3 over NEO-MUX ch 5)
    sock_override = {
        "socket.c", "connect.c", "bind.c", "listen.c", "accept.c",
        "send.c", "recv.c", "sendto.c", "recvfrom.c", "setsockopt.c",
        "inet_aton.c", "inet_addr.c", "inet_ntoa.c", "gethostbyname.c",
        "getpeername.c", "getsockname.c", "shutdown.c",
    }
    src_c = [c for c in src_c if c not in sock_override]
    return list(dict.fromkeys(src_c)), list(dict.fromkeys(src_rl))

def compile_one(cfile: str):
    src = LIBS_DIR / cfile
    out = OBJ_DIR / (cfile[:-2] + ".o")
    extra = []
    if cfile == "vfprintf.c":
        extra = ["-Dvfprintf=__vfprintf_int", "-D_vfnprintf=__vfnprintf_int"]
    elif cfile == "vfscanf.c":
        extra = ["-Dvfscanf=__vfscanf_int"]
    if not extra and out.is_file() and out.stat().st_mtime >= src.stat().st_mtime:
        return (cfile, True, "")
    res = subprocess.run(CC_FLAGS + extra + ["-o", str(out), str(src)], capture_output=True, text=True)
    if res.returncode != 0:
        return (cfile, False, res.stderr.strip()[:400])
    return (cfile, True, "")

def main():
    OBJ_DIR.mkdir(parents=True, exist_ok=True)
    (INC_OVERLAY / "sys").mkdir(parents=True, exist_ok=True)
    for hdr in ("userstructs.h", "drivewire.h"):
        src_h = UPSTREAM / "Kernel" / "include" / hdr
        if src_h.is_file():
            (INC_OVERLAY / "sys" / hdr).write_bytes(src_h.read_bytes())
    (INC_OVERLAY / "setjmp.h").write_text(SETJMP_H, encoding="utf-8")
    for mhdr in ("neo_math.h", "math.h"):
        src_mh = ROOT / "libm" / mhdr
        if src_mh.is_file():
            (INC_OVERLAY / mhdr).write_bytes(src_mh.read_bytes())
    sock_inc = ROOT / "libsocket" / "include"
    if sock_inc.is_dir():
        for hdr_p in sock_inc.rglob("*.h"):
            rel = hdr_p.relative_to(sock_inc)
            dst = INC_OVERLAY / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            dst.write_bytes(hdr_p.read_bytes())

    # 1. Syscall stubs + setjmp/longjmp
    subprocess.run([sys.executable, str(ROOT / "tools" / "gen_syscalls.py")], check=True)
    syscalls_asm_o = OBJ_DIR / "syscalls_asm.o"
    syscalls_c_o = OBJ_DIR / "syscalls_c.o"
    setjmp_o = OBJ_DIR / "setjmp_calypsi.o"
    subprocess.run(["as65816", "--core=65816", "--code-model=large", "--data-model=large", "-o", str(syscalls_asm_o), str(BUILD_DIR / "syscalls_asm.s")], check=True)
    subprocess.run(CC_FLAGS + ["-o", str(syscalls_c_o), str(BUILD_DIR / "syscalls_c.c")], check=True)
    subprocess.run(["as65816", "--core=65816", "--code-model=large", "--data-model=large", "-o", str(setjmp_o), str(ROOT / "userland" / "setjmp_calypsi.s")], check=True)

    # 2. Compile C sources
    src_c, src_rl = parse_sources()
    src_tc = ["termcap.c", "tgetent.c"]
    all_c = list(dict.fromkeys(src_c + src_rl + src_tc))
    ok, fail = [], []
    with concurrent.futures.ThreadPoolExecutor() as ex:
        for cfile, success, err in ex.map(compile_one, all_c):
            if success:
                ok.append(cfile)
            else:
                fail.append((cfile, err))
    if fail:
        for cfile, err in fail[:10]:
            print(f"[FAIL] {cfile}: {err}")
        sys.exit(1)

    # 3. Archive libc.a, libreadline.a, and libtermcap.a
    libc_a = BUILD_DIR / "libc.a"
    librl_a = BUILD_DIR / "libreadline.a"
    libtc_a = BUILD_DIR / "libtermcap.a"
    for a in (libc_a, librl_a, libtc_a):
        if a.exists():
            a.unlink()

    weak_vfp_o = OBJ_DIR / "weak_vfprintf.o"
    weak_vfs_o = OBJ_DIR / "weak_vfscanf.o"
    subprocess.run(["as65816", "--core=65816", "--code-model=large", "--data-model=large",
                    "-o", str(weak_vfp_o), str(ROOT / "cpu-65c816-calypsi" / "weak_vfprintf.s")], check=True)
    subprocess.run(["as65816", "--core=65816", "--code-model=large", "--data-model=large",
                    "-o", str(weak_vfs_o), str(ROOT / "cpu-65c816-calypsi" / "weak_vfscanf.s")], check=True)
    libc_objs = [str(syscalls_asm_o), str(syscalls_c_o), str(weak_vfp_o), str(weak_vfs_o)] + [
        str(OBJ_DIR / (c[:-2] + ".o")) for c in src_c
    ]
    rl_objs = [str(OBJ_DIR / (c[:-2] + ".o")) for c in src_rl]
    tc_objs = [str(OBJ_DIR / (c[:-2] + ".o")) for c in src_tc]
    subprocess.run(["nlib", str(libc_a)] + libc_objs, check=True)
    subprocess.run(["nlib", str(librl_a)] + rl_objs, check=True)
    subprocess.run(["nlib", str(libtc_a)] + tc_objs, check=True)
    print(f"[OK] Built {libc_a} ({len(libc_objs)} objs, {libc_a.stat().st_size} bytes)")
    print(f"[OK] Built {librl_a} ({len(rl_objs)} objs, {librl_a.stat().st_size} bytes)")
    print(f"[OK] Built {libtc_a} ({len(tc_objs)} objs, {libtc_a.stat().st_size} bytes)")

    # 4. Build libm.a backed by Flash Bank $25 Math_ROM.raw + float32-safe printf/scanf
    mathrom_api_o = OBJ_DIR / "mathrom_api.o"
    float32_o = OBJ_DIR / "float32_mathrom_fuzix.o"
    libm_c_o = OBJ_DIR / "mathrom_libm.o"
    fnum_o = OBJ_DIR / "fnum_neo.o"
    vfprintf_m_o = OBJ_DIR / "vfprintf_m.o"
    vfscanf_m_o = OBJ_DIR / "vfscanf_m.o"
    subprocess.run([
        "as65816", "--core=65816", "--code-model=large", "--data-model=large",
        "-o", str(mathrom_api_o), str(ROOT / "cpu-65c816-calypsi" / "mathrom_api.s"),
    ], check=True)
    subprocess.run([
        "as65816", "--core=65816", "--code-model=large", "--data-model=large",
        "-o", str(float32_o), str(ROOT / "cpu-65c816-calypsi" / "float32_mathrom_fuzix.s"),
    ], check=True)
    subprocess.run(CC_FLAGS + ["-o", str(libm_c_o), str(ROOT / "libm" / "mathrom_libm.c")], check=True)
    subprocess.run(CC_FLAGS + ["-o", str(fnum_o), str(ROOT / "libm" / "fnum_neo.c")], check=True)
    subprocess.run(CC_FLAGS + ["-DBUILD_LIBM", "-o", str(vfprintf_m_o), str(LIBS_DIR / "vfprintf_m.c")], check=True)
    subprocess.run(CC_FLAGS + ["-DBUILD_LIBM", "-o", str(vfscanf_m_o), str(LIBS_DIR / "vfscanf_m.c")], check=True)
    libm_a = BUILD_DIR / "libm.a"
    if libm_a.exists():
        libm_a.unlink()
    libm_objs = [
        str(mathrom_api_o), str(float32_o), str(libm_c_o), str(fnum_o),
        str(vfprintf_m_o), str(vfscanf_m_o),
    ]
    subprocess.run(["nlib", str(libm_a)] + libm_objs, check=True)
    print(f"[OK] Built {libm_a} ({len(libm_objs)} objs, {libm_a.stat().st_size} bytes)")

    # 5. Build libsocket.a (/dev/sock0..3 user-space networking over NEO-MUX ch 5)
    sock_src = ROOT / "libsocket" / "neo_socket.c"
    if sock_src.is_file():
        sock_o = OBJ_DIR / "neo_socket.o"
        subprocess.run(CC_FLAGS + ["-o", str(sock_o), str(sock_src)], check=True)
        libsock_a = BUILD_DIR / "libsocket.a"
        if libsock_a.exists():
            libsock_a.unlink()
        subprocess.run(["nlib", str(libsock_a), str(sock_o)], check=True)
        print(f"[OK] Built {libsock_a} (1 obj, {libsock_a.stat().st_size} bytes)")

if __name__ == "__main__":
    main()
