# AIM-65 NEO SD-Card Explorer — User Manual

Applies to build 2026-12-22.1 and later (multi-partition MBR/EBR, MB-tiles, and live view).
A single-file, pure-standard-library, **read-only** web viewer for SD-card
images containing Fuzix (blk512) and/or FAT16 filesystems.

---

## 1. What it does

- Opens an image file strictly read-only (mmap ACCESS_READ). It never writes
  to the image — safe to use on your only copy.
- Finds volumes automatically: whole-image filesystems, all 4 MBR primary
  partitions (`hda1`–`hda4`), chained extended/logical (EBR) partitions
  (`hda5`–`hda15`), and — as a fallback — scans the first 8 MB of the image
  for the Fuzix magic (deduplicated by byte offset).
- Decodes Fuzix blk512 (little- and big-endian) and FAT16 (including long
  file names and deleted directory entries).
- Serves a local web UI with five tabs: Browser, Disk map, Treemap,
  Superblock, Partitions.
- Optional live view: follows writes to the image file in near real time
  (about 1 s behind), with effectively zero CPU cost when idle.
- Not supported (rejected with a clear error): Fuzix blk400 (magic 12743),
  FAT12, FAT32.

## 2. Requirements

- Python 3.8 or newer. Standard library only — nothing to pip-install.
- Any modern browser. Works on macOS, Linux and Windows.

## 3. Quick start

From the project root:

    python3 tools/SD-Card_explorer.py fuzix_sd.img

- Picks the first free port in the range 8765–8804 and prints the URL.
- Opens your default browser automatically.
- Ctrl+C in the terminal stops the server.

Fixed port, no browser launch:

    python3 tools/SD-Card_explorer.py fuzix_sd.img --port 9000 --no-browser

Headless check (no server): prints the MBR table and every decoded Fuzix
and FAT16 volume, walks every path, and replays all viewer operations —
useful in scripts or to validate single-OS, dual-boot, or multi-partition
images quickly:

    python3 tools/SD-Card_explorer.py build/dual_sd.img --dump

## 4. Command-line options

| Option         | Meaning                                                                                                       |
|----------------|---------------------------------------------------------------------------------------------------------------|
| image          | Path to the image file (required).                                                                             |
| --port N       | Fixed port. If busy, the program exits and prints a kill hint.                                                 |
| --host H       | Bind address, default 127.0.0.1. Use 0.0.0.0 to share the UI on your LAN (e.g. classroom demo).                |
| --offset BYTES | Force the volume to start at this byte offset. Accepts hex (0x…). For a partition at LBA n use n×512 — LBA 2048 → --offset 0x200000. |
| --no-browser   | Do not auto-open a browser.                                                                                    |
| --dump         | Print structure + replay every operation, then exit. Also honors --offset.                                     |

## 5. Startup output

The terminal lists every decoded volume (including its Fuzix device name
`hda1`–`hda4` or EBR `hda5`+, MBR/EBR slot, blocks × block size, endianness,
and inode/entry count) plus any warnings, then prints a line like:

    ➜  OPEN http://127.0.0.1:8765/   (build 2026-12-22.1 — shown in the page footer)

Every failed click or request prints the real exception here — when in
doubt, look at the terminal.

## 6. Window layout

- **Header**: health dot (green = server reachable, red = connection lost),
  image name and size, active-volume chip, volume dropdown, READ-ONLY badge,
  Reload button, ● Live button (pulses on each update; click to pause).
- **Tab bar**: Browser · Disk map · Treemap · Superblock · Partitions, with a
  one-line filesystem summary on the right.
- **Footer**: format references and the build id — check it to confirm which
  version is serving your page.

**Reload** re-opens the image from disk. Press it after an emulator, ucp or
another tool has modified the image; no restart needed. With the live view
on, this happens automatically (section 7).

## 7. Live view (real-time updates)

With the live patch applied (build 2026-12-18.1+), the header shows a
**● Live** button. While it is on, the explorer follows writes to the image
file automatically — e.g. an emulator writing to the image, or a sync job
mirroring a real card into it.

