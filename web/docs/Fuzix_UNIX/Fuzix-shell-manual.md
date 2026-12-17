# FUZIX Shell Manual

**Verified:** December 2026 (source code review + AIM-65 NEO target verification)
**Scope:** FUZIX 0.5 shell implementation vs V7 Bourne shell on AIM-65 NEO
**NEO status:** Both the genuine V7 Bourne shell (`/bin/sh`, 36 KB) and the interactive line-editing Bourne shell (`/bin/fsh`, 41 KB, linked with `libreadline.a`) are built in Calypsi 24-bit large model, pre-installed in `/bin` on `build/fuzix_sd.img` as part of 59 V7/`util` binaries (+ 3 hard links, 62 entries in `/bin`), and verified by `tests/test_fuzix_boot.py`, `tests/test_fuzix_userland.py`, and `tests/test_fuzix_flash_boot.py`. With the Flash-resident Bank `$27` kernel (`Fuzix_ROM.raw`), inserting `build/fuzix_sd.img` cold-boots automatically straight into `/init` -> `-sh` (sourcing `/etc/profile`) with no `bootdev:` prompt; hold ESC at reset to stay in the Monitor.
**Upstream:** codeberg.org/EtchedPixels/FUZIX · Applications/V7/cmd/sh

---

## 1. Three shells, not one

FUZIX ships **three shells**:

| Shell | Source | Purpose |
|---|---|---|
| `sh` | Applications/V7/cmd/sh | The genuine V7 Bourne shell, ported to FUZIX; `/etc/profile` support landed November 2026; default login shell (`/bin/sh`); the only sensible script target |
| `fsh` | same as `sh` (`-DBUILD_FSH`) | Same shell with interactive line editing (via `rl_edit` in `libreadline.a`), installed as `/bin/fsh`; use for everyday typing |
| `ssh` | Applications/util/ssh.c | UZI Simple Shell (Harold Bower, 1998) — *not* Secure Shell; rescue shell for minimal 64 KB images |

**Rule of thumb:** write scripts for `sh`, type into `fsh`, keep `ssh` for emergencies.

> **AIM-65 NEO note:** `build/fuzix_sd.img` installs the full V7 Bourne shell as `/bin/sh` (launched as login shell `-sh` by `/init`) and the line-editing shell as `/bin/fsh`, alongside 57 core utilities (59 binaries total + hard links `mv`, `ln`, `[`). `ssh` (`Applications/util/ssh.c`) is documented in Section 13 for reference but is not needed or bundled on the 2 MB NEO.

---

## 2. Startup sequence (verified from main.c)

When `sh` is invoked as a login shell (argv[0] starts with `-`), it reads:

1. **`/etc/profile`** — system-wide, read first
2. **`$HOME/.profile`** — per-user, read second

This is confirmed in `main.c`:

    if (*cmdadr == '-') {
        if ((input = pathopen(nullstr, etcprofile)) >= 0) {
            exfile(rflag);
            flags &= ~ttyflg;
        }
        if ((input = pathopen(nullstr, profile)) >= 0) {
            exfile(rflag);
            flags &= ~ttyflg;
        }
    }

The `ssh` shell reads `$HOME/.sshrc` instead.

### Default `/etc/profile` on AIM-65 NEO (`build/fuzix_sd.img`)

    PATH=/bin:/usr/bin:.
    CTTY=/dev/tty1
    TERM=vt100
    export PATH CTTY TERM

`CTTY=/dev/tty1` lets pagers such as `more` open the controlling terminal when `stdin` is a pipe (`cat /etc/motd | more`), and `TERM=vt100` configures `libtermcap` for full-screen editors (`vile`, `fleamacs`) and `less`.

### `.profile` Options & Capabilities (`$HOME/.profile`)

Because `sh` sources `/etc/profile` first and then `$HOME/.profile` (`/root/.profile` for `root`, `/home/neo/.profile` for `neo`), you can tailor each account's interactive environment without touching system defaults:

| Capability | Example in `$HOME/.profile` | Notes |
| :--- | :--- | :--- |
| **Search path** | `PATH=/bin:/usr/bin:$HOME/bin:.` followed by `export PATH` | V7 `sh` requires two steps (assign, then `export`) |
| **Prompts (`PS1` / `PS2`)** | `PS1='neo$ '; PS2='> '; export PS1 PS2` | Static strings (no bash `\u@\h:\w` escapes) |
| **Default permissions** | `umask 022` | `022` creates `644` files / `755` dirs; `077` makes new files private |
| **Terminal type & keys** | `TERM=vt100; export TERM` / `stty erase '^?'` | Sets `termcap` entry and backspace/kill behavior |
| **Helper functions** | `ll() { ls -l "$@"; }` | V7 `sh` has no `alias`; use shell functions instead |
| **Auto-launch `fsh`** | `exec /bin/fsh` *(as the last line)* | Replaces `-sh` with line-editing `/bin/fsh` while keeping exported env |

