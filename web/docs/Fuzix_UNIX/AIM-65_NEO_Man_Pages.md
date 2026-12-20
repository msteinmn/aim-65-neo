# AIM-65 NEO Man Pages

**Implementation plan for manual page support on FUZIX/65C816**

| Field | Value |
|---|---|
| Document | AIM-65_NEO_Man_Pages.md |
| Revision | B |
| Date | 2026-12-20 |
| Target | AIM-65 NEO, W65C816 native mode, FUZIX cpu-65c816 |
| Scope | Content corpus, renderer, build and install pipeline |
| Strategy | Reuse FUZIX man + marksman; import V7/ELKS content; preformat on the host |

## 1. Goals and scope

- One command, `man`, that correctly renders **three** page formats on NEO.
- Readable output on **both NEO display paths**: the local 40-column LCD and an 80-column USB/UART terminal.
- Near-zero formatting cost on a 4 MHz 65C816 - do the expensive work once, on the host.
- A useful corpus: complete section 2, the shipped section 1 utilities, a libc subset, and NEO-specific hardware pages.

Non-goals for v1: full nroff/troff, tbl/eqn, mdoc, HTML output, locale support.

## 2. What already exists in FUZIX

| Path | What it is | Status for 65c816 |
|---|---|---|
| Applications/util/man.c | Robert de Bath manual pager (1997, GPL). Built-in roff -man subset formatter, MANPATH/MANSECT search, pipes to PAGER | Built (SRCS in Makefile.common) |
| Applications/util/marksman.c | Alan Cox 2016, GPLv3. Lightweight **markdown** man formatter, stdin filter, three width modes | Built (SRCTC, links -ltermcap) |
| Applications/util/manscan.c | Extracts markdown pages embedded in source between /\*\| and \|\*/ | Built, but references an undefined makeupper() |
| Applications/util/more.c | Pager | Built |
| Applications/util/termcap.c, tchelp.c, tget.c | Terminal capability support | Built |
| Applications/man2/ | 28 section-2 pages, **markdown** (upstream FUZIX) | **Not in current `fuzix/upstream/fuzix-65816` checkout** - fetch from upstream FUZIX; no Makefile |

`man.c`, `marksman.c`, `manscan.c`, and `more.c` are present in `fuzix/upstream/fuzix-65816/Applications/util/`, but AIM-65 NEO builds its FUZIX userland with **Calypsi 65816** into `fuzix/userland/bin/*.bin` (not upstream `Makefile.65c816`). Wiring `man.c` and `marksman.c` into `fuzix/userland/` under Calypsi C is part of Phase 0.

### 2.1 The format trap - the decisive finding

**The man2 pages are markdown, not roff.** Verified against the raw bytes of `getpid.2`, which begins:

```text
GETPID(2)
## NAME
getpid - return the process id of the caller
## SYNOPSIS
*#include <sys/types.h>*
```

They use `##` headers, asterisk emphasis, escaped underscores, trailing backslash line continuations and colon-prefixed definition lists.

`man.c` starts in **catmode** and only leaves it when a line begins with a dot. A markdown page has no such lines, so `man 2 getpid` today echoes the markdown source verbatim - hashes, asterisks and all.

**Conclusion: man2 must be paired with marksman, not with the roff formatter.** Wiring that pairing up is the core of this project.

### 2.2 Renderer capability matrix