How it works (and why it costs no CPU):

- A server thread calls stat() on the image twice per second — microseconds
  of work. It compares mtime, size, inode and device, so it catches both
  in-place writes and file replacement (mv over the image).
- Updates are debounced: the view refreshes about 0.5–1 s after writes go
  quiet; during sustained writes it refreshes at least every 3 s. A burst
  of writes produces one refresh, not one per write.
- The browser holds a single long-poll request (/api/watch). The server
  blocks it on a condition variable and answers the instant the image
  changes — nothing polls in a loop. Measured idle cost: < 0.1% of one core.
- A hidden browser tab pauses itself entirely; a failed refresh retries at
  most once per second, so even a server restart cannot cause a hot loop.
- Only the active tab is refreshed, and your place is kept: current
  directory, selected file, tree expansion, map zoom and scroll position,
  and the open inspector. The Live button pulses on each update.

Pausing and resuming:

- Click ● Live to freeze the view (it becomes ○ Paused). The server keeps
  tracking the file; clicking again catches up immediately.
- Manual Reload also notifies every other open browser tab.

What to expect while the OS is writing:

- Fuzix keeps the filesystem marked dirty while mounted (s_fmod=1). During
  heavy write bursts you may briefly see conflict/lost counts or warnings
  that disappear once writes settle — inherent to watching a mounted
  filesystem read-only, not a viewer bug.
- The Superblock tab is the nicest live demo: watch the free-block stack
  and s_tfree change as files are written.

Syncing a real card safely:

- The live view follows the image file, not the physical card. To mirror a
  card, write to a temp file and mv it over the image — the atomic rename
  is the safest pattern (the old mapping stays valid until swapped).
- Avoid in-place truncation (dd without conv=notrunc): a shrinking file can
  crash any mmap reader (SIGBUS) in the small window before the watcher
  swaps in the new file. In-place writes that keep the size (emulators)
  are safe.

## 8. Browser tab

- **Left**: directory tree. Click the caret to expand/collapse, click a name
  to open that directory.
- **Middle**: breadcrumb path and the file table — name, size, mode,
  modified, accessed, changed (FAT: created), inode/entry number.
  Click a directory row to enter it; click a file row to open the detail
  panel. The ↰ .. row goes up.
- **Right**: detail panel — type, size, inode, nlink, uid/gid, mode (symbolic
  and octal), timestamps, device major/minor for special files, data-block
  count and holes, hard links, and all 20 i_addr pointers (18 direct,
  single-indirect, double-indirect; dashed chip = hole).
  - **Preview** opens a modal with up to the first 128 KB of the file as
    Text or Hex. **Download** always fetches the complete file. Esc closes.
- **Search** (top right): plain substring or glob patterns (* ? [ ]),
  case-insensitive. Enter runs it, Esc clears it, "← back" returns to the
  current directory. At most 500 hits are shown.

Note: Fuzix/V7 ctime is the last *inode change*, not creation time. FAT does
store a creation timestamp; the column header changes accordingly.

## 9. Disk map tab

Every block (FAT: sector) of the volume drawn as one colored tile.

Stat tiles across the top:

| Tile             | Primary text        | Secondary text                        |
|------------------|---------------------|---------------------------------------|
| Filesystem       | total size (MB)     | blocks × block size                   |
| Data             | used size (MB)      | used block/sector count               |
| Free             | free size (MB)      | free count · reported s_tfree         |
| Inodes / Entries | used / total        | files · dirs                          |
| Lost             | count               | unaccounted blocks                    |
| Conflicts        | count               | double-claimed blocks                 |

(With patch_map_tiles.py applied, Data and Free lead with the human-readable
size, matching Filesystem. Older builds showed raw counts as primary text.)

