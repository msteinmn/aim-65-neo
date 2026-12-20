#!/usr/bin/env python3
"""Generate FUZIX/AIM-65 NEO man corpus, whatis index, and 40-col cat pages."""
from __future__ import annotations

import argparse
import re
import subprocess
from pathlib import Path

ADMIN_CMDS = {
    "chmem", "fsck", "fsck-fuzix", "mkfs", "mount", "ntpdate",
    "reboot", "setdate", "su", "sudo", "umount",
}

SUMMARIES: dict[str, str] = {
    "basename": "strip directory and suffix from filenames",
    "cal": "print a calendar",
    "cat": "concatenate and print files",
    "chmem": "change memory allocation for a program",
    "chmod": "change file mode bits",
    "cksum": "checksum and count bytes in files",
    "clear": "clear the terminal screen",
    "cmp": "compare two files byte by byte",
    "cp": "copy files and directories",
    "cut": "remove sections from each line of files",
    "date": "print or set the system date and time",
    "dd": "convert and copy a file",
    "df": "report filesystem disk space usage",
    "diff": "compare files line by line",
    "dirname": "strip last component from file path",
    "dosread": "read files from a DOS/FAT filesystem or SD partition",
    "du": "estimate file space usage",
    "echo": "display a line of text",
    "ed": "line-oriented text editor",
    "env": "run a program in a modified environment",
    "expr": "evaluate expressions",
    "false": "do nothing, unsuccessfully",
    "fgrep": "print lines matching a fixed-string pattern",
    "find": "search for files in a directory hierarchy",
    "fleamacs": "compact screen text editor",
    "fpu": "exercise and benchmark AIM-65 NEO math routines",
    "fsck": "filesystem consistency check and interactive repair",
    "fsck-fuzix": "FUZIX 0.5 filesystem check utility",
    "fsh": "interactive FUZIX shell with editing and completion",
    "grep": "print lines matching patterns",
    "head": "output the first part of files",
    "httpget": "fetch a resource over HTTP",
    "id": "print real and effective user and group IDs",
    "kill": "send a signal to a process",
    "less": "opposite of more (file pager)",
    "ls": "list directory contents",
    "man": "format and display on-line manual pages",
    "marksman": "markdown manual page formatter for FUZIX",
    "mkdir": "make directories",
    "mkfs": "build a FUZIX filesystem",
    "more": "file perusal filter for crt viewing",
    "mount": "mount a filesystem",
    "nc": "arbitrary TCP and UDP connections and listens",
    "ntpdate": "set the date and time via NTP",
    "od": "dump files in octal and other formats",
    "passwd": "change user password",
    "ps": "report a snapshot of the current processes",
    "pwd": "print name of current/working directory",
    "python": "MicroPython interactive interpreter",
    "reboot": "reboot the system",
    "rm": "remove files or directories",
    "rmdir": "remove empty directories",
    "sed": "stream editor for filtering and transforming text",
    "seq": "print a sequence of numbers",
    "setdate": "set system clock date",
    "sh": "V7 command interpreter (shell)",
    "sleep": "delay for a specified time",
    "sort": "sort lines of text files",
    "stty": "change and print terminal line settings",
    "su": "run a command with substitute user and group ID",
    "sudo": "execute a command as another user",
    "sum": "checksum and count blocks in a file",
    "sync": "synchronize cached writes to persistent storage",
    "tail": "output the last part of files",
    "tar": "tape archiving utility",
    "tee": "read from standard input and write to standard output and files",
    "test": "check file types and compare values",
    "touch": "change file timestamps",
    "tr": "translate or delete characters",
    "tree": "list contents of directories in a tree-like format",
    "true": "do nothing, successfully",
    "umount": "unmount filesystems",
    "uname": "print system information",
    "uniq": "report or omit repeated lines",
    "uptime": "tell how long the system has been running",
    "vile": "vi-like screen editor",
    "wc": "print newline, word, and byte counts for each file",
    "which": "locate a command",
    "who": "show who is logged on",
    "whoami": "print effective userid",
    "xargs": "build and execute command lines from standard input",
}


def is_roff(path: Path) -> bool:
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines()[:16]:
        if re.match(r"^\.[A-Za-z]", line):
            return True
    return False


