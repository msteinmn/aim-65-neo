# FUZIX Manual Page Corpus (`fuzix/man/`)

This directory contains the **curated `marksman` Markdown man pages** for AIM-65 NEO FUZIX and the corpus builder (`tools/build_corpus.py`) that stages `/usr/man/man{1..8}`, pre-renders 40-column `/usr/man/cat{1..8}` pages, and generates `/usr/man/whatis`.

---

## Directory Layout & Section Counts

| Path | Contents |
|---|---|
| `tools/build_corpus.py` (251 L) | Merges upstream + curated + synthesized pages, builds `/usr/man/whatis`, and renders 40-column `cat*` pages via `build/host_marksman`. |
| `src/man1/` | **63** curated pages — user commands & tools (`fort.1`, `fpu.1`, `fsh.1`, `nano.1`, `python.1`, `ubasic.1`, `as.1`, `ld.1`, `make.1`, `man.1`, `marksman.1`, `httpget.1`, `nc.1`, `ntpdate.1`, coreutils, etc.). |
| `src/man2/` | **20** curated pages — FUZIX system calls. |
| `src/man3/` | **8** curated pages — C library / `libm` / `libsocket` routines. |
| `src/man4/` | **5** curated pages — AIM-65 NEO devices (e.g., `neofpu(4)`, TTY/MUX/sock/SD devices). |
| `src/man5/` | **5** curated pages — configuration file formats (`/etc/passwd`, `inittab`, etc.). |
| `src/man7/` | **2** curated pages — system overviews (e.g., `fuzix-neo(7)`). |
| `src/man8/` | **9** curated pages — system administration utilities (`mkfs`, `fsck`, `mount`, `umount`, `reboot`, `setdate`, etc.). |

*(Total: **112 curated pages** in `src/`, combined with upstream pages and auto-synthesized stubs into **163 pages across 7 sections** and **159 `whatis` entries**.)*

---

## How the Corpus Pipeline Works

`make -C fuzix man` compiles upstream `Applications/util/marksman.c` (with `patches/15-man-marksman-neo.patch`) into a host binary (`fuzix/build/host_marksman`) and runs:

```bash
python3 fuzix/man/tools/build_corpus.py --repo-root . --marksman-bin fuzix/build/host_marksman
```

`build_corpus.py` executes four steps in priority order:
1. **Upstream baseline:** Imports matching pages from `upstream/fuzix-65816/Applications/man2/` (and other upstream sections).
2. **Local curated overrides (highest priority):** Overlays everything in `fuzix/man/src/man{1..8}/*`.
3. **Auto-synthesized stubs:** Generates minimal `man1`/`man8` pages for any binary in `fuzix/userland/bin/*.bin` that does not yet have a curated page.
4. **Staging, `whatis` & 40-col `cat` pages:** Writes source pages to `fuzix/build/man/gen/man{1..8}/`, extracts `NAME` summaries into `fuzix/build/man/whatis` (for `man -k`, `apropos`, `whatis`), and invokes `host_marksman` to pre-render 40-column pages into `fuzix/build/man/cat{1..8}/` (automatically preferred by `/bin/man` when `MANWIDTH < 80`).

`fuzix/tools/mk_sdcard.py` copies the staged corpus into `/usr/man/` on `build/fuzix_sd.img`.

---

## Authoring a New Man Page

Create a Markdown-formatted `marksman` file under `fuzix/man/src/man<section>/<name>.<section>` following this template (see `src/man1/fpu.1` or `src/man1/fort.1` for examples):

```markdown
MYCMD(1)
## NAME
mycmd - one-line summary used by whatis and apropos

## SYNOPSIS
*mycmd* [-f] [file...]

## DESCRIPTION
Brief description of what *mycmd* does on AIM-65 NEO FUZIX.

## OPTIONS
- *-f* - Explain option

## SEE ALSO
fuzix-neo(7)
```

Then rebuild and test:

```bash
make -C fuzix PYTHON=.venv/bin/python3 man sd
.venv/bin/pytest -p no:sugar -v tests/test_fuzix_man.py
```
- `src/man1/ai.1`: streaming AI chat & POSIX agent client (`ai(1)`).