Colors — Fuzix: boot (block 0), superblock (amber), inode table (violet),
directory data (green), file data (blue), indirect blocks (pink), free-list
chain (teal), free (dark), lost (brown), CONFLICT (red).
FAT16: boot/BPB, the two FAT copies (copper), fixed root directory, then the
same directory/file/free colors. The legend shows only classes present.

Using the map:

- **Hover** a tile: the info line names the block, its role and owning path.
- **Click** a tile: the inspector opens (lower left) with Hex/Text views.
  Inode-table blocks get an **Inodes** table — click an inode number to jump
  to its file. Directory blocks get **Entries**: the 32-byte directory
  records decoded slot by slot (free slots, and on FAT deleted 0xE5 entries,
  are shown). Files get **Inode** (or **Entry** on FAT) plus Hex/Text.
- **Click a file in the left tree**: its blocks are outlined, everything
  else dimmed, and the map scrolls to its first block.
- **◀ ▶ buttons** (or ArrowUp / ArrowDown) step through the file's blocks or
  through physical blocks. Holes are labeled and shown zero-filled.
- **− / +** zoom changes the tile size (10–32 px).

## 10. Treemap tab

Squarified treemap of the current directory; tile area = recursive size.

- **Balanced** (default): small entries get a 3% floor so they stay visible
  and clickable. **Proportional**: true byte areas; zero-byte entries move
  to clickable chips below the map.
- Click a directory tile to zoom in; ↑ Up or the breadcrumbs to go back.
- Click a file tile for the same detail panel as the Browser tab.

## 11. Superblock tab

Fuzix: struct filesys decoded field by field with byte offsets and meanings —
magic 12742, s_isize, s_fsize, the free-block stack s_free[50], the
free-inode cache s_inode[50], s_fmod (0 = legacy, 1 = DIRTY, 2 = clean),
s_time, s_tfree, s_tinode, s_shift. Also: volume label and geometry when
present, both stacks as chips (chain link highlighted), a hex dump of bytes
0–255, and all fsck-style warnings.

FAT16: the BPB instead — bytes/sector, sectors/cluster, reserved sectors,
FAT copies, root entries, FAT size, totals — with its own hex dump.

## 12. Partitions tab

Decodes the MBR at LBA 0 (signature check `55 AA`) and any chained Extended
Boot Records (EBRs):

- Shows every primary slot (`hda1`–`hda4`) plus all logical partitions
  (`hda5`–`hda15`) discovered along an extended (`0x05`/`0x0F`/`0x85`) chain,
  with columns for partition `#`, Fuzix device (`dev`), boot flag, type name,
  LBA start, block count, size, and detected filesystem.
- Supports up to all 4 primary Fuzix partitions (up to 65,535 blocks / ~32 MiB
  each), mixed FAT16 + Fuzix dual-boot cards (such as `build/dual_sd.img`),
  and logical Fuzix/FAT16 volumes in extended containers.
- Every decoded Fuzix or FAT16 partition gets an **Open** button that switches
  the whole UI to that volume, and the currently selected volume row is
  highlighted.

## 13. Warnings reference

| Warning                          | Meaning / what to do                                            |
|----------------------------------|------------------------------------------------------------------|
| Big-endian filesystem            | Magic 0xC631 — byte-swapped volume; decoded normally.            |
| s_shift=n                        | Non-512-byte blocks; the stock Fuzix kernel refuses to mount these. |
| Image truncated                  | Filesystem claims more blocks than the file holds; missing blocks read as zeros. |
| s_fmod=1 … DIRTY                 | Image captured while mounted; kernel forces read-only and asks for fsck. |
| s_tfree says X … holds Y         | Free-block count mismatch; fsck fixes it.                        |
| s_tinode says X … table shows Y  | Free-inode count mismatch.                                       |
| N block(s) claimed twice         | Corruption — red tiles in the map. Run Fuzix fsck.               |
| N block(s) … lost                | Neither used nor free; fsck pass 2 reclaims them.                |
| Detached inodes                  | Allocated inodes that no name reaches (lost+found candidates).   |

## 14. Keyboard shortcuts