def extract_name_summary(path: Path) -> str | None:
    txt = path.read_text(encoding="utf-8", errors="replace").strip()
    if not txt or (txt.startswith("#") and "(" in txt and "\n" not in txt.splitlines()[0]):
        return None
    lines = txt.splitlines()
    for i, line in enumerate(lines):
        s = line.strip()
        if (s.startswith("## NAME") or s.startswith(".SH NAME")) and i + 1 < len(lines):
            for nxt in lines[i + 1 : i + 5]:
                cand = nxt.strip()
                if not cand or cand.startswith('.\"'):
                    continue
                cand = cand.replace("\\-", "-").replace(r"\-", "-")
                if " - " in cand:
                    return cand.split(" - ", 1)[1].strip()
                return cand
    return None


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo-root", type=Path, default=Path("."))
    ap.add_argument("--marksman-bin", type=Path, default=Path("/tmp/neo_marksman"))
    args = ap.parse_args()

    root = args.repo_root.resolve()
    fuzix = root / "fuzix"
    up_man2 = fuzix / "upstream" / "fuzix-65816" / "Applications" / "man2"
    bin_dir = fuzix / "userland" / "bin"
    src_root = fuzix / "man" / "src"
    out_root = fuzix / "build" / "man"

    # Clean previous generated man build dir
    if out_root.exists():
        for p in sorted(out_root.rglob("*"), reverse=True):
            if p.is_file():
                p.unlink()
            elif p.is_dir():
                p.rmdir()

    sections: dict[str, dict[str, Path]] = {}

    # 1. Upstream man2
    if up_man2.is_dir():
        m2 = sections.setdefault("2", {})
        for f in sorted(up_man2.iterdir()):
            if f.is_file() and not f.name.startswith("."):
                m2[f.stem] = f

    # 1b. Harvest real upstream V7/cmd and util man pages for installed binaries
    installed_bins = set(p.stem for p in bin_dir.glob("*.bin")) if bin_dir.is_dir() else set()
    for up_dir in [
        fuzix / "upstream" / "fuzix-65816" / "Applications" / "V7" / "cmd",
        fuzix / "upstream" / "fuzix-65816" / "Applications" / "V7" / "cmd" / "sh",
        fuzix / "upstream" / "fuzix-65816" / "Applications" / "util",
    ]:
        if up_dir.is_dir():
            for f in sorted(up_dir.iterdir()):
                m = re.match(r"^([A-Za-z0-9_-]+)\.([1-8])$", f.name)
                if f.is_file() and m and m.group(1) in installed_bins:
                    sections.setdefault(m.group(2), {})[m.group(1)] = f

    # 2. Local curated man1/man4/man7/etc. (highest priority)
    if src_root.is_dir():
        for d in sorted(src_root.iterdir()):
            if d.is_dir() and d.name.startswith("man"):
                sec = d.name[3:]
                mp = sections.setdefault(sec, {})
                for f in sorted(d.iterdir()):
                    if f.is_file() and not f.name.startswith("."):
                        mp[f.stem] = f

    # 3. Synthesize man1 & man8 for every binary in fuzix/userland/bin
    gen_dir = out_root / "gen"
    bins = sorted(p.stem for p in bin_dir.glob("*.bin")) if bin_dir.is_dir() else []
    for name in bins:
        sec = "8" if name in ADMIN_CMDS else "1"
        mp = sections.setdefault(sec, {})
        if name in mp:
            continue
        summary = SUMMARIES.get(name, f"FUZIX {name} utility")
        dest = gen_dir / f"man{sec}" / f"{name}.{sec}"
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(
            f"{name.upper()}({sec})\n"
            f"## NAME\n{name} - {summary}\n\n"
            f"## SYNOPSIS\n*{name}* [options] [args...]\n\n"
            f"## DESCRIPTION\n"
            f"Standard FUZIX 0.5 userland command on AIM-65 NEO: {summary}.\n\n"
            f"## SEE ALSO\nfuzix-neo(7), man(1)\n",
            encoding="utf-8",
        )
        mp[name] = dest

    # 4. Stage man1..8 under out_root and build whatis index
    whatis_entries: list[str] = []
    for sec in sorted(sections.keys()):
        mp = sections[sec]
        sec_out = out_root / f"man{sec}"
        sec_out.mkdir(parents=True, exist_ok=True)
        for name, src_path in sorted(mp.items()):
            content = src_path.read_text(encoding="utf-8", errors="replace")
            (sec_out / f"{name}.{sec}").write_text(content, encoding="utf-8")
            summary = extract_name_summary(src_path)
            if summary:
                whatis_entries.append(f"{name} ({sec}) - {summary}")

    whatis_path = out_root / "whatis"
    whatis_path.write_text("\n".join(whatis_entries) + "\n", encoding="utf-8")

    # 5. Pre-render 40-column plain cat1..8 using host marksman
    if args.marksman_bin.is_file():
        for sec in sorted(sections.keys()):
            mp = sections[sec]
            cat_out = out_root / f"cat{sec}"
            cat_out.mkdir(parents=True, exist_ok=True)
            for name, src_path in sorted(mp.items()):
                first = src_path.read_text(encoding="utf-8", errors="replace").splitlines()[:1]
                redir = re.match(r"^#([A-Za-z0-9_-]+)\((\d+)\)$", first[0].strip()) if first else None
                if redir:
                    tname = redir.group(1).lower()
                    tsec = redir.group(2)
                    target = out_root / f"man{tsec}" / f"{tname}.{tsec}"
                    render_src = target if target.is_file() else src_path
                else:
                    render_src = src_path
                if is_roff(render_src):
                    continue
                res = subprocess.run(
                    [str(args.marksman_bin), "-t", "raw", "-W", "40", str(render_src)],
                    capture_output=True,
                    text=True,
                    check=False,
                )
                if res.returncode == 0 and res.stdout:
                    (cat_out / f"{name}.{sec}").write_text(res.stdout, encoding="utf-8")

    print(
        f"[OK] Built corpus: {sum(len(v) for v in sections.values())} pages across "
        f"{len(sections)} sections, {len(whatis_entries)} whatis entries"
    )


if __name__ == "__main__":
    main()