| Feature | man.c (roff) | marksman (markdown) |
|---|---|---|
| Page search by name/section | Yes (MANPATH, MANSECT, man/cat, .gz/.Z) | **No - stdin only** |
| Paging | Yes, popen(PAGER or more) | No - pipe it yourself |
| Width adaptation | Fixed right_margin 65, or 78 when paging | **TIOCGWINSZ; WIDE >=80, NARROW 40-79, COMPACT <40** |
| Headers | .TH with up to 5 args | First line + centred title |
| Bold / underline | Overstrike (c backspace c) | Hard-coded ANSI ESC[1m / ESC[4m |
| Tables | No | Yes, up to 16 columns, colon alignment |
| Lists | .TP .IP .PP .RS .RE | ordered, unordered, colon named lists |
| Code blocks | .nf / .fi | fenced and 4-space literal |
| Redirects | .so | Not handled |
| mdoc | **Explicitly unsupported** | n/a |
| Compression | .gz/.Z via popen | n/a |

marksman indents by mode: para_indent {7,2,1}, list_indent {2,1,1}, nlist_indent {4,2,1}, code_indent {4,2,1}. At 40 columns it selects NARROW; below 40 it selects COMPACT with single-space indents. **This is exactly what the NEO LCD needs.**

Known marksman limits (from its own header comment): no sublists; backtick code markup only in block form. Known TODOs: use termcap instead of hard-coded mode changes; remove stdio; line-buffer the output.

## 3. Target environment

### 3.1 Toolchain

```text
CC = cc65816      AS = as65816      LINKER = ln65816   (Calypsi 65816)
Output: fuzix/userland/bin/*.bin    Staged into SD image by: fuzix/tools/mk_sdcard.py
```

### 3.2 Display paths

| Path | Width | Renderer mode | Notes |
|---|---|---|---|
| Local LCD via Teensy 4.1 | 40 columns | NARROW (COMPACT below 40) | May not be ANSI-capable; needs a NEO backend |
| USB / UART terminal | 80 columns | WIDE | ANSI-capable; XR16M752 at $00A900-$00A9FF |
| TCP/IP over UART (telnet) | negotiable | any | FUZIX libc sockets; bandwidth-bound at ~11 KB/s |

### 3.3 Storage and hardware

- Pages live on SD via the FUZIX filesystem. **No CPLD or driver changes are required** - the SD SPI controller at $00A0E0 is kernel territory.
- A 200-page corpus is roughly 400-600 KB. Trivial against the SD capacity and the ~500 KB/s read path.
- 2 MB SRAM; user processes are small. Keep the renderer under about 12 KB of text and avoid large static buffers.
- The CPLD is at **387 / 570 LEs (68%)** after the Phase 2 SD-SPI double-buffer upgrade; this project requires zero CPLD changes.

## 4. Architecture: one command, three formats

### 4.1 Format detection

Sniff the first 512 bytes of the page:

```c
/* FMT_CAT = 0, FMT_MD = 1, FMT_ROFF = 2 */
static int sniff(FILE *f) {
    /* any line matching ^\.[A-Za-z]  -> FMT_ROFF */
    /* any line matching ^#{1,6}[ ]   -> FMT_MD   */
    /* otherwise                      -> FMT_CAT  */
}
```

This generalises the existing catmode switch in `man.c` rather than replacing it.

### 4.2 Dispatch

| Detected | Handler | Output |
|---|---|---|
| cat (preformatted) | man.c catmode echo | PAGER |
| markdown | marksman formatter | PAGER |
| roff -man | man.c built-in formatter | PAGER |
| mdoc | refuse with a clear message | - |

Overrides: `-m` force markdown, `-r` force roff, `-c` force cat, plus a `MANFMT` environment variable.

### 4.3 Search path and tree layout

Keep the existing `man.c` search: MANPATH x MANSECT x {man,cat} x {empty, .gz, .Z}.

```text
/usr/man/man1 .. man8    canonical sources (markdown and roff may be mixed)
/usr/man/cat1 .. cat8    preformatted plain text, 40 columns
/usr/man/roff/           optional upstream roff archive, not searched
/etc/man.conf            optional: MANPATH, MANSECT, MANWIDTH, MANFMT
```

**Narrow-width preference:** when the effective width is below 80 and a cat page exists, prefer it - it is already wrapped for the LCD and costs nothing to render. Implement by reversing the man/cat search order under that condition.

## 5. Content plan

### 5.1 Source ranking

| Source | Format | Fit | Notes |
|---|---|---|---|
| **V7 manual (TUHS Unix Tree)** | plain .TH/.SH/.B/.I/.PP/.br | **Best** | V7/usr/man/man0..man8 is machine-readable troff as shipped on the tapes; also browsable at man.cat-v.org/unix_7th |
| **ELKS (ghaerr/elks)** | roff -man, compressed | Very good | man.c comes from the same Linux-86/ELKS lineage |
| **Minix 3** | roff -man | Good | Small-system Unix, /usr/man tree, BSD-3 |
| **Linux man-pages** | roff plus modern extensions | Selective | git.kernel.org/pub/scm/docs/man-pages/man-pages.git; sections 2/3/4/5/7 |
| BSD / NetBSD / OpenBSD | **mdoc** | Avoid raw | man.c cannot parse it; convert with mandoc -T man first |
| Spinellis unix-history repo | troff, all editions | Bulk | One git repo spanning Unix evolution |

**Why V7 wins:** its pages use exactly the macro subset `man.c` implements - no `.SY/.YS/.OP/.EX/.EE/.MR/.UR/.UE` extensions to trigger the Unknown formatter command path, which is what bites you with modern Linux man-pages.

### 5.2 Section 2 - V7 and FUZIX are complementary

- FUZIX man2: **28 pages**, Fuzix-specific NOTES and BUGS, but missing the classic core.
- V7 man2: **47 pages, about 72 KB**, average 1 KB per page.
- V7 supplies: fork, exec, wait, pipe, stat, signal, kill, ioctl, time, times, utime, brk, alarm, pause, nice, creat, mount.
- FUZIX supplies: dup2, fchdir, fchmod, fchown, getppid, rename, setgid, _exit.
- Drop from V7: mpx, mpxcall, pkon, phys, indir, lock, acct, profil, ptrace, stime.
- Strip the `.SH ASSEMBLER` sections (PDP-11 syntax such as sys open; name; mode).

Result: roughly **55-60 distinct section-2 pages**, effectively complete for NEO.

### 5.3 Section 1 - the shipped utilities

`Makefile.common` builds about 120 utilities. Write markdown pages for the subset actually installed on NEO, targeting 60-80 pages. Prioritise: sh, ls, cat, more, ed, cp, mv, rm, mkdir, rmdir, grep, sed, dd, df, du, ps, kill, mount, umount, stty, tar, man, marksman, ubasic.

### 5.4 NEO-specific pages (highest value, write these first)

| Page | Content |
|---|---|
| neo(4) | CPLD memory map: SRAM $000000-$1FFFFF, Flash $200000-$27FFFF, bank $00 I/O overlays |
| neoconfig(4) | Config Reg 1 $00A000-$00A03F (RAM_EN_E000, MON_WP) and Reg 2 $00A040-$00A07F (FLASH_WR_EN, STEP_NMI_EN, BRK_TRAP_EN, SLOW_MODE_EN) |
| neosd(4) | SD SPI register window $00A0E0-$00A0E7, 2-byte double buffer, $A0E4/$A0E5 16-bit stream port, SYS_PH2 auto-wait, 4 MHz SCLK (div=0 @ 8 MHz OSCIN) |
| neotty(4) | XR16M752 dual UART $00A900-$00A9FF, console vs network channel, TCP/IP over UART |
| neofpu(4) | Teensy 4.1 window $00A840-$00A87F, MathROM ABI, bus arbitration caveats |
| aim65(7) | System overview, RUN/PULSE switch, clock select, single-step and BRK trap behaviour |
| fuzix-neo(7) | Port notes, user-space limits, chmem, what differs from upstream FUZIX |

These are the pages no upstream source can give you, and they are small. They also make excellent test cases for marksman tables and code blocks.

## 6. Build-time pipelines (host side)

All conversion happens on the Mac. NEO only ever reads finished pages.

### 6.1 roff to preformatted cat pages (preferred for bulk import)

```sh
# one page, wrapped for the NEO LCD
mandoc -T ascii -O width=40 open.2 | col -b > cat2/open.2

# whole tree
for f in roff2/*.2; do
    b=$(basename $f)
    mandoc -T ascii -O width=40 $f | col -b > cat2/$b
done
```

- `col -b` strips backspace overstrike, so the LCD never has to interpret a backspace.
- mandoc handles both -man and -mdoc input, so BSD pages can be imported through the same path.
- **Zero formatting CPU on NEO** - man.c just echoes the text and more paginates it.

### 6.2 roff to markdown (preferred when dynamic reflow is wanted)

```sh
pandoc -f man -t markdown_strict open.2 > man2/open.2
```

Gives one canonical source that marksman reflows to 40 or 80 columns at runtime. Note: `/usr/bin/mandoc` and `/usr/bin/col` are pre-installed on macOS; `pandoc` is optional (`brew install pandoc`). **Caveat:** pandoc can emit constructs marksman does not support (nested lists, footnotes, complex tables). A lint pass is mandatory.

### 6.3 Markdown lint

Reject or rewrite before install:

- nested lists (marksman has no sublist support)
- inline backtick code outside a block
- tables wider than 16 columns, or wider than the target width
- raw HTML, footnotes, reference-style link definitions
- lines longer than 512 bytes (marksman line buffer)
- words longer than 64 bytes (marksman word buffer)

### 6.4 manscan

`manscan.c` extracts pages embedded in source between a line starting `/\*\|` and a line starting `\|\*/`, naming the output from the `name(N)` header. Fix the undefined `makeupper()` and use it to keep driver and utility documentation next to the code. Run it on the host at build time.

### 6.5 Normalising modern Linux man-pages

If importing from Linux man-pages, expand or strip: .SY .YS .OP .EX .EE .MR .UR .UE .MT .ME. Otherwise man.c prints Unknown formatter command inline. Preformatting via mandoc (6.1) sidesteps this entirely - another reason to prefer the cat pipeline for bulk imports.

## 7. Renderer modifications

### 7.1 marksman

| # | Change | Why |
|---|---|---|
| 1 | Replace hard-coded ESC[1m / ESC[4m / ESC[0m with a small output backend | The LCD may not be ANSI; the code TODO already asks for termcap |
| 2 | Backend modes: ANSI (default), termcap, NEO-LCD raw; select via TERM or -t | One binary, both display paths |
| 3 | Make the initial ESC[H ESC[J clear-screen optional, default off | It destroys scrollback on a terminal |
| 4 | **Line-buffer output** - one write per line instead of per byte | Largest single speed win on a 4 MHz 65C816 |
| 5 | Add -W N width override (reserving -w for path lookup) | TIOCGWINSZ is not currently implemented in fuzix/platform-neo/ |
| 6 | Implement strike_on/off or map to plain | Currently empty stubs |
| 7 | Follow redirect pages (fchmod.2 to chmod.2) | FUZIX man2 already contains redirects |
| 8 | Accept a filename argument as well as stdin | Removes one process from the common case |

### 7.2 man.c

| # | Change | Why |
|---|---|---|
| 1 | Format sniff and dispatch (section 4) | Markdown pages currently render as raw source |
| 2 | Prefer cat pages when width < 80 | Already wrapped for the LCD, zero cost |
| 3 | Flags -m / -r / -c and MANFMT, MANWIDTH | Override detection and width |
| 4 | Optional internal pager | Avoids a fork+exec per page (see section 8) |
| 5 | Optional: link the marksman formatter in directly | Avoids a second process entirely |

## 8. Performance on NEO

Three costs dominate, and all are avoidable:

1. **Per-byte writes.** Both man.c and marksman emit one `write()` per character. A 2 KB page is about 2,000 syscalls. Line buffering cuts that to roughly 60 - a 30x reduction in kernel entries.
2. **Process creation.** Today `man` does popen(PAGER). Adding marksman as a separate stage makes it two fork+exec pairs per page. On a 4 MHz 65C816 that is tens of milliseconds each. Folding the formatter into man, and optionally paging internally, removes them.
3. **Compression.** man.c decompresses .gz/.Z via popen(gzip -dc) - fork plus exec plus decompress, per page. **Do not compress.** At about 1 KB per page the whole corpus is a few hundred KB, which is nothing on SD.

Rule of thumb: preformat on the host, ship plain text, buffer output, avoid subprocesses.

## 9. Build and install

### 9.1 Repository layout

```text
fuzix/man/
  src/            markdown sources (NEO-specific and curated)
  upstream/v7/    V7 roff archive, as fetched
  upstream/man2/  FUZIX upstream Applications/man2/ checkout
  tools/          fetch.sh, convert.sh, lint.py, manscan (host build)
  LICENSES/       per-source licence texts
fuzix/build/man/  generated man1..8 & cat1..8 (packed by fuzix/tools/mk_sdcard.py)
```

### 9.2 Install rules

`fuzix/tools/mk_sdcard.py` packs `extra_bins` and `extra_files` directly into the FUZIX SD image. Stage generated `/usr/man/man1..8` and `/usr/man/cat1..8` trees into `mk_sdcard.py` (and verify the `fs_blocks` budget accommodates the ~420 KB corpus):

```make
install:
	mkdir -p $(DESTDIR)/usr/man/man2 $(DESTDIR)/usr/man/cat2
	cp build/man2/*.2 $(DESTDIR)/usr/man/man2/
	cp build/cat2/*.2 $(DESTDIR)/usr/man/cat2/
```

### 9.3 Size budget

| Item | Estimate |
|---|---:|
| Section 2, about 60 pages | 120 KB |
| Section 1, about 70 pages | 150 KB |
| Section 3, about 50 pages | 120 KB |
| Sections 4/5/7/8, about 15 pages | 30 KB |
| **Total corpus** | **~420 KB** |

Renderer text: man about 8 KB, marksman about 6-10 KB, more already present. Static buffers: marksman uses a 512-byte line buffer and a 64-byte word buffer; keep it that way.

## 10. Phased implementation plan

| Phase | Deliverable | Acceptance criteria | Est. |
|---|---|---|---|
| 0 Baseline | Port man.c and marksman.c to Calypsi C in fuzix/userland/; fetch upstream Applications/man2/ and stage via mk_sdcard.py | man 2 open finds the page (renders raw markdown - proves the trap) | 0.5-1 d |
| 1 Renderer | marksman NEO backend, buffering, -w override; man.c sniff and dispatch | man 2 getpid renders correctly at 40 and 80 columns; no per-byte writes | 2-3 d |
| 2 Native content | man2 install rule; fix access.2 NAME line; redirect handling; write neo(4), neoconfig(4), aim65(7) | man neo renders the memory map table correctly on the LCD | 1-2 d |
| 3 V7 import | fetch, filter, strip ASSEMBLER, preformat to cat2 at 40 columns | man 2 fork and man 2 pipe work; section 2 effectively complete | 1-2 d |
| 4 Section 1 | markdown pages for shipped utilities; fix manscan and embed pages in source | man ls, man ed, man stty correct; manscan round-trips | 3-5 d |
| 5 Section 3 and rest | libc subset, file formats, conventions, admin | man 3 printf, man 5 filesystem correct | 2-4 d |
| 6 Optimisation | single-process man (no popen for formatting), optional internal pager, optional 80-col tree | Measured page-open time drops materially; no fork on the common path | 1-2 d |
| 7 Polish | whatis/apropos index from page NAME lines, man -k, packaging and licences | man -k open lists matches; package installs cleanly | 1-2 d |

Critical path: 0 -> 1 -> 2. Phases 3, 4 and 5 are content work and can run in parallel. Rough total: **2-3 weeks part-time**.

## 11. Testing

- **Golden outputs** at 40 and 80 columns for every page; diff on each build.
- **TERM=dumb** and an unknown TERM - must degrade to plain text, never emit escape codes.
- **Width fallback** with TIOCGWINSZ unavailable - -w and MANWIDTH must work.
- **Detection**: one page of each format in the same directory; verify each dispatches correctly.
- **Redirects**: fchmod.2 and fchown.2 must resolve to chmod.2 / chown.2.
- **Search order**: MANSECT ordering, man vs cat preference, missing page error text.
- **Stress**: a 16-column table, a long code block, a 500-byte line, a 60-character word.
- **Interrupt**: Ctrl-C inside the pager must return to the shell cleanly.
- **Timing**: measure page-open latency before and after Phase 6.

## 12. Example session

```text
$ man 2 open
OPEN(2)              Fuzix Programmer's Manual              OPEN(2)

NAME
       open - open an existing file or create a new one

SYNOPSIS
       #include <fcntl.h>
       int open(const char *path, int flags);
...
$ man -w 2 open
/usr/man/cat2/open.2
$ man -k open
open (2) - open an existing file or create a new one
creat (2) - create a new file
$
```

## 13. Open questions

| # | Question | Resolution path |
|---|---|---|
| 1 | Does the NEO tty driver implement TIOCGWINSZ? | Verified absent in fuzix/platform-neo/; use -W / MANWIDTH fallback (or add TIOCGWINSZ to devtty.c) |
| 2 | What TERM value describes the LCD, and is there a termcap entry? | Add a neo entry, or use the raw NEO backend |
| 3 | Does more behave correctly on the 40-column LCD? | Test scrolling and the prompt; patch or use an internal pager |
| 4 | Real fork+exec cost on FUZIX/65c816 | Measure before deciding how far to go in Phase 6 |
| 5 | Ship an 80-column cat tree as well? | Cheap in storage; decide after measuring reflow quality |
| 6 | manscan makeupper() is undefined | Implement (uppercase the basename) and upstream the fix |
| 7 | V7 redistribution licence | Ancient Unix is covered by the Caldera/SCO BSD-style licence - verify before shipping |
| 8 | Linux man-pages licence mix | Keep imported trees separate with their own LICENSES files |

## 14. Licensing

| Component | Licence |
|---|---|
| man.c | GPL, Robert de Bath 1997 |
| marksman.c | GPLv3, Alan Cox 2016 |
| FUZIX man2 pages | follows the FUZIX tree |
| V7 manual | Caldera/SCO ancient Unix licence (BSD-style) - verify |
| Minix 3 pages | BSD-3-Clause |
| Linux man-pages | mixed, per-page; retain notices |
| NEO-original pages | choose BSD-3 or GPLv3 to match the surrounding tree |

Keep each imported corpus in its own directory with its licence text intact. Do not merge upstream trees into a single undifferentiated blob.


## 15. Implementation Status (Completed 2026-12-20)

- **Phases 0-5 & 7 (Complete):** `man`, `marksman`, `apropos`, and `whatis` are built with Calypsi 65816 (`fuzix/patches/15-man-marksman-neo.patch`), `fuzix/man/tools/build_corpus.py` is wired into `make -C fuzix man sd`, and `/usr/man/` ships **153 pages** across Sections 1, 2, 3, 4, 5, 7, and 8 with `/usr/man/whatis` and 40-column pre-rendered `cat` pages.
- **Phase 6 (Resolved):** `man.bin` (30 KiB) and `marksman.bin` (21 KiB) remain separate single-bank binaries to stay comfortably within the 56 KiB single-bank userland limit (`PROGTOP = $F000`); narrow 40-column displays already bypass `marksman` via host-preformatted `cat1..8` pages.
- **Verification:** End-to-end simulator test `tests/test_fuzix_man.py` passes (verifying `man -w`, 40-col raw reflow, `#CHMOD(2)` redirects, `man 4 neosd`, `apropos`, `whatis`, and harvested upstream roff pages).
