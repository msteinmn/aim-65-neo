#!/usr/bin/env python3
"""AIM-65 NEO FUZIX Thin Host AI Proxy (NEO-AI v1 NDJSON protocol).

Listens on 127.0.0.1:8799 (loopback-only) for single-bank FUZIX /bin/ai
clients bridged over NEO-MUX Channel 5 (libsocket.a), and streams responses
from OpenRouter (default: openrouter/free), local Ollama, or any
OpenAI-compatible API.

API keys live exclusively on the host (~/.aim65_ai.env, chmod 0600, or host
environment variables) and never touch the FUZIX SD card image.
"""
from __future__ import annotations

import argparse
import asyncio
import dataclasses
import getpass
import http.client
import json
import re
import os
import queue
import ssl
import sys
import threading
import time
import urllib.parse
from pathlib import Path
from typing import Any, Callable, Optional

PROTOCOL_VERSION = 1
DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 8799
MAX_LINE_BYTES = 4096
DEFAULT_ENV_PATH = Path.home() / ".aim65_ai.env"

OPENROUTER_URL = "https://openrouter.ai/api/v1/chat/completions"
DEFAULT_OPENROUTER_MODEL = "openrouter/free"
DEFAULT_OLLAMA_HOST = "http://127.0.0.1:11434"
DEFAULT_OLLAMA_MODEL = "qwen2.5-coder:7b"
DEFAULT_OPENAI_BASE_URL = "https://api.openai.com/v1"
DEFAULT_OPENAI_MODEL = "gpt-4o-mini"

VT100_REPLACEMENTS = str.maketrans({
    "\u2018": "'",
    "\u2019": "'",
    "\u201c": '"',
    "\u201d": '"',
    "\u2014": "--",
    "\u2013": "-",
    "\u2026": "...",
    "\u2022": "*",
    "\u00a0": " ",
})

SYSTEM_PROMPT_CHAT = (
    "You are an AI assistant running inside FUZIX 0.5 on an AIM-65 NEO "
    "(WDC W65C816S @ 8 MHz, 80x24 VT100 terminal). "
    "Keep answers clear, accurate, and concise for an 80-column screen."
)

SYSTEM_PROMPT_AGENT = (
    "You are a terminal coding agent running natively inside FUZIX 0.5 on an "
    "AIM-65 NEO (WDC W65C816S @ 8 MHz, 31 x 64 KiB SRAM banks, 80x24 VT100). "
    "Available tools in /bin/: sh, fsh, fort (ANSI Fortran 77 Subset), go "
    "(Go .GOZ runner), python (MicroPython v1.29), ubasic, as/ld/nm/ar/make "
    "(6502/65C816 toolchain), nano, fpu, ps, free, df, ls, la, grep, sed, awk, diff, find, man. "
    "Prefer the auto-approved read-only tools (read_file, list_dir, grep, find, sed, awk, sys_info) "
    "instead of run_shell when inspecting files or directories. Keep responses concise for 80 columns, "
    "use edit_file for small edits, check compiler output after building, and remember tool output "
    "and write_file payloads are capped at ~1 KiB per call."
)