Example `$HOME/.profile` for user `neo`:

    PATH=/bin:/usr/bin:$HOME/bin:.
    TERM=vt100
    PS1='neo$ '
    PS2='> '
    export PATH TERM PS1 PS2
    umask 022

    ll() {
        ls -l "$@"
    }

    # Optional: switch interactive login directly to line-editing fsh
    # exec /bin/fsh

There is no `ENV` mechanism (that is a ksh-ism) and no `~/.bashrc`; put all login environment setup in `/etc/profile` or `$HOME/.profile`.

---

## 3. Command line syntax

### Operators (verified)

- `cmd1 ; cmd2` — run in sequence
- `cmd1 &` — run cmd1 in the background
- `cmd1 && cmd2` — cmd2 only if cmd1 succeeds (exit status 0)
- `cmd1 || cmd2` — cmd2 only if cmd1 fails
- `# comment` — to end of line (confirmed via heirloom patch in `sym.h`)
- Grouping: `( list )` in a subshell, `{ list; }` in the current shell

### Redirection (verified)

| Syntax | Meaning |
|---|---|
| `cmd > file` | stdout to file (truncate) |
| `cmd >> file` | stdout to file (append) |
| `cmd < file` | stdin from file |
| `cmd 2> file` | stderr to file |
| `cmd > file 2>&1` | stdout and stderr to file |
| `cmd n> file`, `cmd n< file` | redirect descriptor *n* |

Redirections are processed left to right. Note that `&>` does not exist; use `> file 2>&1`.

### Here-documents (V7 feature — requires writable `/tmp`)

    sort <<EOF
    delta
    alpha
    charlie
    EOF

Quote the delimiter (`<<'EOF'`) to suppress `$` and backquote expansion inside the block.

### Pipes (verified)

`cmd1 | cmd2` connects cmd1's stdout to cmd2's stdin through a kernel pipe; both processes run concurrently. `$?` afterwards is the status of the **last** command.

Typical NEO usage (all pre-installed on `build/fuzix_sd.img`):

    ps | grep sh
    ls -l /bin | head -5
    ls -l /bin | wc -l
    echo /etc/profile | xargs fgrep PATH
    cat /etc/motd | more

Branch a stream with `tee`:

    ps | tee /tmp/ps.out | grep sh

---

## 4. Quoting

| Form | Effect |
|---|---|
| `\c` | quote the single character `c` |
| `'text'` | literal — no expansion at all |
| `"text"` | expands `$variables` and backquote substitution; prevents globbing and word splitting |

