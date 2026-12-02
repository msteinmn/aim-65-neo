from __future__ import annotations

from dataclasses import dataclass
import math
import mmap
from pathlib import Path
from typing import Callable, Dict, FrozenSet, List, Optional, Set, Tuple, Union

EXPECTED_IMAGE_BYTES = 32 * 1024 * 1024  # 33,554,432 bytes
SECTOR_SIZE = 512
FAT16_DIR_ENTRY_SIZE = 32


@dataclass(frozen=True)
class SdEntry:
    slot_index: int
    name: str
    start_sector: int
    size_bytes: int
    checksum: int
    raw_record: bytes
    start_cluster: int = 0
    attr: int = 0x20


@dataclass(frozen=True)
class SdLayout:
    sector_size: int = SECTOR_SIZE
    expected_image_bytes: int = EXPECTED_IMAGE_BYTES


@dataclass(frozen=True)
class SdSnapshot:
    entries_by_key: Dict[Tuple[int, str], SdEntry]
    claimed_sectors: FrozenSet[int]


def calc_sd_cksum_16(payload: Union[bytes, mmap.mmap]) -> int:
    """16-bit unsigned additive sum over payload bytes."""
    total = 0
    for b in payload:
        total = (total + b) & 0xFFFF
    return total


def _locate_fat16_geometry(buf: mmap.mmap, sector_size: int = SECTOR_SIZE) -> Optional[dict]:
    """Locate FAT16 BPB (MBR partitioned or superfloppy LBA 0) and return geometry dict, or None if unformatted."""
    if len(buf) < sector_size:
        return None
    sec0 = bytes(buf[0:sector_size])
    if sec0[510:512] != b"\x55\xAA":
        return None

    part_lba = 0
    if sec0[54:62] != b"FAT16   ":
        part_type = sec0[0x1BE + 4]
        lba_start = int.from_bytes(sec0[0x1BE + 8 : 0x1BE + 12], "little")
        if part_type in (0x04, 0x06, 0x0E) and (lba_start + 1) * sector_size <= len(buf):
            vbr = bytes(buf[lba_start * sector_size : (lba_start + 1) * sector_size])
            if vbr[510:512] == b"\x55\xAA" and vbr[54:62] == b"FAT16   ":
                part_lba = lba_start
                sec0 = vbr
            else:
                return None
        else:
            return None

    bps = int.from_bytes(sec0[11:13], "little")
    spc = sec0[13]
    rsvd = int.from_bytes(sec0[14:16], "little")
    num_fats = sec0[16]
    root_ents = int.from_bytes(sec0[17:19], "little")
    tot16 = int.from_bytes(sec0[19:21], "little")
    spf = int.from_bytes(sec0[22:24], "little")
    tot32 = int.from_bytes(sec0[32:36], "little")
    tot_secs = tot16 if tot16 != 0 else tot32

    if bps != sector_size or spc == 0 or num_fats == 0 or root_ents == 0 or spf == 0:
        return None

    fat1_lba = part_lba + rsvd
    fat2_lba = fat1_lba + spf
    root_lba = fat1_lba + num_fats * spf
    root_sects = (root_ents * FAT16_DIR_ENTRY_SIZE + sector_size - 1) // sector_size
    data_lba = root_lba + root_sects
    data_secs = tot_secs - (rsvd + num_fats * spf + root_sects)
    max_cluster = (data_secs // spc) + 1

    return {
        "part_lba": part_lba,
        "fat1_lba": fat1_lba,
        "fat2_lba": fat2_lba,
        "root_lba": root_lba,
        "root_sects": root_sects,
        "root_ents": root_ents,
        "data_lba": data_lba,
        "spc": spc,
        "num_fats": num_fats,
        "spf": spf,
        "max_cluster": max_cluster,
    }


def _format_83_name(raw11: bytes) -> str:
    stem = raw11[:8].decode("ascii", errors="replace").rstrip(" ")
    ext = raw11[8:11].decode("ascii", errors="replace").rstrip(" ")
    return f"{stem}.{ext}" if ext else stem


def parse_directory_entries(
    buf: mmap.mmap,
    layout: SdLayout = SdLayout(),
) -> List[SdEntry]:
    """Parse active 32-byte FAT16 root directory entries."""
    geom = _locate_fat16_geometry(buf, layout.sector_size)
    if geom is None:
        return []

    root_off = geom["root_lba"] * layout.sector_size
    root_len = geom["root_sects"] * layout.sector_size
    root_view = buf[root_off : root_off + root_len]
    entries: List[SdEntry] = []

    for slot in range(geom["root_ents"]):
        off = slot * FAT16_DIR_ENTRY_SIZE
        rec = bytes(root_view[off : off + FAT16_DIR_ENTRY_SIZE])
        first = rec[0]
        if first == 0x00:
            break
        if first == 0xE5:
            continue
        attr = rec[11]
        if (attr & 0x0F) == 0x0F or (attr & 0x08):
            continue

        start_clus = int.from_bytes(rec[26:28], "little")
        size_bytes = int.from_bytes(rec[28:32], "little")
        start_sec = (
            geom["data_lba"] + (start_clus - 2) * geom["spc"] if start_clus >= 2 else 0
        )

        # Compute checksum across cluster chain payload if regular file
        cksum = 0
        if not (attr & 0x10) and size_bytes > 0 and start_clus >= 2:
            fat1_off = geom["fat1_lba"] * layout.sector_size
            clus = start_clus
            rem = size_bytes
            clus_bytes = geom["spc"] * layout.sector_size
            while 2 <= clus <= geom["max_cluster"] and rem > 0:
                c_off = (geom["data_lba"] + (clus - 2) * geom["spc"]) * layout.sector_size
                take = min(rem, clus_bytes)
                cksum = (cksum + calc_sd_cksum_16(buf[c_off : c_off + take])) & 0xFFFF
                rem -= take
                nxt = int.from_bytes(buf[fat1_off + clus * 2 : fat1_off + clus * 2 + 2], "little")
                if nxt >= 0xFFF8:
                    break
                clus = nxt

        entries.append(
            SdEntry(
                slot_index=slot,
                name=_format_83_name(rec[0:11]),
                start_sector=start_sec,
                size_bytes=size_bytes,
                checksum=cksum,
                raw_record=rec,
                start_cluster=start_clus,
                attr=attr,
            )
        )

    return entries


def validate_sd_image(
    img_path: Path,
    layout: SdLayout = SdLayout(),
    previous: Optional[SdSnapshot] = None,
) -> SdSnapshot:
    """
    Validate 32 MiB SD image size and FAT16 structural integrity (FAT mirror
    consistency, valid cluster chains, and non-overlapping cluster allocations).
    """
    assert img_path.exists(), f"SD image does not exist: {img_path}"
    file_size = img_path.stat().st_size
    assert file_size == layout.expected_image_bytes, (
        f"SD image size {file_size} != expected {layout.expected_image_bytes}"
    )
    assert file_size % layout.sector_size == 0

    claimed: Set[int] = set()
    by_key: Dict[Tuple[int, str], SdEntry] = {}

    with img_path.open("r+b") as fh:
        with mmap.mmap(fh.fileno(), 0, access=mmap.ACCESS_READ) as buf:
            geom = _locate_fat16_geometry(buf, layout.sector_size)
            if geom is not None:
                fat_bytes = geom["spf"] * layout.sector_size
                fat1_off = geom["fat1_lba"] * layout.sector_size
                fat1 = buf[fat1_off : fat1_off + fat_bytes]
                if geom["num_fats"] >= 2:
                    fat2_off = geom["fat2_lba"] * layout.sector_size
                    fat2 = buf[fat2_off : fat2_off + fat_bytes]
                    assert bytes(fat1) == bytes(fat2), "FAT16 FAT #1 and FAT #2 mirrors diverged"

                entries = parse_directory_entries(buf, layout)
                claimed_clusters: Set[int] = set()

                def _walk_chain(start_clus: int, label: str) -> List[int]:
                    chain: List[int] = []
                    clus = start_clus
                    visited: Set[int] = set()
                    while 2 <= clus <= geom["max_cluster"]:
                        assert clus not in visited, f"Cycle in FAT16 cluster chain for {label!r}"
                        assert clus not in claimed_clusters, (
                            f"Cluster {clus} cross-linked across multiple FAT16 entries"
                        )
                        visited.add(clus)
                        claimed_clusters.add(clus)
                        chain.append(clus)
                        base_sec = geom["data_lba"] + (clus - 2) * geom["spc"]
                        for s in range(base_sec, base_sec + geom["spc"]):
                            claimed.add(s)
                        nxt = int.from_bytes(fat1[clus * 2 : clus * 2 + 2], "little")
                        if nxt >= 0xFFF8:
                            break
                        assert 2 <= nxt <= geom["max_cluster"], (
                            f"Invalid FAT16 next cluster 0x{nxt:04X} in chain for {label!r}"
                        )
                        clus = nxt
                    return chain

                def _validate_subdir(dir_clus: int, parent_clus: int, path_prefix: str) -> None:
                    dir_chain = _walk_chain(dir_clus, path_prefix)
                    clus_bytes = geom["spc"] * layout.sector_size
                    slot_idx = 0
                    for c in dir_chain:
                        c_off = (geom["data_lba"] + (c - 2) * geom["spc"]) * layout.sector_size
                        c_data = bytes(buf[c_off : c_off + clus_bytes])
                        for off in range(0, clus_bytes, FAT16_DIR_ENTRY_SIZE):
                            rec = c_data[off : off + FAT16_DIR_ENTRY_SIZE]
                            first = rec[0]
                            if first == 0x00:
                                return
                            if first == 0xE5:
                                slot_idx += 1
                                continue
                            attr = rec[11]
                            if (attr & 0x0F) == 0x0F or (attr & 0x08):
                                slot_idx += 1
                                continue
                            raw11 = rec[0:11]
                            ent_clus = int.from_bytes(rec[26:28], "little")
                            if raw11 == b".          ":
                                assert ent_clus == dir_clus, (
                                    f"Subdirectory {path_prefix} '.' cluster {ent_clus} != {dir_clus}"
                                )
                                slot_idx += 1
                                continue
                            if raw11 == b"..         ":
                                assert ent_clus == parent_clus, (
                                    f"Subdirectory {path_prefix} '..' cluster {ent_clus} != {parent_clus}"
                                )
                                slot_idx += 1
                                continue
                            ent_name = f"{path_prefix}/{_format_83_name(raw11)}"
                            if ent_clus >= 2:
                                if attr & 0x10:
                                    _validate_subdir(ent_clus, dir_clus, ent_name)
                                else:
                                    _walk_chain(ent_clus, ent_name)
                            slot_idx += 1

                for entry in entries:
                    by_key[(entry.slot_index, entry.name)] = entry
                    if entry.start_cluster < 2:
                        continue
                    if entry.attr & 0x10:
                        _validate_subdir(entry.start_cluster, 0, entry.name)
                    else:
                        _walk_chain(entry.start_cluster, entry.name)

    return SdSnapshot(entries_by_key=by_key, claimed_sectors=frozenset(claimed))
