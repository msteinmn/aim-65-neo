# AIM-65 NEO Calypsi C Examples (`.PGZ` Executables)

This directory contains C example programs targeting **SD-DOS** on the AIM-65 NEO using the **Calypsi 65816** toolchain (`--code-model=large --data-model=large --hosted --cstartup=aim65neo`).

| Source File | Output `.PGZ` (FAT16 8.3) | SD-DOS Command | Description |
| :--- | :--- | :--- | :--- |
| `hello_sddos.c` | `HELLO.PGZ` | `RUN HELLO` | Console `printf`, 64 KB heap `malloc`/`free`, and `stdio` file write/read (`CTEST.TXT`) |
| `test_rtc_sddos.c` | `TESTRTC.PGZ` | `RUN TESTRTC` | DS3231M hardware RTC read/write, standard C `time()`, `sd_rename`, and `sd_unlink` |
| `test_paths_sddos.c` | `PATHS.PGZ` | `RUN PATHS` | Nested path resolution (`..`), cross-directory `sd_rename`, and `sd_unlink` *(requires `/DIR1/SUB` and `/DIR2`)* |
| `test_dirs_sddos.c` | `DIRS.PGZ` | `RUN DIRS` | Directory lifecycle (`sd_mkdir`, `sd_chdir`, `sd_getcwd`, non-empty `sd_rmdir` check, cleanup) |
| `args_sddos.c` | `ARGS.PGZ` | `RUN ARGS ...` | Prints `argc`, `argv[0..N]`, and `argv[argc] == NULL` |
| `copy_sddos.c` | `COPY.PGZ` | `RUN COPY <src> <dst>` | Copies `<src>` to `<dst>` using `argc`/`argv` and `stdio` |

---

## Building the `.PGZ` Executables

Ensure `cc65816`, `as65816`, `ln65816`, and `nlib` from the Calypsi toolchain are in your `PATH`.

1. Build the ROMs, `libaim65neo.a`, and all `.PGZ` executables from the repository root:
   ```bash
   make
   ```
   Or build only the `.PGZ` examples directly:
   ```bash
   make -C calypsi/examples
   ```

2. Built `.PGZ` binaries and `.lst` linker maps are placed in `build/calypsi/pgz/`:
   * `build/calypsi/pgz/HELLO.PGZ`
   * `build/calypsi/pgz/TESTRTC.PGZ`
   * `build/calypsi/pgz/PATHS.PGZ`
   * `build/calypsi/pgz/DIRS.PGZ`

   Override `OUT_DIR` to write `.PGZ` files directly to a mounted SD card or custom folder:
   ```bash
   make -C calypsi/examples OUT_DIR="/Volumes/NO NAME"
   ```

> **FAT16 8.3 Filename Note:** Keep `.PGZ` filenames to **1-8 uppercase characters** plus `.PGZ`. Longer filenames copied from macOS create VFAT short aliases (such as `TEST_P~1.PGZ`) in SD-DOS `DIR` listings.

---

## Mounting the SD-Card on macOS (Finder)

You can mount either a virtual FAT16 SD image (`sdcard.img`) or a physical SD card on macOS so it appears directly in **Finder** under **Locations**.

### Virtual SD Image (`sdcard.img`)

> **Important:** Stop the AIM-65 NEO simulator before mounting `sdcard.img` on macOS. Mounting the same FAT16 image read-write in both macOS and the simulator simultaneously will corrupt the filesystem.

1. **Attach and mount the image** from Terminal (or double-click `sdcard.img` in Finder):
   ```bash
   hdiutil attach sdcard.img
   ```
   macOS prints the device node and mount point (for example, `/Volumes/NO NAME` or `/Volumes/AIM65NEO`), and the disk appears in the **Finder** sidebar under **Locations**.

2. **Open the mounted SD card in a Finder window:**
   ```bash
   open "/Volumes/NO NAME"
   ```
   *(Replace `NO NAME` with the mounted volume name shown by `hdiutil attach`.)*

3. **Copy `.PGZ` executables** via Finder drag-and-drop or Terminal:
   ```bash
   cp build/calypsi/pgz/*.PGZ "/Volumes/NO NAME/"
   ```

4. **Remove macOS hidden `._*` AppleDouble files and eject cleanly:**
   macOS writes hidden metadata files (`._HELLO.PGZ`) on FAT volumes. Strip them and unmount before launching the simulator:
   ```bash
   dot_clean -m "/Volumes/NO NAME"
   hdiutil detach "/Volumes/NO NAME"
   ```
   *(Alternatively, click the **Eject** icon next to the volume in Finder after running `dot_clean`.)*

### Physical SD Card (for Hardware)

1. Insert the FAT16-formatted SD card into your Mac's SD card reader; it mounts automatically in **Finder** under **Locations**.
2. Drag `HELLO.PGZ`, `TESTRTC.PGZ`, `PATHS.PGZ`, and `DIRS.PGZ` from `build/calypsi/pgz/` onto the SD card in Finder.
3. Run `dot_clean -m "/Volumes/<CARD_NAME>"` (optional, keeps `DIR` clean) and click **Eject** in Finder before removing the card.

---

## Running the Examples in SD-DOS

From the AIM-65 NEO Monitor (`<`), enter SD-DOS with `>` and use `RUN` (the `.PGZ` extension is optional):

```text
<>>
SD> RUN HELLO
SD> RUN TESTRTC
SD> RUN DIRS
```

For `PATHS.PGZ`, create its test directories once before running:
```text
SD> MKDIR DIR1
SD> MKDIR DIR1/SUB
SD> MKDIR DIR2
SD> RUN PATHS
```