Examples:

    echo '$HOME'          prints  $HOME
    echo "$HOME"          prints  / (or the user's home directory from /etc/passwd)
    echo *                prints  every filename in the directory
    echo '*'              prints  *

---

## 5. Variables and parameters

Assignment has **no spaces** around `=`:

    name=value

Reference with `$name` or `${name}` (use braces when adjacent text could be part of the name: `${f}.bak`).

### Special parameters (verified from macro.c)

| Parameter | Meaning |
|---|---|
| `$0` | script or shell name |
| `$1` .. `$9`, `${10}` | positional parameters |
| `$#` | number of positional parameters |
| `$*`, `$@` | all positional parameters (`"$@"` preserves word boundaries) |
| `$?` | exit status of the last command |
| `$$` | PID of this shell |
| `$!` | PID of the last background command |
| `$-` | current option flags |

### Variable modifiers (verified from macro.c)

    ${name:-default}    Use default if name is unset or null
    ${name:=default}    Assign default if name is unset or null
    ${name:?message}    Error if name is unset or null
    ${name:+alt}        Use alt if name is set and non-null

### Other essentials (verified from xec.c dispatch table)

- `export name` — pass the variable to child processes (`SYSXPORT`)
- `readonly name` — freeze it (`SYSRDONLY`)
- `shift` — drop `$1`, move `$2` to `$1`, etc. (`SYSSHFT`)
- `IFS` — input field separators used for word splitting (default space/tab/newline)
- `PS1`, `PS2` — primary and secondary prompts
- There is no `unset` in V7; clear a variable by assigning empty: `name=`

---

## 6. Command substitution

### Backquotes (verified from macro.c)

    TODAY=`date`
    for f in `ls /etc`; do echo $f; done

The `comsubst()` function in `macro.c` handles backquote expansion by forking a child and reading from a pipe.

### Dollar-paren form (unverified — needs testing)

The modern `$(...)` syntax is not part of classic V7. Test it:

    echo "test: $(echo works)"

If it prints `test: works`, the form is supported. If it prints literally, use backquotes. For nested substitutions, backquote quoting becomes painful; prefer a temporary file:

    ps > /tmp/ps.$$
    grep sh /tmp/ps.$$
    rm /tmp/ps.$$

---

## 7. Pathname expansion (globbing)

### Basic patterns (V7 standard)

| Pattern | Matches |
|---|---|
| `*` | any string, including empty |
| `?` | any single character |
| `[abc]` | one of a, b, c |
| `[a-z]` | one character in range |

### Negated character class (unverified — needs testing)

`[!a-z]` negation is a common extension. Test:

    ls [!a]*.txt

If it lists files not starting with `a`, negation works; if it treats `[!a-z]` literally, it does not.

Two bash habits that do **not** exist here: tilde expansion and brace expansion. Use `$HOME/src`, not `~/src`, and write `f1 f2`, not `f{1,2}`.

---

## 8. Control structures (verified from xec.c)

### if / elif / else / fi (TIF case)

    if test -f /bin/fsh; then
        echo line-editing shell present
    elif test -f /bin/ed; then
        echo ed present
    else
        echo minimal image
    fi

### for / do / done (TFOR case)

    for f in /etc/*; do
        cksum $f
    done

### while / until (TWH, TUN cases)

    while read line; do
        echo "saw: $line"
    done < /etc/passwd

    until test -f /tmp/ready; do
        sleep 1
    done

### case / esac (TSW case)

    case "$1" in
    start)   echo starting ;;
    stop)    echo stopping ;;
    *)       echo "usage: $0 start|stop" ;;
    esac

`break` and `continue` work as expected inside loops (`SYSBREAK`, `SYSCONT`).

---

## 9. Functions

    greet() {
        echo hello $1
    }
    greet world

V7-style functions have **no `local`**: functions share the shell's variables and positional parameters. Save and restore anything you clobber, or prefer a separate script invoked with `sh`.

---

## 10. Built-in commands (verified from xec.c dispatch table)

| Built-in | Purpose | Dispatch code |
|---|---|---|
| `. file` | execute *file* in the current environment | `SYSDOT` |
| `:` | do nothing, successfully | `SYSNULL` |
| `break` | exit a loop | `SYSBREAK` |
| `cd [dir]` | change directory; defaults to `$HOME` | `SYSCD` |
| `continue` | skip to next loop iteration | `SYSCONT` |
| `eval string` | re-parse and run *string* as a command | `SYSEVAL` |
| `exec cmd` | replace the shell with *cmd* | `SYSEXEC` |
| `exit [n]` | leave the shell with status *n* | `SYSEXIT` |
| `export name...` | mark for export to children | `SYSXPORT` |
| `read var...` | read one line from stdin into variables | `SYSREAD` |
| `readonly name...` | forbid reassignment | `SYSRDONLY` |
| `set [args]` | replace positional parameters; `set -e` exits on error where supported | `SYSSET` |
| `shift` | drop `$1` | `SYSSHFT` |
| `times` | cumulative user/system CPU time | `SYSTIMES` |
| `trap` | signal handling (see section 11) | `SYSTRAP` |
| `umask [mask]` | show/set file creation mask | `SYSUMASK` |
| `wait [pid]` | wait for background jobs | `SYSWAIT` |

Commonly shell-like but **external** on FUZIX: `test` (`[ ... ]`), `pwd`, `kill`, `echo`, `true`, `false` — all pre-installed in `/bin` on `build/fuzix_sd.img` (`expr` and `man` are optional upstream utilities).

Note: `builtin.c` in the tree is nearly empty (returns 0); all built-ins are dispatched through the `commands` table handled directly in `xec.c`.

---

## 11. Signals and trap (verified from xec.c)

    trap 'cmds' n1 n2 ...

| Signal | Number |
|---|---|
| HUP | 1 |
| INT | 2 |
| QUIT | 3 |
| KILL | 9 (cannot be trapped) |
| TERM | 15 |
| EXIT | 0 (pseudo-signal, fires on shell exit) |

- `trap 'cmd' 2` — run *cmd* on Ctrl-C
- `trap '' 2` — ignore Ctrl-C
- `trap 2` — restore default handling

Standard cleanup pattern for scripts:

    #!/bin/sh
    TMP=/tmp/work.$$
    trap 'rm -f $TMP; exit 1' 1 2 3 15
    ps > $TMP
    grep "$1" $TMP
    rm -f $TMP
    trap 1 2 3 15

---

## 12. Shell scripts

1. Start the file with the shebang: `#!/bin/sh`
2. Make it executable: `chmod +x script`
3. Run it: `./script` (or `sh script`, which also works when the kernel does not honour shebangs)

Scripts run in a **child shell**: their variable assignments do not affect the parent. Use `. script` to run in the current shell when you need that.

### Example — archive `/etc` and verify contents (works on `build/fuzix_sd.img` today)

    #!/bin/sh
    tar -cf /tmp/etc.tar /etc || exit 1
    tar -tf /tmp/etc.tar
    cksum /tmp/etc.tar

### Example — pull a fresh build from the Mac (once `netd` / `htget` are enabled)

    #!/bin/sh
    # deploy: fetch rebuilt commands from the Mac build server
    HOST=192.168.1.10
    for f in levee sort less; do
        htget http://$HOST:8000/fuzix/userland/bin/$f.bin > /tmp/$f || exit 1
        mv /tmp/$f /bin/$f
        chmod 755 /bin/$f
    done
    echo deploy complete

### Example — FAT volume snapshot (once `dosread` package is built)

    #!/bin/sh
    dosdir /dev/hda2 > /tmp/listing.txt || exit 1
    tar -cf /tmp/backup.tar /tmp/listing.txt
    echo snapshot: /tmp/backup.tar

### Scheduled scripts

`cron` and `at`/`atrun` are available upstream:

    # /usr/spool/cron/tabs/root
    0 3 * * * /usr/local/bin/backup.sh

---

## 13. The ssh simple shell (verified from ssh.c; not bundled on NEO)

`ssh` is deliberately tiny — the UZI rescue shell for memory-starved targets. Know its limits:

- Line buffer of 128 bytes; at most 16 arguments per command
- **No pipes, no wildcards, no scripts, no control flow, no backquotes**
- Redirection: `<`, `>`, `2>`; background with `&`
- `$NAME` environment expansion; `'...'` and `"..."` quoting
- PATH search for external commands

### Built-ins (verified from ssh.c source)

| Built-in | Purpose |
|---|---|
| `cd [dir]` | change directory |
| `exit` | leave |
| `sync` | flush filesystem buffers |
| `umask [mask]` | show/set creation mask |
| `kill [-sig] pid` | signal a process |
| `fg` / `bg` | resume stopped jobs — `ssh` has job handling that `sh` lacks |
| `pwd` | print working directory (build-dependent) |
| `VAR=value` / `VAR=` | set / clear environment |

As a login shell it reads `$HOME/.sshrc`, defaults `PATH=/bin` and `HOME=/`, and prompts `ssh$` (`ssh#` for root).

---

## 14. Interactive tips, line editing & command history

- **Plain `/bin/sh` vs. `/bin/fsh`:** `/bin/sh` is the classic V7 Bourne shell with cooked-mode line input only (backspace/erase, no arrow-key editing or history). Run `/bin/fsh` (or put `exec /bin/fsh` at the end of `$HOME/.profile`) for `libreadline.a` interactive editing.
- **Line editing & history in `fsh`:**
  - **Left / Right arrows** move the cursor within the current command line for in-place editing.
  - **Up / Down arrows** recall previous commands from the in-memory session history ring.
  - **Limitations:** History is **in-memory per session** (no persistent `$HOME/.sh_history` file across logouts yet), and csh/bash `!!` / `!n` bang-history expansion is not supported.
- **Control keys:** `Ctrl-C` interrupts (`SIGINT`); `Ctrl-\` quits with a core (`SIGQUIT`); `Ctrl-D` on an empty line logs out cleanly and respawns `getty` (`login: `).
- **Terminal tuning:** Use `stty -a` to inspect termios settings and `stty erase '^?'` (or `'^H'`) if backspace behaves unexpectedly.
- **Prompts:** `PS1='neo# '` changes the primary prompt; `PS2` appears inside multi-line constructs.

---

## 15. Coming from bash — what is missing

| bash-ism | FUZIX `sh` equivalent | Status |
|---|---|---|
| `$(cmd)` | backquotes | **Unverified** — test it |
| `[[ ... ]]` | `test` / `[ ... ]` | **Definitely missing** |
| arrays | positional parameters, files | **Definitely missing** |
| `local` | conventions; functions share globals | **Definitely missing** (V7 limitation) |
| `source f` | `. f` | `. f` is standard V7 |
| `~` | `$HOME` | **Definitely missing** |
| `{a,b}` | write both words | **Definitely missing** |
| `pushd` / `popd` | `cd` with a saved variable | **Definitely missing** |
| `fg` / `bg` / `jobs` | absent in `sh`; `ssh` has `fg`/`bg`; else `wait` | **Definitely missing** in `sh` |
| `alias` | variables and functions | **Definitely missing** |
| history | use `fsh` (`/bin/fsh`) | **Definitely missing** in plain `sh` |
| `export VAR=value` | assign first, then `export VAR` | **Definitely missing** (two-step) |
| `unset VAR` | `VAR=` | **Definitely missing** |
| `echo -n` | behaviour varies between builds | **Unverified** — test it |
| `[!a-z]` negation | may not be supported | **Unverified** — test it |

---

## 16. NEO quick reference

Pre-installed in `/bin` on `build/fuzix_sd.img` (59 binaries + 3 hard links; see `USERLAND.md` for full details):

    fsh                               interactive Bourne shell with line editing
    ps ; free ; df ; uptime           what is running, and on what
    cd ; ls -l ; cp ; mv ; ln ; rm    file & directory work (plus tree, dd, tar -cf/-tf)
    grep ; fgrep ; sed ; ed ; more    text search, editing & paging
    sort ; uniq ; cut ; tr ; wc       classic V7 pipeline filters (tr '[a-z]' '[A-Z]', head -5)
    xargs ; which ; env ; test        shell scripting helpers
    mount ; umount ; fsck             filesystem checks (echo n | fsck -a /dev/hda1)

Optional upstream FUZIX utilities (available in `fuzix/upstream/` to add to `build_userland.py`):

    man 1 sh                 this manual, on target
    peek poke                physical memory, monitor-style
    cu /dev/tty2             second serial line, if wired
    dosdir /dev/hda2         look at a FAT volume
    netd & ; ifconfig        bring up networking (see fuzix-aim65-neo.md section 8)

### Script skeleton

    #!/bin/sh
    # purpose: ...
    PATH=/bin:/usr/bin:.
    TMP=/tmp/work.$$
    trap 'rm -f $TMP; exit 1' 1 2 3 15

    # ... work ...

    rm -f $TMP
    trap 1 2 3 15
    exit 0

---

## 17. What to test on the target

Paste this into `sh` to verify the unverified features:

    # 1. Does dollar-paren work?
    echo "test: $(echo dollar-form-works)"
    # prints dollar-form-works if supported, the literal text if not

    # 2. Does set -e work?
    ( set -e; false; echo "set -e NOT enforced" ) || true

    # 3. Does [!a-z] negation work?
    echo [!a-z]*

    # 4. Does echo -n work?
    echo -n "no newline"; echo

---

## 18. Sources

### Verified from source code

- Applications/V7/cmd/sh/main.c — startup file sequence (`/etc/profile` then `$HOME/.profile`)
- Applications/V7/cmd/sh/builtin.c — nearly empty; built-ins dispatched via `xec.c`
- Applications/V7/cmd/sh/macro.c — backquote command substitution, variable expansion, `${var:-default}` modifiers
- Applications/V7/cmd/sh/xec.c — complete built-in dispatch table and control-flow execution
- Applications/V7/cmd/sh/word.c — comment support via heirloom patch
- Applications/util/ssh.c — complete Simple Shell source (128-byte buffer, 16 args, no pipes)
- Applications/V7/cmd/sh/sh.1 — man page shipped in the tree

### Unverified (needs target testing)

- `$(...)` command substitution syntax
- `[!a-z]` negated character classes in globbing
- `set -e` enforcement
- `echo -n` behaviour

### Definitely missing (bash/ksh extensions)

- `[[ ]]` test syntax
- arrays
- `local` in functions
- `~` tilde expansion
- `{a,b}` brace expansion
- `pushd` / `popd`
- `jobs` command
- `alias`
- history in plain `sh` (use `/bin/fsh`)