| Key                 | Where              | Action                          |
|---------------------|--------------------|---------------------------------|
| /                   | anywhere           | Jump to Browser, focus search   |
| Enter               | search box         | Run search                      |
| Esc                 | search / modal     | Clear search / close preview    |
| Backspace           | Browser tab        | Parent directory                |
| ArrowUp / ArrowDown | Disk map inspector | Previous / next block           |

## 15. Troubleshooting

- **"port … is busy"** — an old instance is still running:

      lsof -ti:9000 | xargs kill

  or simply omit --port to auto-select a free port.
- **"no Fuzix filesystem found"** — try --offset (LBA n → n×512). FAT12,
  FAT32 and blk400 images are rejected by design.
- **"image file is empty"** — check the path, or re-dd the card.
- **Red health dot** — the server stopped or is unreachable; check the
  terminal.
- **Stale contents after external changes** — press Reload, or turn on Live.
- **Live view not updating** — check the button shows ● Live (not ○ Paused),
  and that the image file itself is changing (the viewer follows the file,
  not a physical card). A hidden browser tab intentionally pauses.
- **Live view reconnecting** — after a server restart the loop backs off
  (0.5–5 s) and recovers on its own; the health dot goes red meanwhile.
- **A click does nothing** — the real error is printed in the terminal.

## 16. HTTP API (for scripting)

All GET unless noted. vol=N selects the volume, path=/… the object.

| Endpoint                  | Returns                              |
|---------------------------|--------------------------------------|
| /api/info                 | Image info + volume list + gen       |
| /api/watch?gen=N          | Long-poll: blocks ≤20 s, returns on change |
| /api/mbr                  | MBR + EBR partitions (`dev`, `fstype`, `vol_id`) |
| /api/tree?files=1         | Directory tree JSON                  |
| /api/list?path=           | One directory                        |
| /api/search?q=            | Name search (≤500 hits)              |
| /api/inode?path=          | Stat + block list + raw inode        |
| /api/dirent?path=         | Decoded 32-byte directory entries    |
| /api/inodeblock?b=        | One inode-table block                |
| /api/map                  | Per-block classes and owners         |
| /api/super                | Decoded superblock / BPB             |
| /api/treemap?path=        | Sizes for the treemap                |
| /api/block?b=N            | Raw block bytes                      |
| /api/file?path=&limit=N   | File bytes (limit optional)          |
| POST /api/reload          | Re-open image; notifies live tabs    |

## 17. Format crib sheet

- Superblock: block 1, magic 12742 (0x31C6) little-endian / 0xC631 big-endian.
- Block 0 reserved for boot; block 1 superblock; blocks 2..s_isize-1 inode table.
- Maximum Fuzix blk512 volume size: 65,535 blocks (~32 MiB at 512 B/block;
  `s_fsize` and `blkno_t` are 16-bit and `0xFFFF` is `NULLBLK`). Default
  `build/fuzix_sd.img` uses 65,535 blocks (`build/dual_sd.img` = 64 MiB total).
- Inode: 64 bytes, 8 per 512-byte block. i_addr: 18 direct pointers +
  single-indirect (256 pointers) + double-indirect → max file ≈ 32 MB at
  512-byte blocks. Pointer 0 = hole (reads as zeros).
- Directory entry: 32 bytes — uint16 d_ino + char d_name[30]; ino 0 = free slot.
- FAT16: BPB in sector 0, two FAT copies, fixed-size root directory, cluster
  chains; no inodes; 32-byte entries with optional LFN chains.

## 18. Safety and limits

- The image is opened read-only; the tool never writes to it.
- Preview caps at 128 KB; Download is unlimited.
- Search returns at most 500 hits.
- The block map is recomputed on each live update (or on Reload when paused).
- Default bind is localhost only; --host 0.0.0.0 exposes the UI to your LAN.
- Live view follows the image file; sync real cards via temp file + mv
  (atomic rename). Avoid in-place truncation — see section 7.