AGENT_TOOLS: list[dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": "run_shell",
            "description": "Execute a shell command via /bin/sh -c on FUZIX 0.5 and return stdout/stderr + exit code.",
            "parameters": {
                "type": "object",
                "properties": {
                    "cmd": {"type": "string", "description": "Shell command line to run"},
                },
                "required": ["cmd"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "read_file",
            "description": "Read a bounded range of numbered text lines from a file on FUZIX.",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "File path"},
                    "start": {"type": "integer", "description": "1-based start line (default 1)"},
                    "lines": {"type": "integer", "description": "Max lines to read (default 80)"},
                },
                "required": ["path"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "write_file",
            "description": "Create or overwrite a text file on FUZIX.",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "Destination file path"},
                    "text": {"type": "string", "description": "Complete text content to write"},
                },
                "required": ["path", "text"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "edit_file",
            "description": "Replace a single exact substring match in an existing file on FUZIX.",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "File path to edit"},
                    "old": {"type": "string", "description": "Exact existing text to replace"},
                    "new": {"type": "string", "description": "Replacement text"},
                },
                "required": ["path", "old", "new"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "list_dir",
            "description": "List files/directories via /bin/ls (default flags '-la', like 'la'). Auto-approved read-only.",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "Directory or file path (default '.')"},
                    "flags": {"type": "string", "description": "Optional /bin/ls flags from 1ACFRSadfghilnortu (default '-la')"},
                },
                "required": [],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "grep",
            "description": "Search files or directories via /bin/grep (auto-approved read-only). Supports -r/-F/-E/-i/-v/-w/-n/-c/-l/-L/-H/-h.",
            "parameters": {
                "type": "object",
                "properties": {
                    "pattern": {"type": "string", "description": "Regex or fixed literal pattern to search for"},
                    "path": {"type": "string", "description": "File or directory path (default '.')"},
                    "flags": {"type": "string", "description": "Optional flags from EFivnclLqsHhRrw (default '-rn')"},
                    "max": {"type": "integer", "description": "Max matches per file via -m N (default 40, max 200)"},
                    "context": {"type": "integer", "description": "Optional context lines via -C N (0..4)"},
                },
                "required": ["pattern"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "find",
            "description": "Search a directory tree via read-only /bin/find (auto-approved). No -exec or -delete.",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "Starting directory (default '.')"},
                    "name": {"type": "string", "description": "Optional glob pattern (e.g. '*.c')"},
                    "iname": {"type": "boolean", "description": "Case-insensitive name match (default false)"},
                    "type": {"type": "string", "description": "Optional file type: 'f' file, 'd' dir, 'c', 'b', 'p'"},
                    "maxdepth": {"type": "integer", "description": "Max recursion depth (default 4, max 12)"},
                    "empty": {"type": "boolean", "description": "Match empty files/directories"},
                    "ls": {"type": "boolean", "description": "Print long listing metadata"},
                },
                "required": [],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "sed",
            "description": "Run a read-only /bin/sed filter or slice against a file (auto-approved; write/exec commands blocked; use edit_file to modify files).",
            "parameters": {
                "type": "object",
                "properties": {
                    "script": {"type": "string", "description": "Read-only sed script (e.g. '1,20p' or 's/foo/bar/g')"},
                    "path": {"type": "string", "description": "Input file path"},
                    "quiet": {"type": "boolean", "description": "Pass -n to suppress default printing (default false)"},
                },
                "required": ["script", "path"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "awk",
            "description": "Run a read-only /bin/awk program in sandbox mode (-S) against a file (auto-approved; output redirection and system() disabled).",
            "parameters": {
                "type": "object",
                "properties": {
                    "script": {"type": "string", "description": "AWK program (e.g. '{ s += $5 } END { print s }')"},
                    "path": {"type": "string", "description": "Input file path"},
                    "fs": {"type": "string", "description": "Optional field separator (-F), e.g. ',' or ':'"},
                },
                "required": ["script", "path"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "sys_info",
            "description": "Return FUZIX uname, cwd, free bank summary, FPU status, and RTC time.",
            "parameters": {"type": "object", "properties": {}, "required": []},
        },
    },
]

VALID_TOOLS = frozenset(t["function"]["name"] for t in AGENT_TOOLS)


def vt100_sanitize(text: str) -> str:
    """Normalize smart typography into clean VT100-friendly characters."""
    if not text:
        return ""
    return text.translate(VT100_REPLACEMENTS)


def mask_key(key: str) -> str:
    if not key:
        return ""
    if len(key) <= 10:
        return "*" * len(key)
    return f"{key[:6]}...{key[-4:]}"


def parse_env_file(path: Path) -> dict[str, str]:
    out: dict[str, str] = {}
    if not path.is_file():
        return out
    try:
        for raw in path.read_text(encoding="utf-8").splitlines():
            line = raw.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            k = k.strip()
            v = v.strip()
            if len(v) >= 2 and v[0] == v[-1] and v[0] in ("'", '"'):
                v = v[1:-1]
            if k:
                out[k] = v
    except OSError:
        pass
    return out


def encode_ndjson_line(obj: dict[str, Any], max_bytes: int = MAX_LINE_BYTES) -> bytes:
    """Serialize obj as compact NDJSON guaranteed to fit within max_bytes."""
    raw = (json.dumps(obj, separators=(",", ":"), ensure_ascii=True) + "\n").encode("ascii")
    if len(raw) <= max_bytes:
        return raw

    # Trim string payload fields conservatively to stay strictly within max_bytes
    trimmed = dict(obj)
    for key in ("s", "text", "out", "cmd", "new", "old"):
        if key in trimmed and isinstance(trimmed[key], str):
            val = trimmed[key]
            # Binary search safe length
            lo, hi = 0, len(val)
            best = ""
            while lo <= hi:
                mid = (lo + hi) // 2
                cand_val = val[:mid] + ("...[trunc]" if mid < len(val) else "")
                trimmed[key] = cand_val
                cand_raw = (json.dumps(trimmed, separators=(",", ":"), ensure_ascii=True) + "\n").encode("ascii")
                if len(cand_raw) <= max_bytes:
                    best = cand_val
                    lo = mid + 1
                else:
                    hi = mid - 1
            trimmed[key] = best
            raw = (json.dumps(trimmed, separators=(",", ":"), ensure_ascii=True) + "\n").encode("ascii")
            if len(raw) <= max_bytes:
                return raw

    return raw[: max_bytes - 1] + b"\n"


def chunk_delta_text(text: str, max_chars: int = 240) -> list[str]:
    """Split text into compact VT100-friendly chunks well below MAX_LINE_BYTES."""
    clean = vt100_sanitize(text)
    if not clean:
        return []
    return [clean[i : i + max_chars] for i in range(0, len(clean), max_chars)]


LS_ALLOWED_FLAGS = frozenset("1ACFRSadfghilnortu")
GREP_ALLOWED_FLAGS = frozenset("EFivnclLqsHhRrw")
FIND_ALLOWED_TYPES = frozenset("fdcbp")


def sanitize_flag_string(raw: str, allowed: frozenset[str], default: str = "") -> tuple[str, Optional[str]]:
    """Validate short option letters (with optional leading '-') against allowed."""
    s = str(raw or "").strip()
    if not s:
        return default, None
    out: list[str] = []
    seen: set[str] = set()
    for token in s.split():
        body = token.lstrip("-")
        if not body:
            continue
        for ch in body:
            if ch not in allowed:
                return "", f"unsupported flag '-{ch}' (allowed: {''.join(sorted(allowed))})"
            if ch not in seen:
                seen.add(ch)
                out.append(ch)
    if not out:
        return default, None
    return "-" + "".join(out), None


def validate_readonly_sed_script(script: str) -> tuple[bool, str]:
    """Ensure a sed script is strictly read-only (blocks w/W, r/R, e commands & flags)."""
    s = script.strip()
    if not s:
        return False, "sed requires a non-empty 'script'"
    if len(s) > 512:
        return False, "sed script exceeds 512-byte limit"

    n = len(s)
    i = 0

    def skip_ws_semi(idx: int) -> int:
        while idx < n and s[idx] in " \t\r\n;":
            idx += 1
        return idx

    def skip_delimited(idx: int, delim: str) -> int:
        in_class = False
        while idx < n:
            ch = s[idx]
            if ch == "\\" and idx + 1 < n:
                idx += 2
                continue
            if ch == "[" and not in_class:
                in_class = True
                idx += 1
                if idx < n and s[idx] == "^":
                    idx += 1
                if idx < n and s[idx] == "]":
                    idx += 1
                continue
            if ch == "]" and in_class:
                in_class = False
                idx += 1
                continue
            if ch == delim and not in_class:
                return idx + 1
            idx += 1
        return -1

    while i < n:
        i = skip_ws_semi(i)
        if i >= n:
            break
        if s[i] == "#":
            while i < n and s[i] != "\n":
                i += 1
            continue
        if s[i] in "{}":
            i += 1
            continue

        for addr_idx in range(2):
            while i < n and s[i] in " \t":
                i += 1
            if i >= n:
                break
            if s[i] == "$":
                i += 1
            elif s[i].isdigit():
                while i < n and s[i].isdigit():
                    i += 1
            elif s[i] == "/":
                nxt = skip_delimited(i + 1, "/")
                if nxt < 0:
                    return False, "unterminated regex address in sed script"
                i = nxt
            elif s[i] == "\\" and i + 1 < n:
                delim = s[i + 1]
                nxt = skip_delimited(i + 2, delim)
                if nxt < 0:
                    return False, "unterminated escaped regex address in sed script"
                i = nxt
            else:
                break
            while i < n and s[i] in " \t":
                i += 1
            if addr_idx == 0 and i < n and s[i] == ",":
                i += 1
            else:
                break

        while i < n and s[i] in " \t!":
            i += 1
        if i >= n:
            break
        if s[i] in "{};":
            i += 1
            continue

        cmd = s[i]
        i += 1

        if cmd in ("w", "W"):
            return False, "sed write command ('w'/'W') is not allowed in read-only sed tool"
        if cmd == "e":
            return False, "sed exec command ('e') is not allowed in read-only sed tool"
        if cmd in ("r", "R"):
            return False, "sed file-read command ('r'/'R') is not allowed in read-only sed tool"

        if cmd in ("s", "y"):
            if i >= n:
                return False, f"incomplete '{cmd}' command in sed script"
            delim = s[i]
            if delim in "\r\n":
                return False, f"invalid delimiter for '{cmd}' in sed script"
            nxt = skip_delimited(i + 1, delim)
            if nxt < 0:
                return False, f"unterminated pattern in '{cmd}' command"
            idx = nxt
            found_end = False
            while idx < n:
                if s[idx] == "\\" and idx + 1 < n:
                    idx += 2
                    continue
                if s[idx] == delim:
                    idx += 1
                    found_end = True
                    break
                idx += 1
            if not found_end:
                return False, f"unterminated replacement in '{cmd}' command"
            i = idx
            if cmd == "s":
                while i < n and s[i] not in ";\n}":
                    fl = s[i]
                    if fl in " \t":
                        i += 1
                        continue
                    if fl in ("w", "W"):
                        return False, "sed substitution write flag ('w') is not allowed in read-only sed tool"
                    if fl == "e":
                        return False, "sed substitution exec flag ('e') is not allowed in read-only sed tool"
                    if fl in "gpPiI0123456789":
                        i += 1
                        continue
                    return False, f"unsupported sed substitution flag '{fl}'"
        elif cmd in ("a", "i", "c"):
            while i < n:
                if s[i] == "\\" and i + 1 < n and s[i + 1] == "\n":
                    i += 2
                    continue
                if s[i] == "\n":
                    i += 1
                    break
                i += 1
        elif cmd in ("b", "t", ":"):
            while i < n and s[i] not in ";\n}":
                i += 1
        elif cmd in ("p", "P", "d", "D", "q", "Q", "n", "N", "h", "H", "g", "G", "x", "=", "l"):
            pass
        else:
            return False, f"unsupported or disallowed sed command '{cmd}'"

    return True, ""


def validate_readonly_awk_script(script: str) -> tuple[bool, str]:
    """Defense-in-depth check on top of /bin/awk -S sandbox mode."""
    s = script.strip()
    if not s:
        return False, "awk requires a non-empty 'script'"
    if len(s) > 512:
        return False, "awk script exceeds 512-byte limit"
    # Strip double-quoted strings and # comments before checking for system( or pipe |
    cleaned: list[str] = []
    i = 0
    n = len(s)
    in_str = False
    while i < n:
        ch = s[i]
        if in_str:
            if ch == "\\" and i + 1 < n:
                i += 2
                continue
            if ch == '"':
                in_str = False
            i += 1
            continue
        if ch == '"':
            in_str = True
            cleaned.append(" ")
            i += 1
            continue
        if ch == "#":
            while i < n and s[i] != "\n":
                i += 1
            continue
        cleaned.append(ch)
        i += 1
    body = "".join(cleaned)
    if re.search(r"\bsystem\s*\(", body):
        return False, "awk system() is not allowed in read-only awk tool"
    if re.search(r"(?<!\|)\|(?!\|)", body):
        return False, "awk pipe '|' is not allowed in read-only awk tool"
    return True, ""


def pack_ro_argv(argv: list[str]) -> tuple[str, Optional[str]]:
    """Pack validated argv[1:] into a single form-feed delimited string for /bin/ai."""
    for tok in argv:
        if "\f" in tok or "\x00" in tok:
            return "", "tool argument contains illegal control character"
    packed = "\f".join(argv)
    if len(packed) > 960:
        return "", "tool arguments exceed single-bank limit"
    return packed, None


def flatten_tool_call(tc_id: str, name: str, raw_args: Any) -> tuple[Optional[dict[str, Any]], Optional[str]]:
    """Parse upstream tool_call arguments into a flat NEO-AI v1 tool frame."""
    if name not in VALID_TOOLS:
        return None, f"unknown tool: {name}"

    if isinstance(raw_args, dict):
        args = raw_args
    elif isinstance(raw_args, str):
        s = raw_args.strip()
        if not s:
            args = {}
        else:
            try:
                parsed = json.loads(s)
            except json.JSONDecodeError as exc:
                return None, f"invalid JSON arguments for {name}: {exc}"
            if not isinstance(parsed, dict):
                return None, f"arguments for {name} must be a JSON object"
            args = parsed
    else:
        args = {}

    frame: dict[str, Any] = {"t": "tool", "id": str(tc_id or "tc_1")[:32], "name": name}

    if name == "run_shell":
        cmd = str(args.get("cmd", "")).strip()
        if not cmd:
            return None, "run_shell missing required 'cmd'"
        frame["cmd"] = cmd[:1024]
    elif name == "read_file":
        path = str(args.get("path", "")).strip()
        if not path:
            return None, "read_file missing required 'path'"
        frame["path"] = path[:256]
        try:
            start = max(1, int(args.get("start", 1)))
        except (TypeError, ValueError):
            start = 1
        try:
            lines = max(1, min(200, int(args.get("lines", 80))))
        except (TypeError, ValueError):
            lines = 80
        frame["start"] = start
        frame["lines"] = lines
    elif name == "write_file":
        path = str(args.get("path", "")).strip()
        if not path:
            return None, "write_file missing required 'path'"
        text = str(args.get("text", ""))
        frame["path"] = path[:256]
        frame["text"] = text
        if len(text) > 1000 or len(encode_ndjson_line(frame, 2049)) > 2048:
            return None, "write_file payload exceeds 1000-byte single-bank limit"
    elif name == "edit_file":
        path = str(args.get("path", "")).strip()
        old = str(args.get("old", ""))
        new = str(args.get("new", ""))
        if not path or not old:
            return None, "edit_file requires non-empty 'path' and 'old'"
        frame["path"] = path[:256]
        frame["old"] = old
        frame["new"] = new
        if len(old) > 1000 or len(new) > 500 or len(encode_ndjson_line(frame, 2049)) > 2048:
            return None, "edit_file payload exceeds single-bank limit"
    elif name == "list_dir":
        path = str(args.get("path", ".") or ".").strip()[:120]
        frame["path"] = path
        raw_flags = args.get("flags", "")
        if raw_flags:
            clean_fl, err = sanitize_flag_string(str(raw_flags), LS_ALLOWED_FLAGS)
            if err:
                return None, f"list_dir: {err}"
            if clean_fl:
                packed, perr = pack_ro_argv([clean_fl, "--", path])
                if perr:
                    return None, f"list_dir: {perr}"
                frame["s"] = packed
    elif name == "grep":
        pattern = str(args.get("pattern", ""))
        if not pattern:
            return None, "grep missing required 'pattern'"
        if len(pattern) > 256:
            return None, "grep pattern exceeds 256-byte limit"
        clean_fl, err = sanitize_flag_string(str(args.get("flags", "")), GREP_ALLOWED_FLAGS, default="-rn")
        if err:
            return None, f"grep: {err}"
        try:
            max_m = max(1, min(200, int(args.get("max", 40))))
        except (TypeError, ValueError):
            max_m = 40
        try:
            ctx = max(0, min(4, int(args.get("context", 0))))
        except (TypeError, ValueError):
            ctx = 0
        path = str(args.get("path", ".") or ".").strip()[:120]
        argv = [clean_fl, "-m", str(max_m)]
        if ctx > 0:
            argv.extend(["-C", str(ctx)])
        argv.extend(["-e", pattern, "--", path])
        packed, perr = pack_ro_argv(argv)
        if perr:
            return None, f"grep: {perr}"
        frame["path"] = path
        frame["s"] = packed
    elif name == "find":
        path = str(args.get("path", ".") or ".").strip()[:120]
        if path.startswith("-"):
            return None, "find path must not start with '-'"
        try:
            md = max(0, min(12, int(args.get("maxdepth", 4))))
        except (TypeError, ValueError):
            md = 4
        argv = [path, "-maxdepth", str(md)]
        ftype = str(args.get("type", "") or "").strip()
        if ftype:
            if len(ftype) != 1 or ftype not in FIND_ALLOWED_TYPES:
                return None, f"find: unsupported type '{ftype}' (use f, d, c, b, or p)"
            argv.extend(["-type", ftype])
        name_pat = str(args.get("name", "") or "").strip()[:120]
        if name_pat:
            argv.extend(["-iname" if args.get("iname") else "-name", name_pat])
        if args.get("empty"):
            argv.append("-empty")
        if args.get("ls"):
            argv.append("-ls")
        packed, perr = pack_ro_argv(argv)
        if perr:
            return None, f"find: {perr}"
        frame["path"] = path
        frame["s"] = packed
    elif name == "sed":
        script = str(args.get("script", "") or "")
        ok_sed, err_sed = validate_readonly_sed_script(script)
        if not ok_sed:
            return None, err_sed
        path = str(args.get("path", "") or "").strip()[:120]
        if not path or path.startswith("-"):
            return None, "sed requires a valid non-flag 'path'"
        argv = (["-n"] if args.get("quiet") else []) + ["-e", script, path]
        packed, perr = pack_ro_argv(argv)
        if perr:
            return None, f"sed: {perr}"
        frame["path"] = path
        frame["s"] = packed
    elif name == "awk":
        script = str(args.get("script", "") or "")
        ok_awk, err_awk = validate_readonly_awk_script(script)
        if not ok_awk:
            return None, err_awk
        path = str(args.get("path", "") or "").strip()[:120]
        if not path or path.startswith("-"):
            return None, "awk requires a valid non-flag 'path'"
        argv = ["-S"]
        fs = str(args.get("fs", "") or "")
        if fs:
            if len(fs) > 16:
                return None, "awk fs exceeds 16-byte limit"
            argv.extend(["-F", fs])
        argv.extend(["--", script, path])
        packed, perr = pack_ro_argv(argv)
        if perr:
            return None, f"awk: {perr}"
        frame["path"] = path
        frame["s"] = packed
    elif name == "sys_info":
        pass

    return frame, None


@dataclasses.dataclass
class AIProxyConfig:
    provider: str = "openrouter"
    openrouter_api_key: str = ""
    openrouter_model: str = DEFAULT_OPENROUTER_MODEL
    ollama_host: str = DEFAULT_OLLAMA_HOST
    ollama_model: str = DEFAULT_OLLAMA_MODEL
    openai_base_url: str = DEFAULT_OPENAI_BASE_URL
    openai_api_key: str = ""
    openai_model: str = DEFAULT_OPENAI_MODEL
    proxy_host: str = DEFAULT_HOST
    proxy_port: int = DEFAULT_PORT
    max_tool_steps: int = 8
    max_history_chars: int = 48000
    env_path: Path = DEFAULT_ENV_PATH
    mock: bool = False

    @classmethod
    def load(
        cls,
        env_path: Optional[Path] = None,
        environ: Optional[dict[str, str]] = None,
    ) -> "AIProxyConfig":
        ep = Path(env_path) if env_path is not None else DEFAULT_ENV_PATH
        file_vars = parse_env_file(ep)
        env = environ if environ is not None else os.environ

        def get(key: str, default: str = "") -> str:
            v = env.get(key)
            if v is not None and v != "":
                return v.strip()
            fv = file_vars.get(key)
            if fv is not None and fv != "":
                return fv.strip()
            return default

        def get_int(key: str, default: int) -> int:
            raw = get(key, "")
            try:
                return int(raw) if raw else default
            except ValueError:
                return default

        provider = get("AI_PROVIDER", "openrouter").lower()
        if provider not in ("openrouter", "ollama", "openai"):
            provider = "openrouter"

        return cls(
            provider=provider,
            openrouter_api_key=get("OPENROUTER_API_KEY", ""),
            openrouter_model=get("OPENROUTER_MODEL", DEFAULT_OPENROUTER_MODEL),
            ollama_host=get("OLLAMA_HOST", DEFAULT_OLLAMA_HOST).rstrip("/"),
            ollama_model=get("OLLAMA_MODEL", DEFAULT_OLLAMA_MODEL),
            openai_base_url=get("OPENAI_BASE_URL", DEFAULT_OPENAI_BASE_URL).rstrip("/"),
            openai_api_key=get("OPENAI_API_KEY", ""),
            openai_model=get("OPENAI_MODEL", DEFAULT_OPENAI_MODEL),
            proxy_host=get("AI_PROXY_HOST", DEFAULT_HOST),
            proxy_port=get_int("AI_PROXY_PORT", DEFAULT_PORT),
            max_tool_steps=max(1, get_int("AI_MAX_TOOL_STEPS", 8)),
            max_history_chars=max(2048, get_int("AI_MAX_HISTORY_CHARS", 48000)),
            env_path=ep,
        )

    def save(self) -> None:
        self.env_path.parent.mkdir(parents=True, exist_ok=True)
        lines = [
            "# AIM-65 NEO FUZIX AI Proxy configuration (host-only — never copy to SD card)",
            f"AI_PROVIDER={self.provider}",
            f"OPENROUTER_API_KEY={self.openrouter_api_key}",
            f"OPENROUTER_MODEL={self.openrouter_model}",
            f"OLLAMA_HOST={self.ollama_host}",
            f"OLLAMA_MODEL={self.ollama_model}",
            f"OPENAI_BASE_URL={self.openai_base_url}",
            f"OPENAI_API_KEY={self.openai_api_key}",
            f"OPENAI_MODEL={self.openai_model}",
            f"AI_PROXY_PORT={self.proxy_port}",
            f"AI_MAX_TOOL_STEPS={self.max_tool_steps}",
            f"AI_MAX_HISTORY_CHARS={self.max_history_chars}",
            "",
        ]
        tmp = self.env_path.with_name(f".{self.env_path.name}.{os.getpid()}.tmp")
        fd = os.open(str(tmp), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        try:
            os.write(fd, "\n".join(lines).encode("utf-8"))
        finally:
            os.close(fd)
        try:
            os.chmod(str(tmp), 0o600)
        except OSError:
            pass
        os.replace(str(tmp), str(self.env_path))

    def needs_key(self, provider: Optional[str] = None) -> bool:
        if self.mock:
            return False
        p = (provider or self.provider).lower()
        if p == "openrouter":
            return not bool(self.openrouter_api_key.strip())
        if p == "openai":
            return not bool(self.openai_api_key.strip())
        return False

    def active_model(self, provider: Optional[str] = None) -> str:
        p = (provider or self.provider).lower()
        if p == "ollama":
            return self.ollama_model
        if p == "openai":
            return self.openai_model
        return self.openrouter_model

    def endpoint_and_headers(self, provider: Optional[str] = None) -> tuple[str, dict[str, str]]:
        p = (provider or self.provider).lower()
        headers = {
            "Content-Type": "application/json",
            "Accept": "text/event-stream",
            "Accept-Encoding": "identity",
            "User-Agent": "AIM65-NEO-FUZIX-AI/1.0",
        }
        if p == "openrouter":
            if self.openrouter_api_key:
                headers["Authorization"] = f"Bearer {self.openrouter_api_key}"
            headers["HTTP-Referer"] = "https://aim65.caliviaconsult.com"
            headers["X-Title"] = "AIM-65 NEO FUZIX"
            return OPENROUTER_URL, headers
        if p == "ollama":
            base = self.ollama_host.rstrip("/")
            if not base.endswith("/v1/chat/completions"):
                if base.endswith("/v1"):
                    base = f"{base}/chat/completions"
                else:
                    base = f"{base}/v1/chat/completions"
            return base, headers
        base = self.openai_base_url.rstrip("/")
        if not base.endswith("/chat/completions"):
            base = f"{base}/chat/completions"
        if self.openai_api_key:
            headers["Authorization"] = f"Bearer {self.openai_api_key}"
        return base, headers

    def public_dict(self) -> dict[str, Any]:
        return {
            "provider": self.provider,
            "model": self.active_model(),
            "needs_key": self.needs_key(),
            "has_openrouter_key": bool(self.openrouter_api_key),
            "openrouter_key_hint": mask_key(self.openrouter_api_key),
            "openrouter_model": self.openrouter_model,
            "ollama_host": self.ollama_host,
            "ollama_model": self.ollama_model,
            "openai_base_url": self.openai_base_url,
            "has_openai_key": bool(self.openai_api_key),
            "openai_key_hint": mask_key(self.openai_api_key),
            "openai_model": self.openai_model,
            "proxy_host": self.proxy_host,
            "proxy_port": self.proxy_port,
            "max_tool_steps": self.max_tool_steps,
            "mock": self.mock,
            "env_path": str(self.env_path),
        }


class UpstreamError(Exception):
    def __init__(self, code: int, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


def _format_rate_limit_message(status: int, headers: Any, body: str) -> str:
    retry_after = ""
    reset_hdr = ""
    if headers is not None:
        retry_after = headers.get("Retry-After") or ""
        reset_hdr = headers.get("X-RateLimit-Reset") or ""

    wait_hint = ""
    if retry_after:
        wait_hint = f" Retry after {retry_after}s."
    elif reset_hdr:
        try:
            ts = float(reset_hdr)
            if ts > 1e12:
                ts /= 1000.0
            rem = max(0, int(ts - time.time()))
            if rem >= 60:
                wait_hint = f" Resets in ~{rem // 60}m."
            elif rem > 0:
                wait_hint = f" Resets in {rem}s."
        except ValueError:
            pass

    detail = ""
    try:
        parsed = json.loads(body)
        if isinstance(parsed, dict):
            err = parsed.get("error")
            if isinstance(err, dict) and err.get("message"):
                detail = str(err["message"])
            elif isinstance(err, str):
                detail = err
    except Exception:
        detail = body.strip()[:160]

    if status == 429:
        base = "Rate limit reached."
        if detail:
            base = f"Rate limit: {detail[:140]}"
        return f"{base}{wait_hint} Try /model ollama or wait."
    if status in (401, 403):
        return f"Authentication failed ({status}). Check your API key in Web Terminal AI settings."
    if status == 503:
        return f"Upstream free model busy (503). Retry shortly or try /model ollama."
    return f"HTTP {status}: {detail[:180] or 'upstream request failed'}"


def _stream_http_sse_blocking(
    url: str,
    headers: dict[str, str],
    payload: dict[str, Any],
    out_q: "queue.Queue[tuple[str, Any]]",
    cancel_ev: threading.Event,
    timeout: float = 90.0,
) -> None:
    """Blocking HTTP/HTTPS SSE reader run inside a background worker thread."""
    parsed = urllib.parse.urlsplit(url)
    is_https = parsed.scheme.lower() == "https"
    host = parsed.hostname or "127.0.0.1"
    port = parsed.port or (443 if is_https else 80)
    path = parsed.path or "/"
    if parsed.query:
        path = f"{path}?{parsed.query}"

    conn: Optional[http.client.HTTPConnection] = None
    try:
        if is_https:
            ctx = ssl.create_default_context()
            conn = http.client.HTTPSConnection(host, port, timeout=timeout, context=ctx)
        else:
            conn = http.client.HTTPConnection(host, port, timeout=timeout)

        body_bytes = json.dumps(payload, separators=(",", ":")).encode("utf-8")
        req_headers = dict(headers)
        req_headers["Content-Length"] = str(len(body_bytes))
        conn.request("POST", path, body=body_bytes, headers=req_headers)
        resp = conn.getresponse()

        if resp.status >= 400:
            err_body = resp.read(4096).decode("utf-8", errors="replace")
            msg = _format_rate_limit_message(resp.status, resp.headers, err_body)
            out_q.put(("err", (resp.status, msg)))
            return

        ctype = (resp.getheader("Content-Type") or "").lower()
        if "text/event-stream" not in ctype and "application/json" in ctype:
            # Non-streaming JSON fallback (some providers ignore stream=true)
            raw_json = resp.read(262144).decode("utf-8", errors="replace")
            out_q.put(("full_json", json.loads(raw_json)))
            return

        # Read SSE line-by-line (http.client handles Transfer-Encoding: chunked transparently)
        while not cancel_ev.is_set():
            raw_line = resp.readline()
            if not raw_line:
                break
            line = raw_line.decode("utf-8", errors="replace").strip()
            if not line or line.startswith(":"):
                continue
            if not line.startswith("data:"):
                continue
            data_str = line[5:].strip()
            if data_str == "[DONE]":
                break
            try:
                chunk = json.loads(data_str)
            except json.JSONDecodeError:
                continue
            out_q.put(("chunk", chunk))

        if cancel_ev.is_set():
            out_q.put(("cancelled", None))
        else:
            out_q.put(("eof", None))
    except Exception as exc:
        if cancel_ev.is_set():
            out_q.put(("cancelled", None))
        else:
            out_q.put(("err", (502, f"Upstream connection error: {exc}")))
    finally:
        if conn is not None:
            try:
                conn.close()
            except Exception:
                pass


class AISession:
    """Per-TCP-connection session speaking NEO-AI v1 NDJSON to /bin/ai."""

    def __init__(
        self,
        server: "AIProxyServer",
        reader: asyncio.StreamReader,
        writer: asyncio.StreamWriter,
    ):
        self.server = server
        self.reader = reader
        self.writer = writer
        self.mode: str = "chat"
        self.provider: str = server.config.provider
        self.model: str = server.config.active_model(self.provider)
        self.cols: int = 80
        self.cwd: str = "/root"
        self.show_think: bool = False
        self.agent_md: str = ""
        self.agent_md_path: str = "/etc/Agent.md"
        self.messages: list[dict[str, Any]] = []
        self.total_in_tok: int = 0
        self.total_out_tok: int = 0
        self.turns: int = 0
        self.tool_steps_in_turn: int = 0
        self.pending_tool_ids: list[str] = []
        self._active_task: Optional[asyncio.Task[None]] = None
        self._cancel_ev: Optional[threading.Event] = None
        self._write_lock = asyncio.Lock()
        self._closed = False

    async def send(self, obj: dict[str, Any]) -> None:
        if self._closed:
            return
        data = encode_ndjson_line(obj)
        async with self._write_lock:
            if self._closed:
                return
            self.writer.write(data)
            await self.writer.drain()

    def _history_chars(self) -> int:
        total = 0
        for m in self.messages:
            c = m.get("content")
            if isinstance(c, str):
                total += len(c)
            if "tool_calls" in m:
                total += len(json.dumps(m["tool_calls"]))
        return total

    def compact_history(self, target_chars: Optional[int] = None) -> int:
        """Drop oldest complete turn groups until history fits within target_chars."""
        limit = target_chars if target_chars is not None else self.server.config.max_history_chars
        dropped = 0
        while self._history_chars() > limit and len(self.messages) > 2:
            # Drop the oldest message; if we drop an assistant tool_call, drop its matching tool replies too
            first = self.messages.pop(0)
            dropped += 1
            while self.messages and self.messages[0].get("role") == "tool":
                self.messages.pop(0)
                dropped += 1
            if first.get("role") == "user" and self.messages and self.messages[0].get("role") == "assistant":
                # Keep user/assistant pairs aligned when trimming
                nxt = self.messages.pop(0)
                dropped += 1
                if nxt.get("tool_calls"):
                    while self.messages and self.messages[0].get("role") == "tool":
                        self.messages.pop(0)
                        dropped += 1
        # Never leave a dangling 'tool' message at index 0
        while self.messages and self.messages[0].get("role") == "tool":
            self.messages.pop(0)
            dropped += 1
        return dropped

    def _build_api_messages(self) -> list[dict[str, Any]]:
        sys_txt = SYSTEM_PROMPT_AGENT if self.mode == "agent" else SYSTEM_PROMPT_CHAT
        if self.mode == "agent" and self.agent_md:
            sys_txt += f"\n\n--- Agent System Guide ({self.agent_md_path}) ---\n{self.agent_md}"
        sys_txt += f"\nCurrent working directory on FUZIX: {self.cwd}. Terminal width: {self.cols} cols."
        return [{"role": "system", "content": sys_txt}] + list(self.messages)

    async def _cancel_active(self) -> None:
        if self._cancel_ev is not None:
            self._cancel_ev.set()
        if self._active_task is not None and not self._active_task.done():
            self._active_task.cancel()
            try:
                await self._active_task
            except (asyncio.CancelledError, Exception):
                pass
        self._active_task = None
        self._cancel_ev = None

    async def run(self) -> None:
        try:
            while not self._closed:
                try:
                    raw = await self.reader.readline()
                except (ConnectionResetError, BrokenPipeError):
                    break
                if not raw:
                    break
                if len(raw) > MAX_LINE_BYTES * 2:
                    await self.send({"t": "err", "code": 413, "s": "Request line too long."})
                    continue
                line = raw.decode("utf-8", errors="replace").strip()
                if not line:
                    continue
                try:
                    msg = json.loads(line)
                except json.JSONDecodeError:
                    await self.send({"t": "err", "code": 400, "s": "Malformed JSON frame."})
                    continue
                if not isinstance(msg, dict):
                    await self.send({"t": "err", "code": 400, "s": "Frame must be a JSON object."})
                    continue
                await self._dispatch(msg)
        finally:
            self._closed = True
            await self._cancel_active()
            try:
                self.writer.close()
                await self.writer.wait_closed()
            except Exception:
                pass

    async def _dispatch(self, msg: dict[str, Any]) -> None:
        mtype = str(msg.get("t", ""))

        if mtype == "cancel":
            await self._cancel_active()
            await self.send({"t": "info", "s": "Generation cancelled."})
            return

        if mtype == "bye":
            await self._cancel_active()
            self._closed = True
            return

        if mtype == "hello":
            mode = str(msg.get("mode", "chat")).lower()
            self.mode = "agent" if mode == "agent" else "chat"
            self.cols = max(40, min(200, int(msg.get("cols", 80) or 80)))
            self.cwd = str(msg.get("cwd", "/root") or "/root")[:256]
            self.show_think = bool(msg.get("think", False))

            # Sync with latest server config (in case user updated key in Web UI)
            self.provider = self.server.config.provider
            req_model = str(msg.get("model", "default") or "default").strip()
            if req_model and req_model != "default":
                self._apply_model_spec(req_model)
            else:
                self.model = self.server.config.active_model(self.provider)

            needs_key = self.server.config.needs_key(self.provider)
            if needs_key:
                await self.server.notify_key_needed("hello")

            await self.send({
                "t": "ready",
                "v": PROTOCOL_VERSION,
                "provider": "mock" if self.server.config.mock else self.provider,
                "model": self.model,
                "mode": self.mode,
                "key_ok": not needs_key,
            })
            return

        if mtype == "cmd":
            await self._handle_cmd(msg)
            return

        if mtype == "user":
            await self._cancel_active()
            text = str(msg.get("text", "")).strip()
            if not text:
                await self.send({"t": "err", "code": 400, "s": "Empty prompt."})
                return
            self.tool_steps_in_turn = 0
            self.pending_tool_ids = []
            self.turns += 1
            self.messages.append({"role": "user", "content": text})
            self._start_turn()
            return

        if mtype == "tool_res":
            tc_id = str(msg.get("id", ""))
            ok = bool(msg.get("ok", True))
            rc = int(msg.get("rc", 0) or 0)
            out = str(msg.get("out", ""))
            content = out if ok else f"[error rc={rc}] {out}"
            if not content:
                content = f"(exit code {rc})"
            self.messages.append({
                "role": "tool",
                "tool_call_id": tc_id,
                "content": content[:4096],
            })
            if tc_id in self.pending_tool_ids:
                self.pending_tool_ids.remove(tc_id)
            if not self.pending_tool_ids:
                self._start_turn()
            return

        await self.send({"t": "err", "code": 400, "s": f"Unknown message type: {mtype}"})

    def _apply_model_spec(self, spec: str) -> None:
        """Accept 'ollama', 'ollama:<model>', 'openrouter:<model>', 'openai:<model>', or raw model slug."""
        s = spec.strip()
        low = s.lower()
        if low == "ollama":
            self.provider = "ollama"
            self.model = self.server.config.ollama_model
            return
        if low.startswith("ollama:"):
            self.provider = "ollama"
            self.model = s.split(":", 1)[1].strip() or self.server.config.ollama_model
            return
        if low == "openrouter":
            self.provider = "openrouter"
            self.model = self.server.config.openrouter_model
            return
        if low.startswith("openrouter:"):
            self.provider = "openrouter"
            self.model = s.split(":", 1)[1].strip() or self.server.config.openrouter_model
            return
        if low.startswith("openai:"):
            self.provider = "openai"
            self.model = s.split(":", 1)[1].strip() or self.server.config.openai_model
            return
        self.model = s

    async def _handle_cmd(self, msg: dict[str, Any]) -> None:
        op = str(msg.get("op", "")).lower().strip()
        arg = str(msg.get("arg", "")).strip()

        if op == "clear":
            await self._cancel_active()
            self.messages.clear()
            self.pending_tool_ids.clear()
            self.tool_steps_in_turn = 0
            await self.send({"t": "info", "s": "History cleared (0 messages)."})
        elif op == "compact":
            dropped = self.compact_history(target_chars=self.server.config.max_history_chars // 2)
            await self.send({
                "t": "info",
                "s": f"Compacted history: dropped {dropped} msgs, {len(self.messages)} remaining ({self._history_chars()} chars).",
            })
        elif op == "model":
            if arg:
                self._apply_model_spec(arg)
            await self.send({
                "t": "info",
                "s": f"Active backend: {self.provider} / {self.model}",
            })
        elif op == "mode":
            if arg.lower() in ("agent", "on", "1"):
                self.mode = "agent"
            elif arg.lower() in ("chat", "off", "0"):
                self.mode = "chat"
            await self.send({"t": "info", "s": f"Mode: {self.mode}"})
        elif op == "cwd":
            if arg:
                self.cwd = arg[:256]
            await self.send({"t": "info", "s": f"CWD: {self.cwd}"})
        elif op == "ctx_reset":
            self.agent_md = ""
            self.agent_md_path = arg[:120] or "/etc/Agent.md"
            await self.send({"t": "info", "s": f"Receiving agent context: {self.agent_md_path}"})
        elif op == "ctx_add":
            raw_arg = str(msg.get("arg", ""))
            if raw_arg and len(self.agent_md) < 16384:
                self.agent_md += raw_arg[: 16384 - len(self.agent_md)]
            await self.send({"t": "info", "s": f"ctx +{len(raw_arg)}B"})
        elif op == "ctx_done":
            await self.send({"t": "info", "s": f"Loaded {self.agent_md_path} ({len(self.agent_md)}B)"})
        elif op == "status":
            needs = self.server.config.needs_key(self.provider)
            key_state = "MISSING KEY" if needs else "OK"
            ctx_state = f"{self.agent_md_path}({len(self.agent_md)}B)" if self.agent_md else "none"
            await self.send({
                "t": "info",
                "s": (
                    f"provider={self.provider} model={self.model} mode={self.mode} "
                    f"key={key_state} msgs={len(self.messages)} "
                    f"tok={self.total_in_tok}+{self.total_out_tok} ctx={ctx_state}"
                ),
            })
        else:
            await self.send({"t": "err", "code": 400, "s": f"Unknown command: {op}"})

    def _start_turn(self) -> None:
        self._cancel_ev = threading.Event()
        self._active_task = asyncio.create_task(self._run_completion(self._cancel_ev))

    async def _run_completion(self, cancel_ev: threading.Event) -> None:
        t0 = time.monotonic()
        try:
            self.compact_history()

            # Check for missing key before touching upstream
            if self.server.config.needs_key(self.provider):
                await self.server.notify_key_needed("user")
                await self.send({
                    "t": "err",
                    "code": 401,
                    "s": (
                        f"No {self.provider} API key configured. Enter your key in the "
                        f"Web Terminal AI dialog (or run /model ollama)."
                    ),
                })
                return

            if self.server.config.mock:
                await self._run_mock_completion(cancel_ev, t0)
                return

            await self._run_http_completion(cancel_ev, t0)
        except asyncio.CancelledError:
            cancel_ev.set()
            raise
        except Exception as exc:
            await self.send({"t": "err", "code": 500, "s": f"Proxy error: {exc}"})

    async def _run_mock_completion(self, cancel_ev: threading.Event, t0: float) -> None:
        """Deterministic built-in mock responder for offline CI & 65C816 simulator tests."""
        last_user = ""
        for m in reversed(self.messages):
            if m.get("role") == "user":
                last_user = str(m.get("content", ""))
                break

        last_msg = self.messages[-1] if self.messages else {}

        if "__MOCK_429__" in last_user:
            await self.send({
                "t": "err",
                "code": 429,
                "s": "Rate limit reached (50/day). Retry after 60s. Try /model ollama or wait.",
            })
            return

        if "__MOCK_SLOW__" in last_user:
            for i in range(40):
                if cancel_ev.is_set():
                    return
                await self.send({"t": "delta", "s": f"tok{i} "})
                await asyncio.sleep(0.05)
            self.messages.append({"role": "assistant", "content": "slow done"})
            await self.send({"t": "done", "in_tok": 10, "out_tok": 40, "ms": int((time.monotonic() - t0) * 1000), "model": "mock/slow"})
            return

        if self.mode == "agent" and "__MOCK_READONLY_FUZIX__" in last_user:
            # Exercises all 5 read-only execv tools natively on FUZIX WITHOUT -y:
            # list_dir(-laF) -> grep(-n) -> find(-maxdepth 1) -> sed(-n 1p) -> awk(-S -F:)
            steps = [
                ("tc_rf_1", "list_dir", {"path": "/etc", "flags": "-laF"}),
                ("tc_rf_2", "grep",     {"pattern": "root", "path": "/etc/passwd", "flags": "-n", "max": 5}),
                ("tc_rf_3", "find",     {"path": "/bin", "name": "awk", "maxdepth": 1}),
                ("tc_rf_4", "sed",      {"script": "1p", "path": "/etc/passwd", "quiet": True}),
                ("tc_rf_5", "awk",      {"script": "$3 == 0 { print $1 }", "path": "/etc/passwd", "fs": ":"}),
            ]
            next_idx = 0
            if last_msg.get("role") == "tool":
                last_id = str(last_msg.get("tool_call_id", ""))
                for idx, (tid, _nm, _ar) in enumerate(steps):
                    if tid == last_id:
                        next_idx = idx + 1
                        break
            if next_idx < len(steps):
                tc_id, tname, targs = steps[next_idx]
                tool_call = {
                    "id": tc_id,
                    "type": "function",
                    "function": {"name": tname, "arguments": json.dumps(targs)},
                }
                self.messages.append({"role": "assistant", "content": "", "tool_calls": [tool_call]})
                self.tool_steps_in_turn += 1
                self.pending_tool_ids = [tc_id]
                frame, _ = flatten_tool_call(tc_id, tname, targs)
                await self.send(frame)
                return

            outputs: dict[str, str] = {}
            for m in self.messages:
                if m.get("role") == "tool":
                    outputs[str(m.get("tool_call_id", ""))] = str(m.get("content", ""))
            ok1 = 1 if "passwd" in outputs.get("tc_rf_1", "") else 0
            ok2 = 1 if "root" in outputs.get("tc_rf_2", "") else 0
            ok3 = 1 if "/bin/awk" in outputs.get("tc_rf_3", "") else 0
            ok4 = 1 if outputs.get("tc_rf_4", "").strip() else 0
            ok5 = 1 if outputs.get("tc_rf_5", "").strip() == "root" else 0
            reply = f"READONLY_FUZIX_VERIFIED: ls={ok1} grep={ok2} find={ok3} sed={ok4} awk={ok5}"
            for ch in chunk_delta_text(reply, max_chars=24):
                await self.send({"t": "delta", "s": ch})
            self.messages.append({"role": "assistant", "content": reply})
            self.total_in_tok += 56
            self.total_out_tok += 18
            await self.send({
                "t": "done",
                "in_tok": 56,
                "out_tok": 18,
                "ms": int((time.monotonic() - t0) * 1000),
                "model": "mock/readonly-fuzix",
            })
            return

        if self.mode == "agent" and "__MOCK_READONLY_TOOLS__" in last_user:
            # Exercises all 4 read-only execv tools sequentially WITHOUT requiring -y:
            # list_dir(-laF) -> grep(-n) -> find(-maxdepth 1) -> sed(-n 1p)
            steps = [
                ("tc_ro_1", "list_dir", {"path": "/", "flags": "-laF"}),
                ("tc_ro_2", "grep",     {"pattern": "root", "path": "/etc/passwd", "flags": "-n", "max": 5}),
                ("tc_ro_3", "find",     {"path": "/bin", "name": "ls", "maxdepth": 1}),
                ("tc_ro_4", "sed",      {"script": "1p", "path": "/etc/passwd", "quiet": True}),
            ]
            next_idx = 0
            if last_msg.get("role") == "tool":
                last_id = str(last_msg.get("tool_call_id", ""))
                for idx, (tid, _nm, _ar) in enumerate(steps):
                    if tid == last_id:
                        next_idx = idx + 1
                        break
            if next_idx < len(steps):
                tc_id, tname, targs = steps[next_idx]
                tool_call = {
                    "id": tc_id,
                    "type": "function",
                    "function": {"name": tname, "arguments": json.dumps(targs)},
                }
                self.messages.append({"role": "assistant", "content": "", "tool_calls": [tool_call]})
                self.tool_steps_in_turn += 1
                self.pending_tool_ids = [tc_id]
                frame, _ = flatten_tool_call(tc_id, tname, targs)
                await self.send(frame)
                return

            outputs: dict[str, str] = {}
            for m in self.messages:
                if m.get("role") == "tool":
                    outputs[str(m.get("tool_call_id", ""))] = str(m.get("content", ""))
            ok1 = 1 if ("total " in outputs.get("tc_ro_1", "") and "./" in outputs.get("tc_ro_1", "")) else 0
            ok2 = 1 if "root" in outputs.get("tc_ro_2", "") else 0
            ok3 = 1 if "/bin/ls" in outputs.get("tc_ro_3", "") else 0
            ok4 = 1 if outputs.get("tc_ro_4", "").strip() else 0
            reply = f"READONLY_TOOLS_VERIFIED: ls={ok1} grep={ok2} find={ok3} sed={ok4}"
            for ch in chunk_delta_text(reply, max_chars=24):
                await self.send({"t": "delta", "s": ch})
            self.messages.append({"role": "assistant", "content": reply})
            self.total_in_tok += 48
            self.total_out_tok += 14
            await self.send({
                "t": "done",
                "in_tok": 48,
                "out_tok": 14,
                "ms": int((time.monotonic() - t0) * 1000),
                "model": "mock/readonly-tools",
            })
            return

        if self.mode == "agent" and "__MOCK_FULL_TOOLS__" in last_user:
            # Exercises all 6 POSIX tools sequentially:
            # write_file -> edit_file -> read_file -> list_dir -> sys_info -> run_shell
            steps = [
                ("tc_ft_1", "write_file", {"path": "/tmp/ai_demo.sh", "text": "echo OLD_VAL=6\n"}),
                ("tc_ft_2", "edit_file",  {"path": "/tmp/ai_demo.sh", "old": "OLD_VAL=6", "new": "RESULT=`expr 6 '*' 7`; echo RESULT=$RESULT"}),
                ("tc_ft_3", "read_file",  {"path": "/tmp/ai_demo.sh", "start": 1, "lines": 10}),
                ("tc_ft_4", "list_dir",   {"path": "/tmp"}),
                ("tc_ft_5", "sys_info",   {}),
                ("tc_ft_6", "run_shell",  {"cmd": "sh /tmp/ai_demo.sh"}),
            ]
            next_idx = 0
            if last_msg.get("role") == "tool":
                last_id = str(last_msg.get("tool_call_id", ""))
                for idx, (tid, _nm, _ar) in enumerate(steps):
                    if tid == last_id:
                        next_idx = idx + 1
                        break
            if next_idx < len(steps):
                tc_id, tname, targs = steps[next_idx]
                tool_call = {
                    "id": tc_id,
                    "type": "function",
                    "function": {"name": tname, "arguments": json.dumps(targs)},
                }
                self.messages.append({"role": "assistant", "content": "", "tool_calls": [tool_call]})
                self.tool_steps_in_turn += 1
                self.pending_tool_ids = [tc_id]
                frame, _ = flatten_tool_call(tc_id, tname, targs)
                await self.send(frame)
                return

            tool_out = str(last_msg.get("content", "")).strip()
            reply = f"FULL_TOOLS_VERIFIED: {tool_out}"
            for ch in chunk_delta_text(reply, max_chars=24):
                await self.send({"t": "delta", "s": ch})
            self.messages.append({"role": "assistant", "content": reply})
            self.total_in_tok += 64
            self.total_out_tok += 16
            await self.send({
                "t": "done",
                "in_tok": 64,
                "out_tok": 16,
                "ms": int((time.monotonic() - t0) * 1000),
                "model": "mock/full-tools",
            })
            return

        if self.mode == "agent" and "__MOCK_AGENT__" in last_user:
            # Multi-step scripted agent flow: write_file -> run_shell -> final answer
            if last_msg.get("role") == "user":
                tc_id = "tc_mock_1"
                tool_call = {
                    "id": tc_id,
                    "type": "function",
                    "function": {
                        "name": "write_file",
                        "arguments": json.dumps({"path": "/tmp/ai_hi.txt", "text": "HELLO FROM 65C816 AGENT\n"}),
                    },
                }
                self.messages.append({"role": "assistant", "content": "", "tool_calls": [tool_call]})
                self.tool_steps_in_turn += 1
                self.pending_tool_ids = [tc_id]
                frame, _ = flatten_tool_call(tc_id, "write_file", tool_call["function"]["arguments"])
                await self.send(frame)
                return

            if last_msg.get("role") == "tool" and last_msg.get("tool_call_id") == "tc_mock_1":
                tc_id = "tc_mock_2"
                tool_call = {
                    "id": tc_id,
                    "type": "function",
                    "function": {
                        "name": "run_shell",
                        "arguments": json.dumps({"cmd": "cat /tmp/ai_hi.txt"}),
                    },
                }
                self.messages.append({"role": "assistant", "content": "", "tool_calls": [tool_call]})
                self.tool_steps_in_turn += 1
                self.pending_tool_ids = [tc_id]
                frame, _ = flatten_tool_call(tc_id, "run_shell", tool_call["function"]["arguments"])
                await self.send(frame)
                return

            tool_out = str(last_msg.get("content", "")).strip()
            reply = f"Verified agent output: {tool_out}"
            for ch in chunk_delta_text(reply, max_chars=16):
                await self.send({"t": "delta", "s": ch})
            self.messages.append({"role": "assistant", "content": reply})
            self.total_in_tok += 32
            self.total_out_tok += 12
            await self.send({
                "t": "done",
                "in_tok": 32,
                "out_tok": 12,
                "ms": int((time.monotonic() - t0) * 1000),
                "model": "mock/agent",
            })
            return

        # Standard streamed chat echo
        reply = f"AIM-65 NEO mock reply ({self.model}): {last_user}"
        for ch in chunk_delta_text(reply, max_chars=24):
            if cancel_ev.is_set():
                return
            await self.send({"t": "delta", "s": ch})
            await asyncio.sleep(0.005)
        self.messages.append({"role": "assistant", "content": reply})
        in_tok = max(1, len(last_user) // 4)
        out_tok = max(1, len(reply) // 4)
        self.total_in_tok += in_tok
        self.total_out_tok += out_tok
        await self.send({
            "t": "done",
            "in_tok": in_tok,
            "out_tok": out_tok,
            "ms": int((time.monotonic() - t0) * 1000),
            "model": f"mock/{self.model}",
        })

    async def _run_http_completion(self, cancel_ev: threading.Event, t0: float) -> None:
        url, headers = self.server.config.endpoint_and_headers(self.provider)
        payload: dict[str, Any] = {
            "model": self.model,
            "messages": self._build_api_messages(),
            "stream": True,
        }
        if self.mode == "agent" and self.tool_steps_in_turn < self.server.config.max_tool_steps:
            payload["tools"] = AGENT_TOOLS
            payload["tool_choice"] = "auto"

        out_q: "queue.Queue[tuple[str, Any]]" = queue.Queue()
        worker = threading.Thread(
            target=_stream_http_sse_blocking,
            args=(url, headers, payload, out_q, cancel_ev),
            daemon=True,
        )
        worker.start()

        content_parts: list[str] = []
        tc_acc: dict[int, dict[str, str]] = {}
        resolved_model = self.model
        in_tok = 0
        out_tok = 0

        loop = asyncio.get_running_loop()
        while True:
            kind, item = await loop.run_in_executor(None, out_q.get)
            if kind == "cancelled":
                return
            if kind == "err":
                code, emsg = item
                await self.send({"t": "err", "code": int(code), "s": str(emsg)})
                return
            if kind == "eof":
                break
            if kind == "full_json":
                # Non-streaming response fallback
                resolved_model = str(item.get("model") or resolved_model)
                usage = item.get("usage") or {}
                in_tok = int(usage.get("prompt_tokens", 0) or 0)
                out_tok = int(usage.get("completion_tokens", 0) or 0)
                choices = item.get("choices") or []
                if choices:
                    msg_obj = choices[0].get("message") or {}
                    text = msg_obj.get("content") or ""
                    if text:
                        content_parts.append(text)
                        for ch in chunk_delta_text(text):
                            await self.send({"t": "delta", "s": ch})
                    for idx, tc in enumerate(msg_obj.get("tool_calls") or []):
                        fn = tc.get("function") or {}
                        tc_acc[idx] = {
                            "id": str(tc.get("id") or f"tc_{idx + 1}"),
                            "name": str(fn.get("name") or ""),
                            "arguments": str(fn.get("arguments") or ""),
                        }
                break

            if kind == "chunk":
                if item.get("model"):
                    resolved_model = str(item["model"])
                usage = item.get("usage")
                if isinstance(usage, dict):
                    in_tok = int(usage.get("prompt_tokens", in_tok) or in_tok)
                    out_tok = int(usage.get("completion_tokens", out_tok) or out_tok)
                choices = item.get("choices") or []
                if not choices:
                    continue
                delta = choices[0].get("delta") or {}

                # Optional reasoning/thinking tokens (suppressed by default)
                reasoning = delta.get("reasoning") or delta.get("reasoning_content")
                if reasoning and self.show_think:
                    for ch in chunk_delta_text(str(reasoning)):
                        await self.send({"t": "think", "s": ch})

                txt = delta.get("content")
                if txt:
                    s_txt = str(txt)
                    content_parts.append(s_txt)
                    for ch in chunk_delta_text(s_txt):
                        await self.send({"t": "delta", "s": ch})

                for tc in delta.get("tool_calls") or []:
                    idx = int(tc.get("index", 0) or 0)
                    slot = tc_acc.setdefault(idx, {"id": "", "name": "", "arguments": ""})
                    if tc.get("id"):
                        slot["id"] = str(tc["id"])
                    fn = tc.get("function") or {}
                    if fn.get("name"):
                        slot["name"] += str(fn["name"])
                    if fn.get("arguments"):
                        slot["arguments"] += str(fn["arguments"])

        if cancel_ev.is_set():
            return

        full_text = "".join(content_parts)
        self.total_in_tok += in_tok
        self.total_out_tok += out_tok

        # Emit flattened tool calls if present
        if tc_acc:
            ordered_tcs = [tc_acc[k] for k in sorted(tc_acc)]
            api_tcs = []
            frames_to_send = []
            for idx, tc in enumerate(ordered_tcs):
                tc_id = tc["id"] or f"tc_{self.tool_steps_in_turn + idx + 1}"
                frame, err = flatten_tool_call(tc_id, tc["name"], tc["arguments"])
                if err:
                    await self.send({"t": "err", "code": 422, "s": f"Tool call rejected: {err}"})
                    return
                api_tcs.append({
                    "id": tc_id,
                    "type": "function",
                    "function": {"name": tc["name"], "arguments": tc["arguments"]},
                })
                frames_to_send.append(frame)

            if self.tool_steps_in_turn + len(frames_to_send) > self.server.config.max_tool_steps:
                await self.send({
                    "t": "err",
                    "code": 429,
                    "s": f"Reached max tool steps ({self.server.config.max_tool_steps}) for this turn.",
                })
                return

            self.messages.append({
                "role": "assistant",
                "content": full_text,
                "tool_calls": api_tcs,
            })
            self.tool_steps_in_turn += len(frames_to_send)
            self.pending_tool_ids = [f["id"] for f in frames_to_send]
            for frame in frames_to_send:
                await self.send(frame)
            return

        self.messages.append({"role": "assistant", "content": full_text})
        await self.send({
            "t": "done",
            "in_tok": in_tok,
            "out_tok": out_tok,
            "ms": int((time.monotonic() - t0) * 1000),
            "model": resolved_model,
        })


class AIProxyServer:
    """Asyncio TCP server hosting NEO-AI v1 NDJSON sessions on localhost."""

    def __init__(
        self,
        config: AIProxyConfig,
        on_key_needed: Optional[Callable[[str], Any]] = None,
    ):
        self.config = config
        self.on_key_needed = on_key_needed
        self._server: Optional[asyncio.AbstractServer] = None
        self.sessions: set[AISession] = set()
        self.prompt_seq: int = 0
        self.started: bool = False

    @property
    def port(self) -> int:
        if self._server and self._server.sockets:
            return int(self._server.sockets[0].getsockname()[1])
        return self.config.proxy_port

    async def notify_key_needed(self, reason: str = "connect") -> None:
        self.prompt_seq += 1
        if self.on_key_needed is not None:
            res = self.on_key_needed(reason)
            if asyncio.iscoroutine(res):
                await res

    def public_status(self) -> dict[str, Any]:
        st = self.config.public_dict()
        st["running"] = self.started
        st["proxy_port"] = self.port
        st["active_clients"] = len(self.sessions)
        st["prompt_seq"] = self.prompt_seq
        return st

    def update_config(self, updates: dict[str, Any], persist: bool = True) -> dict[str, Any]:
        c = self.config
        if "provider" in updates and str(updates["provider"]).lower() in ("openrouter", "ollama", "openai"):
            c.provider = str(updates["provider"]).lower()
        if "openrouter_api_key" in updates:
            val = str(updates["openrouter_api_key"]).strip()
            if val != "__KEEP__":
                c.openrouter_api_key = val
        if "openrouter_model" in updates and str(updates["openrouter_model"]).strip():
            c.openrouter_model = str(updates["openrouter_model"]).strip()
        if "ollama_host" in updates and str(updates["ollama_host"]).strip():
            c.ollama_host = str(updates["ollama_host"]).strip().rstrip("/")
        if "ollama_model" in updates and str(updates["ollama_model"]).strip():
            c.ollama_model = str(updates["ollama_model"]).strip()
        if "openai_base_url" in updates and str(updates["openai_base_url"]).strip():
            c.openai_base_url = str(updates["openai_base_url"]).strip().rstrip("/")
        if "openai_api_key" in updates:
            val = str(updates["openai_api_key"]).strip()
            if val != "__KEEP__":
                c.openai_api_key = val
        if "openai_model" in updates and str(updates["openai_model"]).strip():
            c.openai_model = str(updates["openai_model"]).strip()
        if persist:
            c.save()
        # Live-update active sessions that haven't overridden provider manually
        for s in list(self.sessions):
            s.provider = c.provider
            s.model = c.active_model(c.provider)
        return self.public_status()

    async def start(self) -> None:
        self._server = await asyncio.start_server(
            self._handle_client,
            host=self.config.proxy_host,
            port=self.config.proxy_port,
        )
        self.started = True

    async def stop(self) -> None:
        self.started = False
        if self._server is not None:
            self._server.close()
            await self._server.wait_closed()
            self._server = None
        for s in list(self.sessions):
            s._closed = True
            await s._cancel_active()
            try:
                s.writer.close()
            except Exception:
                pass
        self.sessions.clear()

    async def _handle_client(
        self,
        reader: asyncio.StreamReader,
        writer: asyncio.StreamWriter,
    ) -> None:
        sess = AISession(self, reader, writer)
        self.sessions.add(sess)
        try:
            await sess.run()
        finally:
            self.sessions.discard(sess)


def prompt_for_openrouter_key_cli(config: AIProxyConfig) -> bool:
    """Interactive terminal prompt when running tools/ai_proxy.py standalone with no key."""
    if not config.needs_key() or not sys.stdin.isatty():
        return False
    print("\n\x1b[33m[AIM-65 NEO AI Proxy] No OpenRouter API key configured yet.\x1b[0m")
    print("  Get a free key (no credit card required): https://openrouter.ai/keys")
    print(f"  Keys are stored host-only in {config.env_path} (chmod 0600, never on SD card).")
    try:
        key = getpass.getpass(
            "  Paste OpenRouter API key (or press Enter to switch to local Ollama): "
        ).strip()
    except (EOFError, KeyboardInterrupt):
        print("")
        return False
    if key:
        config.provider = "openrouter"
        config.openrouter_api_key = key
        config.save()
        print(f"  \x1b[32m[OK]\x1b[0m Saved OpenRouter key ({mask_key(key)}) to {config.env_path}\n")
        return True
    config.provider = "ollama"
    config.save()
    print(f"  \x1b[36m[INFO]\x1b[0m Switched to local Ollama ({config.ollama_host}, model={config.ollama_model}).\n")
    return True


def main(argv: Optional[list[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="AIM-65 NEO FUZIX Thin Host AI Proxy (NEO-AI v1)")
    ap.add_argument("--host", default=None, help="Bind address (default 127.0.0.1)")
    ap.add_argument("--port", type=int, default=None, help="TCP port (default 8799)")
    ap.add_argument("--provider", choices=("openrouter", "ollama", "openai"), default=None)
    ap.add_argument("--model", default=None, help="Override active model slug")
    ap.add_argument("--env-file", type=Path, default=None, help="Path to host env file (default ~/.aim65_ai.env)")
    ap.add_argument("--mock", action="store_true", help="Run built-in deterministic mock LLM backend (offline)")
    ap.add_argument("--no-prompt", action="store_true", help="Do not interactively prompt for missing API key")
    args = ap.parse_args(argv)

    cfg = AIProxyConfig.load(env_path=args.env_file)
    if args.host:
        cfg.proxy_host = args.host
    if args.port is not None:
        cfg.proxy_port = args.port
    if args.provider:
        cfg.provider = args.provider
    if args.model:
        if cfg.provider == "ollama":
            cfg.ollama_model = args.model
        elif cfg.provider == "openai":
            cfg.openai_model = args.model
        else:
            cfg.openrouter_model = args.model
    if args.mock:
        cfg.mock = True

    if not args.no_prompt and cfg.needs_key():
        prompt_for_openrouter_key_cli(cfg)

    async def _serve() -> None:
        srv = AIProxyServer(cfg)
        await srv.start()
        backend = "MOCK" if cfg.mock else f"{cfg.provider} ({cfg.active_model()})"
        key_note = " [KEY MISSING]" if cfg.needs_key() else ""
        print(f"[AI-PROXY] Listening on {cfg.proxy_host}:{srv.port} -> {backend}{key_note}")
        stop_ev = asyncio.Event()
        try:
            await stop_ev.wait()
        except (asyncio.CancelledError, KeyboardInterrupt):
            pass
        finally:
            await srv.stop()

    try:
        asyncio.run(_serve())
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
