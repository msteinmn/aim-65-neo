#!/usr/bin/env python3
"""
fuzix_explorer.py — read-only web viewer for Fuzix filesystem images (SD cards).

    python3 fuzix_explorer.py fuzix_sd.img            # browse (auto free port, opens browser)
    python3 fuzix_explorer.py fuzix_sd.img --dump     # print structure + replay every operation
    python3 fuzix_explorer.py fuzix_sd.img --port 9000 --no-browser

Pure standard library. Image opened strictly read-only (mmap ACCESS_READ).
Format: Fuzix blk512 (magic 12742), per Kernel/include/kernel.h / blk512.c / dev/mbr.h
and https://ronangaillard.com/posts/understanding-the-fuzix-filesystem/
Visual tokens from https://aim65.caliviaconsult.com
"""
import argparse, json, mmap, os, posixpath, struct, sys, threading, traceback, webbrowser, fnmatch, socket, time
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs, quote

BUILD      = '2026-12-22.1'
MAGIC      = 12742
MAGIC_BE   = 0xC631
MAGIC_400  = 12743
ROOTINO    = 1
SB_STRUCT  = 'HHHH50Hh50HBBIHHB'
INO_STRUCT = 'HHHH4I20H'
assert struct.calcsize('<' + SB_STRUCT) == 221
assert struct.calcsize('<' + INO_STRUCT) == 64

FTYPES = {0o100000: 'file', 0o040000: 'dir', 0o020000: 'char',
          0o060000: 'block', 0o010000: 'fifo', 0o140000: 'sock'}
PART_NAMES = {0x01: 'FAT12', 0x04: 'FAT16 <32M', 0x06: 'FAT16', 0x0B: 'FAT32',
              0x0C: 'FAT32 LBA', 0x0E: 'FAT16 LBA', 0x7E: 'Fuzix', 0x7F: 'Fuzix',
              0x80: 'Minix/ELKS', 0x81: 'Minix', 0x82: 'Linux swap', 0x83: 'Linux',
              0x05: 'Extended', 0x0F: 'Extended LBA', 0x85: 'Linux extended'}

class FSError(Exception):
    pass

def iso(t):
    if not t:
        return None
    try:
        return datetime.fromtimestamp(t, tz=timezone.utc).strftime('%Y-%m-%d %H:%M:%S UTC')
    except (OverflowError, OSError, ValueError):
        return None

def permstr(mode):
    t = FTYPES.get(mode & 0o170000)
    c = {'file': '-', 'dir': 'd', 'char': 'c', 'block': 'b', 'fifo': 'p', 'sock': 's'}.get(t, '?')
    out = c
    for i in range(8, -1, -1):
        out += 'rwx'[(2 - i % 3)] if mode & (1 << i) else '-'
    if mode & 0o4000: out = out[:3] + ('s' if mode & 0o100 else 'S') + out[4:]
    if mode & 0o2000: out = out[:6] + ('s' if mode & 0o010 else 'S') + out[7:]
    if mode & 0o1000: out = out[:9] + ('t' if mode & 0o001 else 'T') + out[10:]
    return out

def human(n):
    if n < 1024:
        return f'{n} B'
    for unit in ('KB', 'MB', 'GB'):
        n /= 1024.0
        if n < 1024 or unit == 'GB':
            return f'{n:.1f} {unit}'

def decode_name(raw):
    raw = raw.split(b'\x00', 1)[0]
    try:
        return raw.decode('utf-8')
    except UnicodeDecodeError:
        return raw.decode('latin-1')

def norm(path):
    return posixpath.normpath('/' + (path or '').lstrip('/'))


class Fuzix:
    def __init__(self, mm, base, label):
        self.mm, self.base, self.label = mm, base, label
        self.fstype = 'fuzix'
        self.warnings = []
        self._pcache, self._walk, self._map, self._du = {}, None, None, None
        sb = self._raw(base + 512, 512)
        magic = struct.unpack_from('<H', sb, 0)[0]
        if magic == MAGIC:
            self.endian = '<'
        elif magic == MAGIC_BE:
            self.endian = '>'
            self.warnings.append('Big-endian filesystem (byte-swapped magic).')
        elif magic in (MAGIC_400, 0xC731):
            raise FSError('blk400 variant (400-byte blocks) is not supported')
        else:
            raise FSError('no Fuzix magic')
        u = struct.unpack_from(self.endian + SB_STRUCT, sb, 0)
        (self.mounted, self.isize, self.fsize, self.nfree) = u[0:4]
        self.free   = list(u[4:54])
        self.ninode = u[54]
        self.ifree  = list(u[55:105])
        (self.fmod, self.timeh, self.stime, self.tfree, self.tinode, self.shift) = u[105:111]
        if not (2 <= self.isize < self.fsize):
            raise FSError('bad isize/fsize')
        if self.shift > 4:
            raise FSError('bad s_shift')
        self.bs = 512 << self.shift
        if self.shift:
            self.warnings.append(f's_shift={self.shift}: {self.bs}-byte blocks — the stock kernel refuses these at mount.')
        self.ipb = self.bs // 64
        self.ppb = self.bs // 2
        self.n_inodes = (self.isize - 2) * self.ipb - 1
        self.maxblk = max(0, (len(mm) - base) // self.bs)
        if self.fsize > self.maxblk:
            self.warnings.append(f'Image truncated: filesystem claims {self.fsize} blocks, image holds {self.maxblk}. Missing blocks read as zeros.')
        if self.fmod == 1:
            self.warnings.append('s_fmod=1: filesystem was mounted dirty — Fuzix would force read-only and ask for fsck.')
        root = self.inode(ROOTINO)
        if root['mode'] & 0o170000 != 0o040000:
            raise FSError('root inode is not a directory')

    def _raw(self, off, n):
        end = min(off + n, len(self.mm))
        data = bytes(self.mm[off:end]) if off < end else b''
        return data + b'\x00' * (n - len(data))

    def block(self, b):
        return self._raw(self.base + b * self.bs, self.bs)

    def ptrs(self, b):
        if b not in self._pcache:
            self._pcache[b] = struct.unpack_from(self.endian + f'{self.ppb}H', self.block(b), 0)
        return self._pcache[b]

    def inode(self, n):
        if not 1 <= n <= self.n_inodes:
            raise FSError(f'inode {n} out of range (1..{self.n_inodes})')
        off = self.base + (2 + n // self.ipb) * self.bs + (n % self.ipb) * 64
        v = struct.unpack_from(self.endian + INO_STRUCT, self._raw(off, 64), 0)
        return {'ino': n, 'mode': v[0], 'nlink': v[1], 'uid': v[2], 'gid': v[3],
                'size': v[4], 'atime': v[5], 'mtime': v[6], 'ctime': v[7],
                'addr': list(v[8:28])}

    def meta(self, n):
        d = self.inode(n)
        t = FTYPES.get(d['mode'] & 0o170000, '?')
        d.update(type=t, perms=permstr(d['mode']),
                 atime_s=iso(d['atime']), mtime_s=iso(d['mtime']), ctime_s=iso(d['ctime']))
        if t in ('char', 'block'):
            dev = d['addr'][0]
            d['major'], d['minor'] = dev >> 8, dev & 0xFF
        return d

    def bmap(self, ind, bn):
        a = ind['addr']
        if bn < 18:
            return a[bn]
        bn -= 18
        if bn < self.ppb:
            return self.ptrs(a[18])[bn] if a[18] else 0
        bn -= self.ppb
        if a[19] and bn // self.ppb < self.ppb:
            sub = self.ptrs(a[19])[bn // self.ppb]
            if sub:
                return self.ptrs(sub)[bn % self.ppb]
        return 0

    def iter_data(self, ind):
        nb = (ind['size'] + self.bs - 1) // self.bs
        for bn in range(nb):
            b = self.bmap(ind, bn)
            yield self.block(b) if b else bytes(self.bs)

    def read_file(self, n, limit=None):
        ind = self.inode(n)
        out, left = bytearray(), ind['size'] if limit is None else min(ind['size'], limit)
        for blk in self.iter_data(ind):
            take = min(len(blk), left)
            out += blk[:take]
            left -= take
            if left <= 0:
                break
        return bytes(out)

    def listdir(self, n):
        ind = self.inode(n)
        if ind['mode'] & 0o170000 != 0o040000:
            raise FSError('not a directory')
        data = self.read_file(n)
        ents = []
        for off in range(0, len(data) - 31, 32):
            ino = struct.unpack_from(self.endian + 'H', data, off)[0]
            if ino == 0:
                continue
            name = decode_name(data[off + 2:off + 32])
            if name in ('.', '..'):
                continue
            ents.append({'name': name, 'ino': ino})
        return ents

    def resolve(self, path):
        path = norm(path)
        if path == '/':
            return ROOTINO
        cur = ROOTINO
        for comp in path.split('/')[1:]:
            found = None
            for e in self.listdir(cur):
                if e['name'] == comp:
                    found = e['ino']
                    break
            if found is None:
                return None
            cur = found
        return cur

    def walk(self):
        if self._walk is not None:
            return self._walk
        out, seen, du = [], set(), {}
        def rec(ino, path):
            if ino in seen:
                return 0
            seen.add(ino)
            total = 0
            for e in self.listdir(ino):
                p = (path.rstrip('/') + '/' + e['name'])
                try:
                    m = self.meta(e['ino'])
                except FSError:
                    m = {'ino': e['ino'], 'type': 'bad', 'size': 0, 'mode': 0, 'nlink': 0,
                         'perms': '?---------', 'uid': 0, 'gid': 0,
                         'atime_s': None, 'mtime_s': None, 'ctime_s': None, 'addr': [0]*20}
                out.append((p, e['ino'], m))
                if m['type'] == 'dir':
                    total += rec(e['ino'], p)
                elif m['type'] in ('file',):
                    total += m['size']
            du[ino] = total
            return total
        root = self.meta(ROOTINO)
        out.append(('/', ROOTINO, root))
        rec(ROOTINO, '/')
        self._walk, self._du = out, du
        return out

    def du(self, ino):
        self.walk()
        return self._du.get(ino, 0)

    def paths_of(self, ino):
        return [p for p, i, m in self.walk() if i == ino]

    def blockmap(self):
        if self._map is not None:
            return self._map
        cls = bytearray(self.fsize)
        own = [0] * self.fsize
        cls[0], cls[1] = 1, 2
        for b in range(2, self.isize):
            cls[b] = 3
        conflicts = []
        def claim(b, ino, c):
            if not 0 < b < self.fsize:
                return
            if own[b] and own[b] != ino:
                cls[b] = 8
                conflicts.append(b)
                return
            own[b], cls[b] = ino, c
        allocated = []
        for n in range(1, self.n_inodes + 1):
            ind = self.inode(n)
            if ind['mode'] == 0:
                continue
            allocated.append(n)
            t = FTYPES.get(ind['mode'] & 0o170000)
            if t not in ('file', 'dir'):
                continue
            a = ind['addr']
            if a[18]:
                claim(a[18], n, 6)
            if a[19]:
                claim(a[19], n, 6)
                for sub in self.ptrs(a[19]):
                    if sub:
                        claim(sub, n, 6)
            for bn in range((ind['size'] + self.bs - 1) // self.bs):
                b = self.bmap(ind, bn)
                if b:
                    claim(b, n, 4 if t == 'dir' else 5)
        free, chain, seen = set(), [], set()
        if 0 < self.nfree <= 50:
            link = self.free[0]
            free.update(x for x in self.free[1:self.nfree] if x)
            while link and link < self.fsize and link not in seen:
                seen.add(link)
                chain.append(link)
                free.add(link)
                blk = self.block(link)
                cnt = struct.unpack_from(self.endian + 'H', blk, 0)[0]
                nums = struct.unpack_from(self.endian + '50H', blk, 2)
                cnt = min(cnt, 50)
                free.update(x for x in nums[1:cnt] if x)
                link = nums[0] if cnt else 0
        for b in free:
            if 0 < b < self.fsize:
                if cls[b] in (4, 5, 6):
                    cls[b] = 8
                    conflicts.append(b)
                else:
                    cls[b] = 9
        for b in chain:
            if cls[b] == 9:
                cls[b] = 7
        reached = {i for p, i, m in self.walk()}
        detached = [n for n in allocated if n not in reached]
        counts = {}
        for c in cls:
            counts[c] = counts.get(c, 0) + 1
        warn = list(self.warnings)
        if len(free) != self.tfree:
            warn.append(f's_tfree says {self.tfree} free blocks, the free list holds {len(free)} — fsck would fix this.')
        n_used_ino = len(allocated)
        if self.n_inodes - n_used_ino != self.tinode:
            warn.append(f's_tinode says {self.tinode} free inodes, the table shows {self.n_inodes - n_used_ino}.')
        if conflicts:
            warn.append(f'{len(set(conflicts))} block(s) claimed twice or both free and used — run Fuzix fsck.')
        if counts.get(0):
            warn.append(f'{counts[0]} block(s) neither used nor free ("lost") — fsck pass 2 would reclaim them.')
        if detached:
            warn.append(f'Detached inodes (allocated but no name reaches them): {detached}.')
        first_path = {}
        for p, i, m in self.walk():
            first_path.setdefault(i, p)
        self._map = {'fsize': self.fsize, 'bs': self.bs, 'classes': list(cls), 'owners': own,
                     'paths': {str(i): p for i, p in first_path.items()},
                     'counts': {str(k): v for k, v in counts.items()},
                     'tfree_reported': self.tfree, 'tfree_actual': len(free),
                     'inodes_total': self.n_inodes, 'inodes_used': n_used_ino,
                     'tinode_reported': self.tinode, 'chain': chain,
                     'conflicts': sorted(set(conflicts)), 'detached': detached,
                     'warnings': warn}
        return self._map

    def label_info(self):
        sb = self._raw(self.base + 512, 512)
        for props_off in (254, 258):
            props = struct.unpack_from(self.endian + 'H', sb, props_off)[0]
            if props and props & ~3 == 0:
                lab = sb[props_off + 2:props_off + 34].split(b'\x00')[0]
                if lab and all(32 <= c < 127 for c in lab):
                    geo = struct.unpack_from(self.endian + 'HHHBB', sb, props_off + 34)
                    return {'label': lab.decode('ascii'), 'props': props,
                            'heads': geo[0], 'cylinders': geo[1], 'sectors': geo[2],
                            'skew': geo[3], 'secsize_log2': geo[4]}
        return None

    def superblock(self):
        sb = self._raw(self.base + 512, 512)
        fields = [
            (0,   's_mounted', self.mounted, 'magic — must be 12742 (0x31C6)'),
            (2,   's_isize',  self.isize,  'first data block; inode table = blocks 2..s_isize-1'),
            (4,   's_fsize',  self.fsize,  'total blocks in the filesystem'),
            (6,   's_nfree',  self.nfree,  'height of the free-block stack'),
            (8,   's_free[50]', None,      'free-block stack; [0] is the chain link'),
            (108, 's_ninode', self.ninode, 'height of the free-inode cache'),
            (110, 's_inode[50]', None,    'free-inode cache (refilled by scanning the table)'),
            (210, 's_fmod',   self.fmod,   {0: '0 = legacy (mkfs/ucp)', 1: '1 = DIRTY — kernel forces r/o', 2: '2 = clean unmount'}.get(self.fmod, f'{self.fmod} = non-standard flag')),
            (211, 's_timeh',  self.timeh,  'high bits 32..39 of s_time'),
            (212, 's_time',   self.stime,  iso(self.stime) or 'last superblock update'),
            (216, 's_tfree',  self.tfree,  'total free blocks'),
            (218, 's_tinode', self.tinode, 'total free inodes'),
            (220, 's_shift',  self.shift,  'block size = 512 << s_shift'),
        ]
        hexdump = []
        for off in range(0, 256, 16):
            row = sb[off:off + 16]
            hexs = ' '.join(f'{b:02x}' for b in row)
            asc = ''.join(chr(b) if 32 <= b < 127 else '.' for b in row)
            hexdump.append(f'{off:04x}  {hexs}  {asc}')
        return {'fields': [{'off': o, 'name': n, 'value': v, 'note': d} for o, n, v, d in fields],
                'free_stack': self.free[:max(0, min(self.nfree, 50))],
                'inode_stack': self.ifree[:max(0, min(self.ninode, 50))],
                'endian': 'little' if self.endian == '<' else 'big',
                'bs': self.bs, 'hex': '\n'.join(hexdump),
                'user': self.label_info(), 'warnings': self.blockmap()['warnings'],
                'fmod': self.fmod}

    def info(self):
        m = self.blockmap()
        return {'fstype': 'fuzix', 'label': self.label, 'base': self.base, 'fsize': self.fsize, 'bs': self.bs,
                'isize': self.isize, 'endian': 'little' if self.endian == '<' else 'big',
                'size_bytes': self.fsize * self.bs, 'n_inodes': self.n_inodes,
                'inodes_used': m['inodes_used'], 'tfree': self.tfree,
                'files': sum(1 for p, i, mm in self.walk() if mm['type'] == 'file'),
                'dirs': sum(1 for p, i, mm in self.walk() if mm['type'] == 'dir'),
                'user': self.label_info(), 'warnings': m['warnings'], 'fmod': self.fmod}


class Fat16:
    """Read-only FAT16 volume, interface-compatible with Fuzix for the explorer."""
    fstype = 'fat16'

    def __init__(self, mm, base, label):
        self.mm, self.base, self.label = mm, base, label
        self.warnings = []
        self.endian = '<'
        self.vol_label = None
        bpb = self._raw(base, 512)
        if bpb[510:512] != b'\x55\xAA':
            raise FSError('no FAT boot signature')
        bs = struct.unpack_from('<H', bpb, 11)[0]
        if bs not in (512, 1024, 2048, 4096):
            raise FSError('bad FAT sector size')
        self.bs = bs
        self.sec_per_clus = bpb[13]
        self.rsvd = struct.unpack_from('<H', bpb, 14)[0]
        self.num_fats = bpb[16]
        self.root_ent = struct.unpack_from('<H', bpb, 17)[0]
        tot16 = struct.unpack_from('<H', bpb, 19)[0]
        fatsz16 = struct.unpack_from('<H', bpb, 22)[0]
        tot32 = struct.unpack_from('<I', bpb, 32)[0]
        fatsz32 = struct.unpack_from('<I', bpb, 36)[0]
        self.fatsz = fatsz16 or fatsz32
        self.totsec = tot16 or tot32
        if not (self.sec_per_clus and self.rsvd and self.num_fats in (1, 2) and self.fatsz and self.totsec):
            raise FSError('bad BPB')
        if self.root_ent == 0:
            raise FSError('FAT32 not supported')
        self.root_dir_sectors = ((self.root_ent * 32) + (bs - 1)) // bs
        self.first_data = self.rsvd + self.num_fats * self.fatsz + self.root_dir_sectors
        self.data_sec = self.totsec - self.first_data
        self.count_clusters = self.data_sec // self.sec_per_clus
        if self.count_clusters < 4085:
            raise FSError('FAT12 not supported')
        if self.count_clusters >= 65525:
            raise FSError('FAT32 not supported')
        self.fsize = self.totsec
        self.fat_off = base + self.rsvd * bs
        self.root_off = base + (self.rsvd + self.num_fats * self.fatsz) * bs
        self.data_off = base + self.first_data * bs
        nfat = self.fatsz * bs // 2
        self.fat = list(struct.unpack_from('<%dH' % nfat, self._raw(self.fat_off, self.fatsz * bs), 0))
        self.entries = {1: {'name': '/', 'dir': True, 'cluster': 0, 'size': 0, 'parent': 0,
                            'attr': 0x10, 'raw': b'\x00' * 32, 'ctime': 0, 'mtime': 0, 'atime': 0}}
        self.children = {1: []}
        self._next = 2
        self._read_dir(1, self._raw(self.root_off, self.root_ent * 32))
        self.n_inodes = self._next - 1
        self.ipb = 1
        self._walk = None; self._du = None; self._map = None
        self.maxblk = self.totsec

    def _raw(self, off, n):
        end = min(off + n, len(self.mm))
        d = bytes(self.mm[off:end]) if off < end else b''
        return d + b'\x00' * (n - len(d))

    def block(self, b):
        return self._raw(self.base + b * self.bs, self.bs)

    def _clus_off(self, c):
        return self.data_off + (c - 2) * self.sec_per_clus * self.bs

    def _chain(self, c):
        out, seen = [], set()
        while 2 <= c < self.count_clusters + 2 and c not in seen:
            seen.add(c)
            out.append(c)
            c = self.fat[c] if c < len(self.fat) else 0xFFF8
        return out

    def _chain_data(self, c):
        return b''.join(self._raw(self._clus_off(x), self.sec_per_clus * self.bs) for x in self._chain(c))

    @staticmethod
    def _lfn_part(e):
        return (e[1:11] + e[14:26] + e[28:32]).decode('utf-16-le', 'replace')

    @staticmethod
    def _short_name(e):
        n = bytearray(e[0:8])
        if n and n[0] == 0x05: n[0] = 0xE5
        name = n.decode('ascii', 'replace').rstrip()
        ext = e[8:11].decode('ascii', 'replace').rstrip()
        return name + '.' + ext if ext else name

    @staticmethod
    def _dos_date(d):
        if not d: return 0
        y, m, day = 1980 + ((d >> 9) & 0x7F), (d >> 5) & 0xF, d & 0x1F
        try: return int(datetime(y, max(1, m), max(1, day), tzinfo=timezone.utc).timestamp())
        except (ValueError, OverflowError, OSError): return 0

    @classmethod
    def _dos_dt(cls, d, t):
        base = cls._dos_date(d)
        if not base: return 0
        return base + ((t >> 11) & 0x1F) * 3600 + ((t >> 5) & 0x3F) * 60 + (t & 0x1F) * 2

    def _read_dir(self, parent, data):
        lfn = []
        for i in range(len(data) // 32):
            e = data[i * 32:(i + 1) * 32]
            if e[0] == 0x00: break
            if e[0] == 0xE5: lfn = []; continue
            attr = e[11]
            if attr == 0x0F:
                lfn.append((e[0] & 0x3F, self._lfn_part(e))); continue
            name = self._short_name(e)
            if lfn:
                lfn.sort(key=lambda t: t[0])
                name = ''.join(p for _, p in lfn).split('\x00')[0].split('\uffff')[0]
            lfn = []
            if attr & 0x08:
                self.vol_label = name.strip(); continue
            if name in ('.', '..'): continue
            cluster = struct.unpack_from('<H', e, 26)[0]
            size = struct.unpack_from('<I', e, 28)[0]
            is_dir = bool(attr & 0x10)
            nid = self._next; self._next += 1
            self.entries[nid] = {'name': name, 'dir': is_dir, 'cluster': cluster, 'size': size,
                                 'parent': parent, 'attr': attr, 'raw': e,
                                 'ctime': self._dos_dt(struct.unpack_from('<H', e, 16)[0], struct.unpack_from('<H', e, 14)[0]),
                                 'mtime': self._dos_dt(struct.unpack_from('<H', e, 24)[0], struct.unpack_from('<H', e, 22)[0]),
                                 'atime': self._dos_date(struct.unpack_from('<H', e, 18)[0])}
            self.children[parent].append(nid)
            self.children[nid] = []
            if is_dir and cluster >= 2:
                self._read_dir(nid, self._chain_data(cluster))

    def meta(self, n):
        e = self.entries.get(n)
        if e is None: raise FSError(f'no such entry {n}')
        mode = 0o040755 if e['dir'] else 0o100644
        if e['attr'] & 0x01: mode &= ~0o222
        cl = self._chain(e['cluster']) if e['cluster'] >= 2 else []
        return {'ino': n, 'mode': mode, 'nlink': 1, 'uid': 0, 'gid': 0, 'size': e['size'],
                'atime': e['atime'], 'mtime': e['mtime'], 'ctime': e['ctime'],
                'atime_s': iso(e['atime']), 'mtime_s': iso(e['mtime']), 'ctime_s': iso(e['ctime']),
                'type': 'dir' if e['dir'] else 'file', 'perms': permstr(mode),
                'addr': (cl + [0] * 20)[:20], 'clusters': cl, 'cluster': e['cluster'],
                'attr': e['attr'], 'fat': True}

    def inode(self, n):
        e = self.entries.get(n)
        if e is None: raise FSError(f'no such entry {n}')
        return {'size': e['size'], 'mode': self.meta(n)['mode'], 'cluster': e['cluster']}

    def iter_data(self, ind):
        data = self._chain_data(ind['cluster']) if ind.get('cluster', 0) >= 2 else b''
        for o in range(0, len(data), self.bs):
            yield data[o:o + self.bs]

    def read_file(self, n, limit=None):
        e = self.entries[n]
        data = self._chain_data(e['cluster']) if e['cluster'] >= 2 else b''
        cap = e['size'] if limit is None else min(e['size'], limit)
        return data[:cap]

    def listdir(self, n):
        if n not in self.children: raise FSError('not a directory')
        return [{'name': self.entries[c]['name'], 'ino': c} for c in self.children[n]]

    def resolve(self, path):
        path = norm(path)
        if path == '/': return 1
        cur = 1
        for comp in path.split('/')[1:]:
            nxt = None
            for c in self.children.get(cur, []):
                if self.entries[c]['name'] == comp: nxt = c; break
            if nxt is None: return None
            cur = nxt
        return cur

    def walk(self):
        if self._walk is not None: return self._walk
        out, du = [], {}
        def rec(n, path):
            total = 0
            for c in self.children.get(n, []):
                e = self.entries[c]
                p = path.rstrip('/') + '/' + e['name']
                m = self.meta(c)
                out.append((p, c, m))
                if e['dir']: total += rec(c, p)
                else: total += e['size']
            du[n] = total
            return total
        out.append(('/', 1, self.meta(1)))
        rec(1, '/')
        self._walk, self._du = out, du
        return out

    def du(self, n):
        self.walk(); return self._du.get(n, 0)

    def paths_of(self, n):
        return [p for p, i, m in self.walk() if i == n]

    def blockmap(self):
        if self._map is not None: return self._map
        cls = bytearray(self.totsec); own = [0] * self.totsec
        for s in range(self.rsvd): cls[s] = 1
        for f in range(self.num_fats):
            st = self.rsvd + f * self.fatsz
            for s in range(st, st + self.fatsz): cls[s] = 2
        rs = self.rsvd + self.num_fats * self.fatsz
        for s in range(rs, rs + self.root_dir_sectors): cls[s] = 3; own[s] = 1
        for n, e in self.entries.items():
            if n == 1: continue
            for c in self._chain(e['cluster']):
                s0 = self.first_data + (c - 2) * self.sec_per_clus
                for s in range(s0, s0 + self.sec_per_clus):
                    if s < self.totsec: cls[s] = 4 if e['dir'] else 5; own[s] = n
        for s in range(self.first_data, self.totsec):
            if cls[s] == 0: cls[s] = 9
        counts = {}
        for c in cls: counts[c] = counts.get(c, 0) + 1
        fp = {}
        for p, i, m in self.walk(): fp.setdefault(i, p)
        self._map = {'fsize': self.totsec, 'bs': self.bs, 'classes': list(cls), 'owners': own,
                     'paths': {str(i): p for i, p in fp.items()},
                     'counts': {str(k): v for k, v in counts.items()},
                     'tfree_reported': counts.get(9, 0), 'tfree_actual': counts.get(9, 0),
                     'inodes_total': self.n_inodes, 'inodes_used': self.n_inodes,
                     'tinode_reported': 0, 'chain': [], 'conflicts': [], 'detached': [],
                     'warnings': self.warnings, 'fstype': 'fat16'}
        return self._map

    def label_info(self):
        return {'label': self.vol_label} if self.vol_label else None

    def superblock(self):
        b = self._raw(self.base, 512)
        fields = [
            (11, 'BytsPerSec', self.bs, 'bytes per sector'),
            (13, 'SecPerClus', self.sec_per_clus, 'sectors per cluster'),
            (14, 'RsvdSecCnt', self.rsvd, 'reserved sectors (boot area)'),
            (16, 'NumFATs', self.num_fats, 'number of FAT copies'),
            (17, 'RootEntCnt', self.root_ent, 'root directory entries'),
            (19, 'TotSec16', struct.unpack_from('<H', b, 19)[0], 'total sectors (16-bit)'),
            (22, 'FATSz16', self.fatsz, 'sectors per FAT'),
            (32, 'TotSec32', struct.unpack_from('<I', b, 32)[0], 'total sectors (32-bit)'),
            (3,  'OEMName', b[3:11].decode('ascii', 'replace').strip(), 'formatting tool'),
            (43, 'VolLabel', b[43:54].decode('ascii', 'replace').strip(), 'volume label'),
            (54, 'FilSysType', b[54:62].decode('ascii', 'replace').strip(), 'filesystem type string'),
            (0,  'clusters', self.count_clusters, 'data clusters (FAT16 range 4085..65524)'),
            (0,  'FirstDataSector', self.first_data, 'first sector of cluster 2'),
        ]
        hexd = []
        for off in range(0, 256, 16):
            row = b[off:off + 16]
            hexd.append(f'{off:04x}  ' + ' '.join(f'{x:02x}' for x in row) + '  ' +
                        ''.join(chr(x) if 32 <= x < 127 else '.' for x in row))
        return {'fields': [{'off': o, 'name': n, 'value': v, 'note': d} for o, n, v, d in fields],
                'free_stack': [], 'inode_stack': [], 'endian': 'little', 'bs': self.bs,
                'hex': '\n'.join(hexd), 'user': self.label_info(),
                'warnings': self.warnings, 'fmod': 0, 'fstype': 'fat16'}

    def info(self):
        m = self.blockmap()
        return {'fstype': 'fat16', 'label': self.label, 'base': self.base, 'fsize': self.totsec,
                'bs': self.bs, 'isize': 0, 'endian': 'little', 'size_bytes': self.totsec * self.bs,
                'n_inodes': self.n_inodes, 'inodes_used': self.n_inodes, 'tfree': m['tfree_actual'],
                'files': sum(1 for p, i, mm in self.walk() if mm['type'] == 'file'),
                'dirs': sum(1 for p, i, mm in self.walk() if mm['type'] == 'dir'),
                'user': self.label_info(), 'warnings': self.warnings, 'fmod': 0}


def parse_mbr_entries(mm):
    """Return (has_mbr, sig_hex, entries) covering all 4 primary MBR slots plus any EBR logical partitions."""
    if len(mm) < 512:
        return False, None, []
    sig = bytes(mm[510:512])
    if sig != b'\x55\xAA':
        return False, sig.hex(), []
    entries = []
    ep_offset = 0
    for i in range(4):
        e = bytes(mm[446 + 16 * i:462 + 16 * i])
        t = e[4]
        start, count = struct.unpack_from('<II', e, 8)
        ext = t in (0x05, 0x0F, 0x85)
        if ext and start and not ep_offset:
            ep_offset = start
        entries.append({
            'index': i, 'dev': f'hda{i + 1}', 'source': f'MBR #{i + 1}',
            'boot': e[0], 'type': t,
            'type_name': PART_NAMES.get(t, f'type 0x{t:02X}'),
            'lba_start': start, 'lba_count': count, 'size_bytes': count * 512,
            'extended': ext, 'logical': False,
        })
    if ep_offset:
        br_offset, seen_ebrs, log_num = ep_offset, set(), 5
        while br_offset and br_offset not in seen_ebrs and len(seen_ebrs) < 50:
            seen_ebrs.add(br_offset)
            off = br_offset * 512
            if off + 512 > len(mm):
                break
            br = bytes(mm[off:off + 512])
            if br[510:512] != b'\x55\xAA':
                break
            next_ebr = 0
            for i in range(4):
                e = br[446 + 16 * i:462 + 16 * i]
                t = e[4]
                start, count = struct.unpack_from('<II', e, 8)
                if t == 0 or start == 0:
                    continue
                if t in (0x05, 0x0F, 0x85):
                    next_ebr = ep_offset + start
                    continue
                abs_lba = br_offset + start
                entries.append({
                    'index': log_num - 1, 'dev': f'hda{log_num}', 'source': f'EBR #{log_num}',
                    'boot': e[0], 'type': t,
                    'type_name': PART_NAMES.get(t, f'type 0x{t:02X}'),
                    'lba_start': abs_lba, 'lba_count': count, 'size_bytes': count * 512,
                    'extended': False, 'logical': True,
                })
                log_num += 1
            br_offset = next_ebr
    return True, sig.hex(), entries


def scan_volumes(mm, forced=None):
    cands = []
    if forced is not None:
        cands.append((forced, f'manual offset {forced}'))
    else:
        cands.append((0, 'whole image'))
        has_mbr, _sig, entries = parse_mbr_entries(mm)
        if has_mbr:
            for p in entries:
                if p['type'] == 0 or p['lba_start'] == 0 or p['extended']:
                    continue
                cands.append((
                    p['lba_start'] * 512,
                    f"{p['dev']} · {p['source']} · {p['type_name']} · LBA {p['lba_start']}",
                ))
    vols, seen_bases = [], set()
    for base, label in cands:
        if base in seen_bases:
            continue
        try:
            vols.append(Fuzix(mm, base, label))
            seen_bases.add(base)
            continue
        except FSError:
            pass
        try:
            vols.append(Fat16(mm, base, label))
            seen_bases.add(base)
        except FSError:
            continue
    if not vols and forced is None:
        limit = min(len(mm), 8 * 1024 * 1024)
        for off in range(512, limit, 512):
            if off + 514 > len(mm):
                break
            mg = struct.unpack_from('<H', mm, off + 512)[0]
            if mg in (MAGIC, MAGIC_BE):
                try:
                    vols.append(Fuzix(mm, off, f'found at byte {off}'))
                except FSError:
                    pass
    return vols


class Image:
    def __init__(self, path, forced=None):
        self.path, self.forced = path, forced
        self.lock = threading.Lock()
        self.open()

    def open(self):
        self.f = open(self.path, 'rb')
        try:
            self.mm = mmap.mmap(self.f.fileno(), 0, access=mmap.ACCESS_READ)
        except ValueError:
            self.f.close()
            raise FSError('image file is empty')
        self.vols = scan_volumes(self.mm, self.forced)
        if not self.vols:
            self.mm.close(); self.f.close()
            raise FSError('no Fuzix filesystem found (try --offset BYTES; for a partition at LBA n use n*512)')

    def reload(self):
        with self.lock:
            self.mm.close(); self.f.close()
            self.open()

    def vol(self, vid):
        if not 0 <= vid < len(self.vols):
            raise FSError('no such volume')
        return self.vols[vid]


def tree_payload(fs, include_files=False):
    nodes = {'/': {'name': '/', 'path': '/', 'ino': ROOTINO, 'type': 'dir', 'children': []}}
    for p, i, m in fs.walk():
        if p == '/':
            continue
        parent = posixpath.dirname(p)
        if m['type'] == 'dir':
            node = {'name': posixpath.basename(p), 'path': p, 'ino': i, 'type': 'dir', 'children': []}
            nodes[p] = node
            nodes.get(parent, nodes['/'])['children'].append(node)
        elif include_files:
            nodes.get(parent, nodes['/'])['children'].append(
                {'name': posixpath.basename(p), 'path': p, 'ino': i, 'type': m['type'], 'children': []})
    def sort(n):
        n['children'].sort(key=lambda c: (0 if c['type'] == 'dir' else 1, c['name'].lower()))
        for c in n['children']:
            sort(c)
    sort(nodes['/'])
    return nodes['/']

def list_payload(fs, path):
    ino = fs.resolve(path)
    if ino is None:
        raise FSError(f'no such path: {path}')
    m = fs.meta(ino)
    if m['type'] != 'dir':
        raise FSError('not a directory')
    entries = []
    for e in fs.listdir(ino):
        try:
            em = fs.meta(e['ino'])
        except FSError:
            em = {'ino': e['ino'], 'type': 'bad', 'size': 0, 'perms': '?---------',
                  'nlink': 0, 'uid': 0, 'gid': 0, 'mtime_s': None}
        em['name'] = e['name']
        entries.append(em)
    entries.sort(key=lambda e: (0 if e['type'] == 'dir' else 1, e['name'].lower()))
    path = norm(path)
    return {'path': path, 'parent': posixpath.dirname(path) if path != '/' else None,
            'ino': ino, 'meta': m, 'entries': entries}

def search_payload(fs, q):
    if not q:
        return {'results': [], 'truncated': False}
    glob = any(c in q for c in '*?[')
    pat = q.lower()
    results = []
    for p, i, m in fs.walk():
        if p == '/':
            continue
        name = posixpath.basename(p)
        hit = fnmatch.fnmatchcase(name.lower(), pat) if glob else pat in name.lower()
        if hit:
            em = dict(m)
            em['name'], em['path'] = name, p
            results.append(em)
            if len(results) >= 500:
                return {'results': results, 'truncated': True}
    results.sort(key=lambda e: e['path'].lower())
    return {'results': results, 'truncated': False}

def stat_payload(fs, path):
    ino = fs.resolve(path)
    if ino is None:
        raise FSError(f'no such path: {path}')
    m = fs.meta(ino)
    if getattr(fs, 'fstype', 'fuzix') == 'fat16':
        sectors = []
        e = fs.entries[ino]
        for c in fs._chain(e['cluster']):
            s0 = fs.first_data + (c - 2) * fs.sec_per_clus
            sectors += list(range(s0, s0 + fs.sec_per_clus))
        return {'path': norm(path), 'meta': m, 'links': fs.paths_of(ino),
                'data_blocks': len(sectors), 'holes': 0, 'blocks': sectors,
                'single': 0, 'double': 0, 'raw_inode': e['raw'].hex(), 'fstype': 'fat16'}
    holes = alloc = 0
    blocks = []
    if m['type'] in ('file', 'dir'):
        ind = fs.inode(ino)
        for bn in range((ind['size'] + fs.bs - 1) // fs.bs):
            b = fs.bmap(ind, bn)
            blocks.append(b)
            if b: alloc += 1
            else: holes += 1
    off = fs.base + (2 + ino // fs.ipb) * fs.bs + (ino % fs.ipb) * 64
    raw = fs._raw(off, 64)
    return {'path': norm(path), 'meta': m, 'links': fs.paths_of(ino), 'data_blocks': alloc,
            'holes': holes, 'blocks': blocks, 'single': m['addr'][18], 'double': m['addr'][19],
            'raw_inode': raw.hex(), 'fstype': 'fuzix'}


def dirent_payload(fs, path):
    ino = fs.resolve(path)
    if ino is None:
        raise FSError(f'no such path: {path}')
    m = fs.meta(ino)
    if m['type'] != 'dir':
        raise FSError('not a directory')
    if getattr(fs, 'fstype', 'fuzix') == 'fat16':
        e = fs.entries[ino]
        data = fs._raw(fs.root_off, fs.root_ent * 32) if ino == 1 else fs._chain_data(e['cluster'])
        slots = []
        for i in range(len(data) // 32):
            de = data[i * 32:(i + 1) * 32]
            if de[0] == 0x00:
                slots.append({'slot': i, 'end': True}); break
            deleted = de[0] == 0xE5
            attr = de[11]
            name = fs._short_name(de)
            slots.append({'slot': i, 'deleted': deleted, 'attr': attr, 'name': name,
                          'cluster': struct.unpack_from('<H', de, 26)[0],
                          'size': struct.unpack_from('<I', de, 28)[0],
                          'mtime_s': iso(fs._dos_dt(struct.unpack_from('<H', de, 24)[0], struct.unpack_from('<H', de, 22)[0])),
                          'is_dir': bool(attr & 0x10), 'lfn': attr == 0x0F})
        return {'path': norm(path), 'meta': m, 'bs': fs.bs, 'slots': slots, 'fat': True}
    data = fs.read_file(ino)
    slots = []
    for off in range(0, len(data) - 31, 32):
        d_ino = struct.unpack_from(fs.endian + 'H', data, off)[0]
        name = decode_name(data[off + 2:off + 32])
        target = None
        if d_ino:
            try: target = fs.meta(d_ino)
            except FSError: target = {'type': 'bad', 'ino': d_ino}
        slots.append({'off': off, 'block': off // fs.bs, 'slot': (off % fs.bs) // 32,
                      'd_ino': d_ino, 'd_name': name, 'target': target})
    return {'path': norm(path), 'meta': m, 'bs': fs.bs, 'slots': slots}


def inodeblock_payload(fs, b):
    if getattr(fs, 'fstype', 'fuzix') != 'fuzix':
        raise FSError('not a Fuzix volume')
    if not (2 <= b < fs.isize):
        raise FSError('not an inode-table block')
    base_ino = (b - 2) * fs.ipb
    out = []
    for k in range(fs.ipb):
        n = base_ino + k
        if n < 1 or n > fs.n_inodes:
            out.append({'ino': n, 'reserved': True}); continue
        m = fs.meta(n)
        out.append({'ino': n, 'type': m['type'], 'perms': m['perms'], 'size': m['size'],
                    'nlink': m['nlink'], 'uid': m['uid'], 'gid': m['gid'],
                    'mtime_s': m['mtime_s'], 'free': m['mode'] == 0})
    return {'block': b, 'first_ino': base_ino, 'inodes': out}


def mbr_payload():
    mm = IMG.mm
    has_mbr, sig_hex, entries = parse_mbr_entries(mm)
    vol_by_base = {v.base: (vi, v) for vi, v in enumerate(IMG.vols)}
    parts = []
    for e in entries:
        p = dict(e, is_fuzix=False, fstype=None, vol_id=None)
        if p['type'] != 0 and p['lba_start'] != 0 and not p['extended']:
            hit = vol_by_base.get(p['lba_start'] * 512)
            if hit is not None:
                vi, v = hit
                p['vol_id'] = vi
                p['fstype'] = getattr(v, 'fstype', 'fuzix')
                p['is_fuzix'] = (p['fstype'] == 'fuzix')
            else:
                off = p['lba_start'] * 512 + 512
                if off + 2 <= len(mm) and struct.unpack_from('<H', mm, off)[0] in (MAGIC, MAGIC_BE):
                    p['is_fuzix'] = True
        parts.append(p)
    return {'has_mbr': has_mbr, 'signature': sig_hex, 'image_size': len(mm), 'partitions': parts}

def treemap_payload(fs, path):
    lp = list_payload(fs, path)
    out = []
    for e in lp['entries']:
        size = fs.du(e['ino']) if e['type'] == 'dir' else e.get('size', 0)
        out.append({'name': e['name'], 'ino': e['ino'], 'type': e['type'],
                    'size': size, 'own_size': e.get('size', 0)})
    return {'path': lp['path'], 'parent': lp['parent'], 'entries': out,
            'total': sum(e['size'] for e in out)}


class Handler(BaseHTTPRequestHandler):
    server_version = 'FuzixExplorer/' + BUILD
    protocol_version = 'HTTP/1.1'

    def log_message(self, fmt, *a):
        sys.stderr.write("  %s\n" % (fmt % a))

    def _send(self, body, ctype='application/json; charset=utf-8', code=200, extra=None):
        if isinstance(body, str):
            body = body.encode('utf-8')
        self.send_response(code)
        self.send_header('Content-Type', ctype)
        self.send_header('Content-Length', str(len(body)))
        self.send_header('Cache-Control', 'no-store')
        self.send_header('Access-Control-Allow-Origin', '*')
        self.send_header('Connection', 'close')
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.close_connection = True
        try:
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def _json(self, obj, code=200):
        self._send(json.dumps(obj), code=code)

    def _err(self, msg, code=400):
        self._json({'error': msg}, code)

    def _fail(self, e):
        traceback.print_exc()
        try:
            self._err(f'{type(e).__name__}: {e}', 500)
        except Exception:
            self.close_connection = True

    def do_POST(self):
        try:
            if urlparse(self.path).path == '/api/reload':
                IMG.reload(); bump_gen()
                return self._json(info_payload())
            return self._err('not found', 404)
        except Exception as e:
            self._fail(e)

    def do_GET(self):
        try:
            u = urlparse(self.path)
            q = {k: v[0] for k, v in parse_qs(u.query).items()}
            route = u.path
            if route == '/':
                return self._send(PAGE, 'text/html; charset=utf-8')
            if route == '/api/watch':
                return self._json(watch_payload(int(q.get('gen', '0'))))
            if route == '/api/info':
                return self._json(info_payload())
            if route == '/api/mbr':
                return self._json(mbr_payload())
            fs = IMG.vol(int(q.get('vol', '0')))
            path = q.get('path', '/')
            if route == '/api/tree':    return self._json(tree_payload(fs, q.get('files') == '1'))
            if route == '/api/list':    return self._json(list_payload(fs, path))
            if route == '/api/search':  return self._json(search_payload(fs, q.get('q', '')))
            if route == '/api/inode':   return self._json(stat_payload(fs, path))
            if route == '/api/dirent':  return self._json(dirent_payload(fs, path))
            if route == '/api/inodeblock': return self._json(inodeblock_payload(fs, int(q.get('b','0'))))
            if route == '/api/map':     return self._json(fs.blockmap())
            if route == '/api/super':   return self._json(fs.superblock())
            if route == '/api/treemap': return self._json(treemap_payload(fs, path))
            if route == '/api/block':
                b = int(q.get('b', '0'))
                if not 0 <= b < fs.fsize:
                    return self._err('block out of range', 404)
                return self._send(fs.block(b), 'application/octet-stream')
            if route == '/api/file':
                ino = fs.resolve(path)
                if ino is None:
                    return self._err('no such path', 404)
                ind = fs.inode(ino)
                if ind['mode'] & 0o170000 == 0o040000:
                    return self._err('is a directory')
                limit = int(q.get('limit', '0'))
                name = posixpath.basename(norm(path)) or 'file'
                if limit > 0:
                    return self._send(fs.read_file(ino, min(limit, 8 * 1024 * 1024)),
                                      'application/octet-stream')
                self.send_response(200)
                self.send_header('Content-Type', 'application/octet-stream')
                self.send_header('Content-Length', str(ind['size']))
                self.send_header('Content-Disposition', f"attachment; filename*=UTF-8''{quote(name)}")
                self.send_header('Connection', 'close')
                self.end_headers()
                self.close_connection = True
                left = ind['size']
                for blk in fs.iter_data(ind):
                    take = min(len(blk), left)
                    self.wfile.write(blk[:take]); left -= take
                    if left <= 0:
                        break
                return
            return self._err('not found', 404)
        except FSError as e:
            return self._err(str(e), 404)
        except (BrokenPipeError, ConnectionResetError):
            self.close_connection = True
        except Exception as e:
            self._fail(e)


def info_payload():
    st = os.stat(IMG.path)
    return {'build': BUILD, 'gen': WATCH['gen'],
            'image': {'name': os.path.basename(IMG.path), 'size': st.st_size,
                      'mtime': iso(int(st.st_mtime))},
            'volumes': [dict(v.info(), id=i) for i, v in enumerate(IMG.vols)]}


def do_dump(path, forced):
    print(f'== {path}  {os.path.getsize(path)} bytes ({human(os.path.getsize(path))}) ==')
    with open(path, 'rb') as f:
        head = f.read(8192)
    print('MBR signature:', head[510:512].hex(), '(expect 55aa)')
    for i in range(4):
        e = head[446 + 16 * i:462 + 16 * i]
        print(f'  part{i}: type=0x{e[4]:02x} lba_start={struct.unpack_from("<I", e, 8)[0]} '
              f'lba_count={struct.unpack_from("<I", e, 12)[0]}')
    img = Image(path, forced)
    print('volumes:', len(img.vols))
    for i, fs in enumerate(img.vols):
        if getattr(fs, 'fstype', 'fuzix') == 'fuzix':
            print(f'\n[{i}] {fs.label} base={fs.base} endian={"LE" if fs.endian == "<" else "BE"} '
                  f'bs={fs.bs} isize={fs.isize} fsize={fs.fsize} shift={fs.shift} '
                  f'n_inodes={fs.n_inodes} fmod={fs.fmod}')
            print(f'    nfree={fs.nfree} ninode={fs.ninode} tfree={fs.tfree} tinode={fs.tinode}')
        else:
            print(f'\n[{i}] {fs.label} base={fs.base} fstype=fat16 bs={fs.bs} '
                  f'totsec={fs.totsec} clusters={fs.count_clusters} entries={fs.n_inodes}')
        w = fs.walk()
        print('    paths:', len(w))
        for p, ino, m in w:
            s = stat_payload(fs, p)
            print(f'    OK  {p:40s} {m["type"]:5s} size={m.get("size", 0):8d} '
                  f'blocks={s["data_blocks"]} holes={s["holes"]}')
        for p, ino, m in w:
            if m['type'] == 'dir':
                treemap_payload(fs, p)
        print('    all treemap/list/inode operations: OK')


# ---- live view: change watcher + long-poll (zero busy-looping) ----
WATCH = {'gen': 0, 'cond': threading.Condition()}

def _sig(path):
    st = os.stat(path)
    return (st.st_mtime_ns, st.st_size, st.st_ino, st.st_dev)

def bump_gen():
    with WATCH['cond']:
        WATCH['gen'] += 1
        WATCH['cond'].notify_all()

def watcher(path, forced):
    # stat() twice a second (microseconds of work), debounce write bursts,
    # rebuild the Image only after the file goes quiet, notify waiters.
    global IMG
    try:
        last = _sig(path)
    except OSError:
        last = None
    changed_at = 0.0
    def rebuild():
        global IMG
        try:
            new = Image(path, forced)
        except (OSError, FSError):
            return
        IMG = new  # atomic swap; in-flight requests keep the old object alive
        bump_gen()
    while True:
        time.sleep(0.5)
        try:
            sig = _sig(path)
        except OSError:
            continue
        now = time.monotonic()
        if sig != last:
            last = sig
            if not changed_at:
                changed_at = now
            elif now - changed_at >= 3.0:
                rebuild()
                changed_at = 0.0
            continue
        if changed_at and now - changed_at >= 0.4:
            rebuild()
            changed_at = 0.0

def watch_payload(gen):
    deadline = time.monotonic() + 20.0
    with WATCH['cond']:
        while WATCH['gen'] == gen:
            left = deadline - time.monotonic()
            if left <= 0:
                break
            WATCH['cond'].wait(left)
        g = WATCH['gen']
    try:
        st = os.stat(IMG.path)
        mtime, size = st.st_mtime, st.st_size
    except OSError:
        mtime, size = 0, 0
    return {'gen': g, 'mtime': mtime, 'size': size}


def main():
    global IMG
    ap = argparse.ArgumentParser(description='Read-only web viewer for Fuzix filesystem images.')
    ap.add_argument('image')
    ap.add_argument('--port', type=int, default=None, help='fixed port (default: auto free port from 8765)')
    ap.add_argument('--host', default='127.0.0.1')
    ap.add_argument('--offset', type=lambda s: int(s, 0), default=None)
    ap.add_argument('--no-browser', action='store_true')
    ap.add_argument('--dump', action='store_true', help='print structure + replay every operation, then exit')
    args = ap.parse_args()
    try:
        IMG = Image(args.image, args.offset)
    except (OSError, FSError) as e:
        print(f'error: {e}', file=sys.stderr)
        sys.exit(1)
    if args.dump:
        do_dump(args.image, args.offset)
        return
    print(f'FUZIX EXPLORER {BUILD} · read-only · {args.image} ({human(os.path.getsize(args.image))})')
    for i, v in enumerate(IMG.vols):
        print(f'  [{i}] {v.label} · {v.fsize} blocks × {v.bs} B · '
              f'{"little" if v.endian == "<" else "big"}-endian · {v.n_inodes} inodes')
        for w in v.warnings:
            print(f'      ! {w}')
    threading.Thread(target=watcher, args=(args.image, args.offset), daemon=True).start()
    srv = None
    if args.port is not None:
        try:
            srv = ThreadingHTTPServer((args.host, args.port), Handler)
        except OSError:
            print(f'error: port {args.port} is busy — an old instance is probably still running.\n'
                  f'       kill it with:  lsof -ti:{args.port} | xargs kill\n'
                  f'       or omit --port to auto-select a free port.', file=sys.stderr)
            sys.exit(1)
    else:
        for p in range(8765, 8805):
            try:
                srv = ThreadingHTTPServer((args.host, p), Handler)
                break
            except OSError:
                continue
        if srv is None:
            print('error: no free port in 8765..8804', file=sys.stderr)
            sys.exit(1)
    port = srv.server_address[1]
    url = f'http://{args.host}:{port}/'
    print(f'\n  ➜  OPEN {url}   (build {BUILD} — shown in the page footer)')
    print('     Ctrl+C to quit. If a click ever fails, the real error prints here.\n')
    if not args.no_browser:
        threading.Timer(0.4, lambda: webbrowser.open(url)).start()
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        print('\nbye.')


# ---------------- the web page (design tokens from aim65.caliviaconsult.com) ----------------
PAGE = r"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>AIM-65 NEO SD-Card Explorer</title>
<link rel="icon" href="data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 32 32'%3E%3Crect width='32' height='32' rx='7' fill='%2304070c'/%3E%3Ccircle cx='16' cy='16' r='6' fill='%233ffb8c'/%3E%3C/svg%3E">
<link rel="preconnect" href="https://fonts.googleapis.com">
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link href="https://fonts.googleapis.com/css2?family=Exo:ital,wght@0,100..900;1,100..900&display=swap" rel="stylesheet">
<style>
:root{
  --ink:#04070c; --ink2:#080d15; --surface:#0e1520; --surface2:#131c28;
  --line:#1e2b3a; --line2:#2a3c50;
  --text:#e9f1f8; --dim:#9db0c2; --faint:#7b8fa3;
  --phos:#3ffb8c; --phos-soft:rgba(63,251,140,.16);
  --blue:#4c9fff; --amber:#ffb454; --red:#ff5f56; --violet:#a97bff;
  --copper:#c9922e; --copper-lit:#f0b954;
  --exo:'Exo','Segoe UI',system-ui,-apple-system,sans-serif;
  --mono:"SF Mono","Fira Code",Menlo,Consolas,monospace;
}
*{margin:0;padding:0;box-sizing:border-box}
html{scrollbar-width:thin;scrollbar-color:var(--line2) var(--ink)}
::-webkit-scrollbar{width:10px;height:10px}::-webkit-scrollbar-thumb{background:var(--line2);border-radius:5px}
::-webkit-scrollbar-thumb:hover{background:var(--phos)}::-webkit-scrollbar-track{background:var(--ink2)}
body{font-family:var(--exo);background:var(--ink);color:var(--text);line-height:1.6;-webkit-font-smoothing:antialiased}
button{font:inherit;color:inherit;background:none;border:none;cursor:pointer}
a{color:var(--phos);text-decoration:none}a:hover{text-decoration:underline}
.hidden{display:none!important}
.nav{height:64px;display:flex;align-items:center;justify-content:space-between;gap:14px;
  padding:0 20px;background:var(--ink2);border-bottom:1px solid var(--line);position:sticky;top:0;z-index:30}
.brand{display:flex;align-items:center;gap:12px;min-width:0}
.dot{width:12px;height:12px;border-radius:50%;background:var(--phos);box-shadow:0 0 14px var(--phos-soft),0 0 4px var(--phos);flex:none}
.dot.dead{background:var(--red);box-shadow:0 0 14px rgba(255,95,86,.4)}
.title{font-weight:700;font-size:16px;letter-spacing:.06em}
.kicker{font-family:var(--mono);font-size:9.5px;letter-spacing:.2em;color:var(--faint);text-transform:uppercase;white-space:nowrap}
.nav-right{display:flex;align-items:center;gap:10px;flex-wrap:wrap;justify-content:flex-end}
#imgname{font-family:var(--mono);font-size:11px;color:var(--dim);max-width:30vw;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
select{font-family:var(--mono);font-size:11px;background:var(--surface);color:var(--text);
  border:1px solid var(--line2);border-radius:8px;padding:7px 9px;max-width:44vw}
.chip{font-family:var(--mono);font-size:9.5px;letter-spacing:.14em;padding:4px 9px;border-radius:20px;border:1px solid var(--line2);color:var(--dim);white-space:nowrap}
.chip.ro{color:var(--phos);border-color:rgba(63,251,140,.4)}
.btn{font-family:var(--mono);font-size:10.5px;letter-spacing:.1em;text-transform:uppercase;
  background:var(--surface);border:1px solid var(--line2);border-radius:8px;padding:7px 12px;color:var(--dim);transition:.15s}
.btn:hover{border-color:var(--phos);color:var(--phos);background:var(--phos-soft)}
.btn:disabled{opacity:.35;cursor:default}
.btn.on{border-color:var(--phos);color:var(--phos);background:var(--phos-soft)}
.tabs{display:flex;align-items:center;gap:2px;padding:0 20px;background:var(--ink2);border-bottom:1px solid var(--line);position:sticky;top:64px;z-index:29}
.tabs button{font-family:var(--mono);font-size:11px;letter-spacing:.14em;color:var(--faint);padding:11px 14px;border-bottom:2px solid transparent}
.tabs button:hover{color:var(--dim)}
.tabs button.active{color:var(--phos);border-bottom-color:var(--phos)}
#fsline{margin-left:auto;font-family:var(--mono);font-size:10.5px;color:var(--faint);white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
main{padding:16px 20px;max-width:1600px;margin:0 auto}
.panel{display:none}.panel.active{display:block}
#tab-browser.active{display:grid;grid-template-columns:235px 1fr;gap:14px;align-items:start}
#tab-browser.withdetail.active{grid-template-columns:235px 1fr 305px}
#tree{background:var(--surface);border:1px solid var(--line);border-radius:12px;padding:8px 4px;
  position:sticky;top:118px;max-height:calc(100vh - 140px);overflow:auto;font-family:var(--mono);font-size:12.5px}
.trow{display:flex;align-items:center;gap:5px;padding:3px 6px;border-radius:6px;cursor:pointer;white-space:nowrap}
.trow:hover{background:var(--surface2)}
.trow.active{background:var(--phos-soft);color:var(--phos)}
.caret{width:13px;color:var(--faint);flex:none;text-align:center}
.tlab{overflow:hidden;text-overflow:ellipsis}
.content{min-width:0;overflow-x:auto}
#files{min-width:900px}
.toolbar{display:flex;align-items:center;gap:12px;margin-bottom:10px;flex-wrap:wrap}
#crumbs,#tmcrumbs{font-family:var(--mono);font-size:12.5px;color:var(--dim);display:flex;flex-wrap:wrap;align-items:center;gap:2px;min-width:0}
#crumbs span.c,#tmcrumbs span.c{cursor:pointer;padding:2px 4px;border-radius:5px}
#crumbs span.c:hover,#tmcrumbs span.c:hover{color:var(--phos);background:var(--phos-soft)}
#crumbs .sep,#tmcrumbs .sep{color:var(--faint)}
#search{margin-left:auto;font-family:var(--mono);font-size:12px;background:var(--surface);color:var(--text);
  border:1px solid var(--line2);border-radius:8px;padding:8px 12px;width:min(320px,100%);outline:none}
#search:focus{border-color:var(--phos)}
.warnbar{font-family:var(--mono);font-size:11px;color:var(--amber);border:1px solid rgba(255,180,84,.35);
  background:rgba(255,180,84,.07);border-radius:10px;padding:8px 12px;margin-bottom:10px;line-height:1.7}
table{width:100%;border-collapse:collapse;background:var(--surface);border:1px solid var(--line);border-radius:12px;overflow:hidden}
thead th{font-family:var(--mono);font-size:10px;letter-spacing:.13em;text-transform:uppercase;color:var(--faint);
  text-align:left;padding:9px 12px;border-bottom:1px solid var(--line);background:var(--ink2)}
tbody td{padding:7px 12px;border-bottom:1px solid var(--line);font-size:13px}
tbody tr:last-child td{border-bottom:none}
tbody tr{cursor:pointer}
tbody tr:hover{background:var(--surface2)}
tbody tr.selected{background:var(--phos-soft);box-shadow:inset 2px 0 0 var(--phos)}
#parttable tbody tr.active{background:var(--phos-soft);box-shadow:inset 3px 0 0 var(--phos)}
#parttable tbody tr.active td{color:var(--text)}
.activevol{display:inline-flex;align-items:center;gap:8px;font-family:var(--mono);font-size:12px;padding:6px 12px;border-radius:9px;border:1px solid var(--line2);background:var(--surface)}
.activevol .av-type{font-weight:700;letter-spacing:.08em;padding:2px 8px;border-radius:5px}
.activevol.fuzix .av-type{color:#04070c;background:var(--phos)}
.activevol.fat .av-type{color:#04070c;background:var(--blue)}
.activevol .av-label{color:var(--text);max-width:22vw;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.activevol .av-size{color:var(--faint)}
@media(max-width:1100px){.activevol .av-label{display:none}}
td.name{font-family:var(--mono);font-size:12.5px}
td.num,th.num{text-align:right;font-family:var(--mono);font-size:12px;color:var(--dim);white-space:nowrap}
td.dim{color:var(--dim);font-family:var(--mono);font-size:11.5px;white-space:nowrap}
td.path{font-family:var(--mono);font-size:11px;color:var(--faint);max-width:340px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.tbadge{display:inline-flex;align-items:center;justify-content:center;width:17px;height:17px;border-radius:4px;
  font-family:var(--mono);font-size:9.5px;margin-right:8px;border:1px solid;vertical-align:-3px}
.tb-dir{color:var(--phos);border-color:rgba(63,251,140,.5);background:var(--phos-soft)}
.tb-file{color:var(--blue);border-color:rgba(76,159,255,.5);background:rgba(76,159,255,.12)}
.tb-char,.tb-block{color:var(--amber);border-color:rgba(255,180,84,.5);background:rgba(255,180,84,.1)}
.tb-fifo,.tb-sock{color:var(--violet);border-color:rgba(169,123,255,.5);background:rgba(169,123,255,.1)}
.tb-bad{color:var(--red);border-color:rgba(255,95,86,.6);background:rgba(255,95,86,.12)}
.empty{font-family:var(--mono);color:var(--faint);font-size:12px;padding:20px;text-align:center}
#detail,#tmdetail{background:var(--surface);border:1px solid var(--line);border-radius:12px;padding:14px;
  position:sticky;top:118px;max-height:calc(100vh - 140px);overflow:auto;font-size:12.5px}
#detail h3,#tmdetail h3{font-family:var(--mono);font-size:13px;word-break:break-all;margin-bottom:2px;padding-right:20px}
#detail .sub,#tmdetail .sub{font-family:var(--mono);font-size:10px;color:var(--faint);letter-spacing:.1em;text-transform:uppercase;margin-bottom:10px}
#detail .x,#tmdetail .x{position:absolute;top:10px;right:12px;color:var(--faint);font-size:15px}
.dgrid{display:grid;grid-template-columns:auto 1fr;gap:3px 12px;font-family:var(--mono);font-size:11.5px;margin-bottom:10px}
.dgrid .k{color:var(--faint)}
.dgrid .v{color:var(--text);word-break:break-all}
.addrs{display:flex;flex-wrap:wrap;gap:4px;margin:8px 0}
.addr{font-family:var(--mono);font-size:10px;padding:2px 6px;border-radius:4px;border:1px solid var(--line2);color:var(--blue)}
.addr.hole{color:var(--faint);border-style:dashed}
.addr.ind{color:var(--amber)}
.addr.dbl{color:var(--copper-lit)}
.dactions{display:flex;gap:8px;margin-top:10px;flex-wrap:wrap}
.links{font-family:var(--mono);font-size:10.5px;color:var(--dim);margin-bottom:8px;word-break:break-all}
.stats{display:grid;grid-template-columns:repeat(auto-fit,minmax(140px,1fr));gap:10px;margin-bottom:12px}
.stat{background:var(--surface);border:1px solid var(--line);border-radius:12px;padding:9px 13px}
.stat .l{font-family:var(--mono);font-size:9.5px;letter-spacing:.15em;color:var(--faint);text-transform:uppercase}
.stat .v{font-family:var(--mono);font-size:16px;color:var(--phos);margin-top:2px}
.stat .s{font-family:var(--mono);font-size:10px;color:var(--dim)}
.legend{display:flex;flex-wrap:wrap;gap:7px}
.lg{display:inline-flex;align-items:center;gap:6px;font-family:var(--mono);font-size:10.5px;color:var(--dim);
  border:1px solid var(--line);border-radius:16px;padding:3px 10px;background:var(--surface)}
.lg i{width:10px;height:10px;border-radius:2px;display:inline-block}
.mapinfo{font-family:var(--mono);font-size:12px;color:var(--dim);margin-top:8px;min-height:20px}
.mapinfo b{color:var(--phos);font-weight:normal}
#tab-map.active{display:grid;grid-template-columns:clamp(300px,27vw,560px) 1fr;gap:14px;align-items:start}
.mapside{position:sticky;top:118px;height:calc(100vh - 140px);display:flex;flex-direction:column;gap:8px;min-width:0}
.mapside-head{font-family:var(--mono);font-size:10px;letter-spacing:.18em;color:var(--faint);text-transform:uppercase;padding:0 4px;display:flex;justify-content:space-between;align-items:center}
#maptree{background:var(--surface);border:1px solid var(--line);border-radius:12px;padding:8px 4px;overflow:auto;
  font-family:var(--mono);font-size:13px;flex:1 1 40%;min-height:120px}
#maptree .tbadge{width:15px;height:15px;font-size:9px;margin-right:6px;vertical-align:-2px}
#maptree .trow{padding:3px 6px}
#inspector{background:var(--surface);border:1px solid var(--line);border-radius:12px;padding:14px;overflow:auto;
  flex:1 1 60%;min-height:240px;font-size:13px;position:relative}
#inspector h3{font-family:var(--mono);font-size:14px;word-break:break-all;margin-bottom:2px;padding-right:18px}
#inspector .sub{font-family:var(--mono);font-size:10.5px;color:var(--faint);letter-spacing:.06em;text-transform:uppercase;margin-bottom:8px;word-break:break-all}
#inspector .x{position:absolute;top:8px;right:10px;color:var(--faint);font-size:15px}
#inspector .dgrid{font-size:12px;gap:3px 12px;margin-bottom:8px}
.inspnav{display:flex;align-items:center;gap:6px;margin:8px 0;flex-wrap:wrap}
.inspnav .btn{padding:4px 10px}
.inspnav .pos{font-family:var(--mono);font-size:11.5px;color:var(--dim)}
.inspview{display:flex;gap:6px;margin:8px 0;flex-wrap:wrap}
.inspview .btn{padding:5px 11px}
#insppre{font-size:12px;line-height:1.55;white-space:pre;color:var(--text)}
.role-desc{font-family:var(--mono);font-size:11.5px;color:var(--dim);line-height:1.6;margin:6px 0 10px;
  border-left:2px solid var(--phos);padding-left:10px}
.dirent-note{font-family:var(--mono);font-size:11px;color:var(--faint);margin-bottom:10px;line-height:1.6}
.dirent-note b{color:var(--dim);font-weight:normal}
.dirent{border:1px solid var(--line);border-radius:8px;padding:8px 10px;margin-bottom:8px;background:var(--ink2)}
.dirent.free{opacity:.55}
.de-head{display:flex;align-items:center;gap:7px;font-family:var(--mono);font-size:13px;margin-bottom:4px}
.de-slot{color:var(--faint);font-size:10px}
.de-name{color:var(--text);word-break:break-all}
.de-fields{display:flex;flex-wrap:wrap;gap:3px 14px;font-family:var(--mono);font-size:11.5px;color:var(--dim)}
.de-fields b{color:var(--faint);font-weight:normal}
.inode-note{font-family:var(--mono);font-size:11px;color:var(--amber);margin:6px 0 10px;line-height:1.6}
.ifield{margin-bottom:8px;font-family:var(--mono)}
.ifield .n{color:var(--phos);font-size:12px}
.ifield .val{color:var(--text);font-size:12px;word-break:break-all}
.ifield .desc{color:var(--faint);font-size:10.5px}
.permgrid{display:flex;gap:4px;margin:6px 0;flex-wrap:wrap}
.perm{font-family:var(--mono);font-size:11px;padding:3px 8px;border-radius:5px;border:1px solid var(--line2);color:var(--dim)}
.perm.on{color:var(--phos);border-color:rgba(63,251,140,.5);background:var(--phos-soft)}
.itab{width:100%;border-collapse:collapse;font-family:var(--mono);font-size:11px;margin:6px 0}
.itab td,.itab th{padding:3px 6px;border-bottom:1px solid var(--line);text-align:left}
.itab th{color:var(--faint);font-size:9.5px;text-transform:uppercase}
.itab .ino-link{color:var(--phos);cursor:pointer}
.mapmain{min-width:0}
.mapbar{display:flex;align-items:flex-start;gap:10px;justify-content:space-between;flex-wrap:wrap;margin-bottom:10px}
.zoomctl{display:flex;gap:6px;align-items:center}
.zoomctl .btn{padding:4px 11px;font-size:13px}
.zoomctl .zl{font-family:var(--mono);font-size:10px;color:var(--faint)}
.mapscroll{background:var(--ink2);border:1px solid var(--line);border-radius:12px;padding:10px;
  overflow-y:scroll;overflow-x:hidden;height:calc(100vh - 330px);min-height:300px;position:relative}
.maptall{position:relative}
#mapcv{position:absolute;left:0;display:block;image-rendering:pixelated;cursor:crosshair}
#tab-tree.active{display:block}
#tab-tree.withdetail.active{display:grid;grid-template-columns:1fr 320px;gap:14px;align-items:start}
.tmmain{min-width:0}
.tm{position:relative;background:var(--ink2);border:1px solid var(--line);border-radius:12px;overflow:hidden;margin-top:4px}
.tmcell{position:absolute;overflow:hidden;border:1px solid var(--ink);padding:5px 7px;cursor:pointer;transition:filter .1s}
.tmcell:hover{filter:brightness(1.35);outline:1px solid var(--phos);outline-offset:-1px;z-index:2}
.tdir{background:var(--surface2);box-shadow:inset 3px 0 0 var(--phos)}
.tfile{background:rgba(76,159,255,.15)}
.tspec{background:rgba(255,180,84,.12)}
.tmname{font-family:var(--mono);font-size:12px;display:block;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.tdir .tmname{color:var(--phos)}
.tmsize{font-family:var(--mono);font-size:10px;color:var(--faint)}
.tmzero{display:flex;flex-wrap:wrap;gap:6px;margin-top:10px}
.tmzero .lg{cursor:pointer}
.supergrid{display:grid;grid-template-columns:1.2fr 1fr;gap:14px;align-items:start}
.card{background:var(--surface);border:1px solid var(--line);border-radius:12px;padding:14px;min-width:0}
.card h3{font-family:var(--mono);font-size:10.5px;letter-spacing:.16em;color:var(--faint);text-transform:uppercase;margin:12px 0 8px}
.card h3:first-child{margin-top:0}
.card table{border:none;background:none}
.card thead th{background:none;padding:4px 8px}
.card tbody td{padding:4px 8px;font-family:var(--mono);font-size:11.5px;border-bottom:1px solid var(--line)}
.stack{display:flex;flex-wrap:wrap;gap:4px}
.stack .addr{color:var(--dim)}
.stack .addr.chain{color:var(--amber);border-color:rgba(255,180,84,.5)}
pre{font-family:var(--mono);font-size:11px;line-height:1.55;color:var(--dim);overflow:auto;
  background:var(--ink2);border:1px solid var(--line);border-radius:10px;padding:10px}
.badge{font-family:var(--mono);font-size:10px;padding:3px 9px;border-radius:14px;border:1px solid}
.badge.ok{color:var(--phos);border-color:rgba(63,251,140,.4)}
.badge.warn{color:var(--amber);border-color:rgba(255,180,84,.5)}
.modal{position:fixed;inset:0;background:rgba(4,7,12,.85);z-index:60;display:flex;align-items:center;justify-content:center;padding:20px}
.mcard{background:var(--ink2);border:1px solid var(--line2);border-radius:14px;width:min(940px,100%);height:84vh;display:flex;flex-direction:column;overflow:hidden}
.mhead{display:flex;align-items:center;gap:10px;padding:12px 16px;border-bottom:1px solid var(--line);flex-wrap:wrap}
.mhead .t{font-family:var(--mono);font-size:12.5px;color:var(--phos);word-break:break-all;flex:1;min-width:120px}
.mbody{flex:1;overflow:auto;padding:12px 16px}
.mbody pre{border:none;background:none;padding:0;white-space:pre;color:var(--text)}
.mfoot{padding:8px 16px;border-top:1px solid var(--line);font-family:var(--mono);font-size:10px;color:var(--faint)}
.toast{position:fixed;bottom:18px;left:50%;transform:translateX(-50%);background:var(--surface2);
  border:1px solid var(--amber);color:var(--amber);font-family:var(--mono);font-size:12px;
  padding:9px 16px;border-radius:10px;z-index:80;max-width:80vw}
footer{padding:18px 20px 26px;font-family:var(--mono);font-size:10.5px;color:var(--faint);text-align:center;line-height:1.9}
@media(max-width:1100px){
  #tab-browser.active,#tab-browser.withdetail.active{grid-template-columns:200px 1fr}
  #tab-map.active{grid-template-columns:clamp(260px,32vw,420px) 1fr}
  #tab-tree.withdetail.active{grid-template-columns:1fr 280px}
  #detail{position:fixed;right:14px;top:120px;width:300px;z-index:40;box-shadow:0 10px 40px rgba(0,0,0,.6);max-height:72vh}
  .supergrid{grid-template-columns:1fr}
}
@media(max-width:760px){
  #tab-browser.active,#tab-browser.withdetail.active{grid-template-columns:1fr}
  #tab-map.active{grid-template-columns:1fr}
  #tab-tree.withdetail.active{grid-template-columns:1fr}
  #tree{position:static;max-height:190px}
  .mapside{position:static;height:auto}
  #maptree{max-height:220px;flex:none}
  #inspector{flex:none;max-height:480px}
  .mapscroll{height:420px}
  #tmdetail{position:static;max-height:none}
  #fsline{display:none}
  #imgname{display:none}
}
@keyframes livepulse{0%{box-shadow:0 0 0 0 rgba(63,251,140,.45)}100%{box-shadow:0 0 0 14px rgba(63,251,140,0)}}
#live.pulse{animation:livepulse .7s ease-out}
</style>
</head>
<body>
<header class="nav">
  <div class="brand"><span class="dot" id="health"></span>
    <div><div class="title">AIM-65 NEO SD-Card Explorer</div><div class="kicker">Fuzix · FAT16 · read-only tooling</div></div>
  </div>
  <div class="nav-right">
    <span id="imgname"></span>
    <span id="activevol" class="activevol fuzix"></span>
    <select id="vol" title="Filesystem volume"></select>
    <span class="chip ro">READ-ONLY</span>
    <button id="reload" class="btn" title="Re-read the image file from disk">↻ Reload</button>
<button id="live" class="btn on" title="Follow writes to the image file — click to pause">● Live</button>
  </div>
</header>
<div class="tabs">
  <button data-tab="browser" class="active">Browser</button>
  <button data-tab="map">Disk map</button>
  <button data-tab="tree">Treemap</button>
  <button data-tab="super">Superblock</button>
  <button data-tab="part">Partitions</button>
  <div id="fsline"></div>
</div>
<main>
  <section id="tab-browser" class="panel active">
    <aside id="tree"></aside>
    <div class="content">
      <div class="toolbar">
        <div id="crumbs"></div>
        <input id="search" placeholder="Search names…  ( * ? wildcards )" autocomplete="off" spellcheck="false">
      </div>
      <div id="warnbar" class="warnbar hidden"></div>
      <table id="files"><thead></thead><tbody></tbody></table>
    </div>
    <aside id="detail" class="hidden"></aside>
  </section>

  <section id="tab-map" class="panel">
    <aside class="mapside">
      <div class="mapside-head"><span>Directories &amp; files</span><span id="mapcount"></span></div>
      <div id="maptree"></div>
      <div id="inspector" class="hidden"></div>
    </aside>
    <div class="mapmain">
      <div class="stats" id="mapstats"></div>
      <div id="mapwarn" class="warnbar hidden"></div>
      <div class="mapbar">
        <div class="legend" id="legend"></div>
        <div class="zoomctl">
          <span class="zl">block size</span>
          <button class="btn" id="zoomout" title="smaller blocks">−</button>
          <button class="btn" id="zoomin" title="larger blocks">+</button>
        </div>
      </div>
      <div class="mapscroll" id="mapscroll">
        <div class="maptall" id="maptall"><canvas id="mapcv"></canvas></div>
      </div>
      <div class="mapinfo" id="mapinfo">Hover a block · click a block to identify &amp; inspect it · click a file to light up its blocks.</div>
    </div>
  </section>

  <section id="tab-tree" class="panel">
    <div class="tmmain">
      <div class="toolbar">
        <div id="tmcrumbs"></div>
        <button class="btn on" id="tmmode" style="margin-left:auto" title="toggle small-tile boost">Balanced</button>
        <button id="tmup" class="btn">↑ Up</button>
      </div>
      <div id="tm" class="tm"></div>
      <div id="tmzero" class="tmzero"></div>
    </div>
    <aside id="tmdetail" class="hidden"></aside>
  </section>

  <section id="tab-super" class="panel">
    <div class="supergrid">
      <div class="card">
        <h3 id="sbtitle">struct filesys · block 1 <span id="sbbadge"></span></h3>
        <table id="sbfields"><thead><tr><th>off</th><th>field</th><th>value</th><th>meaning</th></tr></thead><tbody></tbody></table>
        <div id="sbuser"></div>
        <div id="sbwarn" class="warnbar hidden" style="margin-top:10px"></div>
      </div>
      <div class="card">
        <h3>free-block stack · s_free[0..s_nfree-1]</h3><div class="stack" id="freestack"></div>
        <h3>free-inode cache · s_inode[0..s_ninode-1]</h3><div class="stack" id="inostack"></div>
        <h3>raw boot / superblock bytes 0–255</h3><pre id="sbhex"></pre>
      </div>
    </div>
  </section>

  <section id="tab-part" class="panel">
    <div class="card">
      <h3>Master Boot Record · LBA 0 <span id="mbrsig"></span></h3>
      <div id="mbrnote" class="dirent-note"></div>
      <table id="parttable"><thead></thead><tbody></tbody></table>
      <div id="partvols" style="margin-top:12px"></div>
    </div>
  </section>
</main>
<div id="modal" class="modal hidden">
  <div class="mcard">
    <div class="mhead">
      <span class="t" id="pvtitle"></span>
      <button class="btn" id="pvtext">Text</button>
      <button class="btn" id="pvhex">Hex</button>
      <a class="btn" id="pvdl" download>↓ Download</a>
      <button class="btn" id="pvclose">✕ Close</button>
    </div>
    <div class="mbody"><pre id="pvpre"></pre></div>
    <div class="mfoot" id="pvfoot"></div>
  </div>
</div>
<div id="toast" class="toast hidden"></div>
<footer>
  Fuzix blk512 + FAT16 · superblock magic 12742 · MBR partition table · read-only<br>
  Format reference: <a href="https://ronangaillard.com/posts/understanding-the-fuzix-filesystem/" target="_blank" rel="noopener">Understanding the Fuzix filesystem</a>
  · style: <a href="https://aim65.caliviaconsult.com" target="_blank" rel="noopener">AIM-65 NEO</a> · build <span id="build"></span>
</footer>
<script>
"use strict";
const $=s=>document.querySelector(s);
const enc=encodeURIComponent;
const state={vol:0,fstype:'fuzix',path:'/',sel:null,tab:'browser',tree:null,map:null,mapTreeData:null,mapSel:null,
  tm:'/',tmData:null,tmMode:'balanced',info:null,pending:null,pv:null,inspMode:'hex',inspBuf:null,inspHole:false,inspToken:0};
const mapState={cell:18,cols:0,rows:0,firstRow:0};
const liveState={on:true,gen:0,busy:false,fail:0,token:0};
const V=()=>'vol='+state.vol;
const isFat=()=>state.fstype==='fat16';
function setHealth(ok){$('#health').classList.toggle('dead',!ok)}
async function j(p,opt){
  let r;
  try{ r=await fetch(p,opt); }
  catch(e){ await new Promise(s=>setTimeout(s,150));
    try{ r=await fetch(p,opt); }catch(e2){ setHealth(false); throw new Error('Cannot reach the server — is it still running? Check the terminal.'); } }
  setHealth(true);
  if(!r.ok){ let m; try{ m=(await r.json()).error; }catch(e){ m=r.statusText; } throw new Error(m||('HTTP '+r.status)); }
  return r.json();
}
function human(n){if(n<1024)return n+' B';const u=['KB','MB','GB'];for(const x of u){n/=1024;if(n<1024||x==='GB')return n.toFixed(1)+' '+x}}
function esc(s){return String(s).replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]))}
function toast(m){const t=$('#toast');t.textContent=m;t.classList.remove('hidden');clearTimeout(t._h);t._h=setTimeout(()=>t.classList.add('hidden'),5000)}
function join(a,b){return (a==='/'?'':a)+'/'+b}
function parent(p){return p.replace(/\/[^/]*$/,'')||'/'}
function dt(s){return s?s.slice(0,16):'—'}
const BADGE={dir:'D',file:'F',char:'C',block:'B',fifo:'P',sock:'S',bad:'!'};
function badge(t){return `<span class="tbadge tb-${t}">${BADGE[t]||'?'}</span>`}
function ftypeName(mode){const t=mode&0o170000;
  if(t===0o100000)return'regular file';if(t===0o040000)return'directory';
  if(t===0o020000)return'char device';if(t===0o060000)return'block device';
  if(t===0o010000)return'FIFO/pipe';if(t===0o140000)return'socket';return'unknown'}
const CLS={0:{c:'#5a3a2e',n:'lost / unaccounted'},1:{c:'#2a3c50',n:'boot (block 0)'},2:{c:'#ffb454',n:'superblock'},
 3:{c:'#a97bff',n:'inode table'},4:{c:'#3ffb8c',n:'directory data'},5:{c:'#4c9fff',n:'file data'},
 6:{c:'#ff5fd2',n:'indirect blocks'},7:{c:'#1f8a70',n:'free-list chain'},8:{c:'#ff5f56',n:'CONFLICT'},9:{c:'#16202e',n:'free'}};
const CLSFAT={0:{c:'#5a3a2e',n:'unaccounted'},1:{c:'#ffb454',n:'boot sector · BPB (header)'},2:{c:'#c9922e',n:'FAT tables (×2)'},
 3:{c:'#a97bff',n:'root directory'},4:{c:'#3ffb8c',n:'directory data'},5:{c:'#4c9fff',n:'file data'},
 8:{c:'#ff5f56',n:'conflict'},9:{c:'#16202e',n:'free cluster'}};
const clsMap=()=>isFat()?CLSFAT:CLS;
const ROLE={1:'Reserved / boot block — block 0 of the filesystem is kept free for a boot program or disk label; no file may use it.',
 2:'Superblock — the filesystem header (magic 12742, sizes, free-block stack, free-inode cache, totals, dirty flag, time). The kernel reads it to mount.',
 3:'Inode table — 8 inodes of 64 bytes per block. Each inode is one file’s metadata record.',
 4:'Directory data — 32-byte directory entries mapping names to inode numbers.',
 5:'File data — the content blocks of a regular file.',
 6:'Indirect block — a block of 16-bit block numbers (single/double indirection).',
 7:'Free-list chain block — a free block that also stores the next 50 free-block numbers.',
 8:'CONFLICT — claimed twice, or both free and used. Run Fuzix fsck.',
 9:'Free block — on the free list, available for allocation.',
 0:'Lost / unaccounted — neither used nor free; fsck pass 2 would reclaim it.'};
const ROLEFAT={1:'Boot sector / BPB — the FAT16 header (the analogue of a Fuzix superblock). There is exactly ONE of these.',
 2:'File Allocation Table — the cluster-chain map, stored as TWO copies spanning many sectors. These are NOT superblocks.',
 3:'Root directory — fixed-size region of 32-byte FAT directory entries.',
 4:'Directory data — a subdirectory’s cluster(s) holding 32-byte entries.',
 5:'File data — clusters holding a file’s content.',
 9:'Free cluster — FAT entry 0, available.',8:'Conflict.',0:'Unaccounted.'};
const roleDesc=b=>{const c=state.map.classes[b];return (isFat()?ROLEFAT:ROLE)[c]||''};
const roleTitle=b=>{const c=state.map.classes[b];
  if(!isFat()&&c===3){const ipb=state.map.bs/64;const f=(b-2)*ipb;return 'Inode table · inodes '+f+'–'+(f+ipb-1)}
  return clsMap()[c].n};

async function init(){
  state.info=await j('/api/info');
liveState.gen=state.info.gen||0;
  $('#build').textContent=state.info.build||'?';
  const sel=$('#vol');sel.innerHTML='';
  state.info.volumes.forEach(v=>{const o=document.createElement('option');o.value=v.id;
    o.textContent=`[${v.fstype==='fat16'?'FAT16':'Fuzix'}] ${v.label} — ${human(v.size_bytes)}`;sel.appendChild(o)});
  if(state.vol>=state.info.volumes.length)state.vol=0;
  sel.value=state.vol;
  $('#imgname').textContent=state.info.image.name+' · '+human(state.info.image.size);
  await loadVol();
}
async function loadVol(){
  state.path='/';state.sel=null;state.map=null;state.mapSel=null;state.tm='/';state.tmData=null;
  const v=state.info.volumes[state.vol];
  state.fstype=v.fstype||'fuzix';
  const av=$('#activevol');
  av.className='activevol '+(state.fstype==='fat16'?'fat':'fuzix');
  av.innerHTML=`<span class="av-type">${state.fstype==='fat16'?'FAT16':'FUZIX'}</span><span class="av-label">${esc(v.label)}</span><span class="av-size">${human(v.size_bytes)}</span>`;
  $('#fsline').textContent=`${v.fstype==='fat16'?'FAT16':'Fuzix'} · ${v.fsize} ${v.fstype==='fat16'?'sectors':'blocks'} × ${v.bs} B · ${v.files} files · ${v.dirs} dirs`;
  const wb=$('#warnbar');
  if(v.warnings.length){wb.innerHTML=v.warnings.map(w=>'⚠ '+esc(w)).join('<br>');wb.classList.remove('hidden')}else wb.classList.add('hidden');
  state.tree=await j('/api/tree?'+V());
  renderTree();
  await nav('/');
  if(state.tab==='map')loadMap();if(state.tab==='super')loadSuper();if(state.tab==='tree')loadTM('/');if(state.tab==='part')loadPart();
}
let treeNodes={};
function renderTree(){
  const root=$('#tree');root.innerHTML='';treeNodes={};
  function build(n,depth){
    const wrap=document.createElement('div');
    const row=document.createElement('div');row.className='trow';row.style.paddingLeft=(6+depth*13)+'px';
    const caret=document.createElement('span');caret.className='caret';caret.textContent=n.children.length?'▸':'·';
    const lab=document.createElement('span');lab.className='tlab';lab.textContent=n.name;
    row.append(caret,lab);wrap.appendChild(row);
    const kids=document.createElement('div');kids.className='kids hidden';wrap.appendChild(kids);
    n.children.forEach(c=>kids.appendChild(build(c,depth+1)));
    caret.onclick=e=>{e.stopPropagation();const h=kids.classList.toggle('hidden');caret.textContent=n.children.length?(h?'▸':'▾'):'·'};
    lab.onclick=()=>{setTab('browser');nav(n.path)};
    treeNodes[n.path]={row,kids,caret,n};
    return wrap;
  }
  root.appendChild(build(state.tree,0));
  const r=treeNodes['/'];r.kids.classList.remove('hidden');r.caret.textContent='▾';
  highlightTree();
}
function highlightTree(){
  Object.values(treeNodes).forEach(o=>o.row.classList.remove('active'));
  const o=treeNodes[state.path];if(!o)return;o.row.classList.add('active');
  let p=state.path;
  while(p!=='/'){p=parent(p);const a=treeNodes[p];if(a){a.kids.classList.remove('hidden');if(a.n.children.length)a.caret.textContent='▾'}}
}
function crumbs(el,path,fn){
  el.innerHTML='';const parts=path.split('/').filter(Boolean);
  const mk=(txt,p)=>{const s=document.createElement('span');s.className='c';s.textContent=txt;s.onclick=()=>fn(p);return s};
  el.appendChild(mk('/','/'));
  let acc='';
  parts.forEach((p,i)=>{acc+='/'+p;const sep=document.createElement('span');sep.className='sep';sep.textContent='/';el.appendChild(sep);el.appendChild(mk(p,acc))});
}
function renderCrumbs(path){crumbs($('#crumbs'),path,p=>nav(p))}
function renderList(d){
  const th=$('#files thead'),tb=$('#files tbody');
  th.innerHTML='<tr><th>name</th><th class="num">size</th><th>mode</th><th>modified</th><th>accessed</th><th>'+(isFat()?'created':'changed')+'</th><th class="num">'+(isFat()?'entry':'inode')+'</th></tr>';
  tb.innerHTML='';
  if(d.parent!==null){const tr=document.createElement('tr');
    tr.innerHTML='<td class="name" colspan="7"><span class="tbadge tb-dir">↰</span>..</td>';
    tr.onclick=()=>nav(d.parent);tb.appendChild(tr);}
  d.entries.forEach(e=>{
    const tr=document.createElement('tr');tr.dataset.path=join(d.path,e.name);
    tr.innerHTML=`<td class="name">${badge(e.type)}${esc(e.name)}</td>
      <td class="num">${e.type==='dir'?'⟨dir⟩':e.size.toLocaleString()}</td>
      <td class="dim">${esc(e.perms||'')}</td><td class="dim">${dt(e.mtime_s)}</td><td class="dim">${dt(e.atime_s)}</td><td class="dim">${dt(e.ctime_s)}</td><td class="num">${e.ino}</td>`;
    tr.onclick=()=>{if(e.type==='dir')nav(join(d.path,e.name));else select(join(d.path,e.name))};
    tb.appendChild(tr);
  });
  if(!d.entries.length){const tr=document.createElement('tr');tr.innerHTML='<td colspan="7"><div class="empty">— empty directory —</div></td>';tb.appendChild(tr)}
}
async function nav(path){
  try{
    const d=await j(`/api/list?${V()}&path=${enc(path)}`);
    state.path=d.path;state.sel=null;hideDetail();
    renderCrumbs(d.path);renderList(d);highlightTree();
    if(state.pending){const row=document.querySelector(`#files tr[data-path="${CSS.escape(state.pending)}"]`);
      if(row){const n=state.pending;state.pending=null;select(n)}else state.pending=null;}
  }catch(e){toast(e.message)}
}
function hideDetail(){state.sel=null;$('#detail').classList.add('hidden');$('#tab-browser').classList.remove('withdetail');
  document.querySelectorAll('#files tr.selected').forEach(r=>r.classList.remove('selected'))}
function detailRows(s){
  const m=s.meta;
  if(isFat()){
    return [['type',m.type],['size',m.size.toLocaleString()+' B'],['entry #',m.ino],
      ['first cluster',m.cluster],['clusters',m.clusters.length],['attr','0x'+m.attr.toString(16).padStart(2,'0')],
      ['mode',m.perms],['mtime · written',m.mtime_s||'—'],['ctime · created',m.ctime_s||'—'],['atime · accessed',m.atime_s||'—']];
  }
  const rows=[['type',m.type],['size',m.size.toLocaleString()+' B'],['inode',m.ino],['nlink',m.nlink],
    ['uid / gid',m.uid+' / '+m.gid],['mode',m.perms+'  (0'+m.mode.toString(8)+')'],
    ['mtime · modified',m.mtime_s||'—'],['ctime · inode change',m.ctime_s||'—'],['atime · accessed',m.atime_s||'—']];
  if(m.type==='char'||m.type==='block')rows.push(['device',`major ${m.major}, minor ${m.minor}`]);
  if(m.type==='file'||m.type==='dir')rows.push(['blocks',`${s.data_blocks} data`+(s.holes?` · ${s.holes} hole(s)`:'')]);
  return rows;
}
function renderDetailInto(el,s,opts){
  const m=s.meta;const rows=detailRows(s);
  let addrs='';
  if(isFat()){
    addrs='<div class="addrs">'+m.clusters.map((c,i)=>`<span class="addr" title="cluster ${c}">c${i}:${c}</span>`).join('')+'</div>';
  }else if(m.type==='file'||m.type==='dir'){
    addrs='<div class="addrs">'+m.addr.map((a,i)=>{const cl=i===18?'ind':i===19?'dbl':(a?'':'hole');return `<span class="addr ${cl}" title="i_addr[${i}]">${i}:${a||'·'}</span>`}).join('')+'</div>';
  }
  const links=s.links.length>1?`<div class="links">hard links: ${s.links.map(esc).join(' · ')}</div>`:'';
  let act='';
  if(m.type==='file')act=`<div class="dactions"><button class="btn dprev">◉ Preview</button><a class="btn" href="/api/file?${V()}&path=${enc(s.path)}" download>↓ Download</a></div>`;
  else if(m.type==='dir')act=`<div class="dactions"><button class="btn dopen">${opts.openLabel||'▸ Open'}</button></div>`;
  el.innerHTML=`<button class="x" title="close">✕</button><h3>${esc(s.path.split('/').pop())}</h3><div class="sub">${esc(s.path)}</div>
    <div class="dgrid">${rows.map(r=>`<span class="k">${r[0]}</span><span class="v">${esc(r[1])}</span>`).join('')}</div>${links}${addrs}${act}`;
  el.querySelector('.x').onclick=opts.onClose;
  const pv=el.querySelector('.dprev');if(pv)pv.onclick=()=>{state.sel=s;preview(s.path)};
  const op=el.querySelector('.dopen');if(op)op.onclick=()=>opts.onOpenDir(s.path);
}
async function select(path){
  try{
    const s=await j(`/api/inode?${V()}&path=${enc(path)}`);
    state.sel=s;const d=$('#detail');
    renderDetailInto(d,s,{onClose:hideDetail,onOpenDir:nav,openLabel:'▸ Open'});
    d.classList.remove('hidden');$('#tab-browser').classList.add('withdetail');
    document.querySelectorAll('#files tr').forEach(r=>r.classList.toggle('selected',r.dataset.path===path));
  }catch(e){toast(e.message)}
}
function renderSearch(r,q){
  renderCrumbs(state.path);
  $('#crumbs').innerHTML=`<span class="c" id="backc">← back</span>&nbsp; SEARCH “${esc(q)}” — ${r.results.length}${r.truncated?'+':''} hit(s)`;
  $('#backc').onclick=()=>nav(state.path);
  const th=$('#files thead'),tb=$('#files tbody');
  th.innerHTML='<tr><th>name</th><th>path</th><th class="num">size</th><th>modified (UTC)</th><th class="num">'+(isFat()?'entry':'inode')+'</th></tr>';
  tb.innerHTML='';hideDetail();
  r.results.forEach(e=>{const tr=document.createElement('tr');tr.dataset.path=e.path;
    tr.innerHTML=`<td class="name">${badge(e.type)}${esc(e.name)}</td><td class="path">${esc(parent(e.path))}</td>
      <td class="num">${e.type==='dir'?'⟨dir⟩':e.size.toLocaleString()}</td><td class="dim">${esc(e.mtime_s||'—')}</td><td class="num">${e.ino}</td>`;
    tr.onclick=()=>openPath(e.path);tb.appendChild(tr);});
  if(!r.results.length){const tr=document.createElement('tr');tr.innerHTML='<td colspan="5"><div class="empty">— no matches —</div></td>';tb.appendChild(tr)}
}
async function openPath(path){
  try{const s=await j(`/api/inode?${V()}&path=${enc(path)}`);setTab('browser');
    if(s.meta.type==='dir'){await nav(path)}else{state.pending=path;await nav(parent(path))}}catch(e){toast(e.message)}
}

/* ================= DISK MAP ================= */
async function loadMap(){
  try{
    state.map=await j(`/api/map?${V()}`);
    state.mapTreeData=await j(`/api/tree?${V()}&files=1`);
    state.mapSel=null;$('#inspector').classList.add('hidden');
    const m=state.map,v=state.info.volumes[state.vol];
    const used=(m.counts['4']||0)+(m.counts['5']||0)+(m.counts['6']||0);
    const free=(m.counts['7']||0)+(m.counts['9']||0);
    const stats=[['filesystem',human(v.size_bytes),`${m.fsize} × ${m.bs} B`],
      ['data',human(used*m.bs),`${used.toLocaleString()} ${isFat()?'sectors':'blocks'}`],
      ['free',human(free*m.bs),`${free.toLocaleString()} ${isFat()?'sectors':'blocks'} · reported ${m.tfree_reported}`],
      [isFat()?'entries':'inodes',`${m.inodes_used} / ${m.inodes_total}`,`${v.files} files · ${v.dirs} dirs`],
      ['lost',(m.counts['0']||0).toLocaleString(),'unaccounted'],
      ['conflicts',(m.counts['8']||0).toLocaleString(),'double-claimed']];
    $('#mapstats').innerHTML=stats.map(s=>`<div class="stat"><div class="l">${s[0]}</div><div class="v">${s[1]}</div><div class="s">${s[2]}</div></div>`).join('');
    const mw=$('#mapwarn');
    if(m.warnings.length){mw.innerHTML=m.warnings.map(w=>'⚠ '+esc(w)).join('<br>');mw.classList.remove('hidden')}else mw.classList.add('hidden');
    const CM=clsMap();
    $('#legend').innerHTML=Object.keys(CM).filter(k=>m.counts[k]).map(k=>
      `<span class="lg"><i style="background:${CM[k].c}"></i>${CM[k].n} · ${m.counts[k]}</span>`).join('');
    $('#mapcount').textContent=m.fsize.toLocaleString()+(isFat()?' sectors':' blocks');
    renderMapTree();mapLayout();
  }catch(e){toast(e.message)}
}
let mapTreeNodes={};
function renderMapTree(){
  const root=$('#maptree');root.innerHTML='';mapTreeNodes={};
  function build(n,depth){
    const wrap=document.createElement('div');
    const row=document.createElement('div');row.className='trow';row.style.paddingLeft=(4+depth*11)+'px';
    const isDir=n.type==='dir';
    const caret=document.createElement('span');caret.className='caret';caret.textContent=isDir?(n.children.length?'▸':'·'):'·';
    const lab=document.createElement('span');lab.className='tlab';lab.innerHTML=badge(n.type)+esc(n.name);
    row.append(caret,lab);wrap.appendChild(row);
    let kids=null;
    if(isDir){kids=document.createElement('div');kids.className='kids hidden';wrap.appendChild(kids);
      n.children.forEach(c=>kids.appendChild(build(c,depth+1)));}
    const toggle=()=>{if(!kids)return;const h=kids.classList.toggle('hidden');caret.textContent=n.children.length?(h?'▸':'▾'):'·'};
    caret.onclick=e=>{e.stopPropagation();toggle()};
    lab.onclick=()=>{selectMapFile(n.path)};
    mapTreeNodes[n.path]={row,kids,caret,n};
    return wrap;
  }
  root.appendChild(build(state.mapTreeData,0));
  const r=mapTreeNodes['/'];if(r&&r.kids){r.kids.classList.remove('hidden');r.caret.textContent='▾'}
}
function clearMapTreeActive(){Object.values(mapTreeNodes).forEach(o=>o.row.classList.remove('active'))}
function highlightMapTreeNode(path){
  clearMapTreeActive();const o=mapTreeNodes[path];if(!o)return;o.row.classList.add('active');
  let p=path;
  while(p!=='/'){p=parent(p);const a=mapTreeNodes[p];if(a&&a.kids){a.kids.classList.remove('hidden');if(a.n.children.length)a.caret.textContent='▾'}}
  o.row.scrollIntoView({block:'nearest'});
}
function mapLayout(){
  const m=state.map;if(!m)return;
  const sc=$('#mapscroll');const W=Math.max(60,sc.clientWidth-20);const cell=mapState.cell;
  const cols=Math.max(1,Math.floor(W/cell));const rows=Math.ceil(m.fsize/cols);
  mapState.cols=cols;mapState.rows=rows;
  const tall=$('#maptall');tall.style.height=(rows*cell)+'px';tall.style.width=(cols*cell)+'px';
  drawMapVisible();
}
function drawMapVisible(){
  const m=state.map;if(!m||!mapState.cols)return;
  const sc=$('#mapscroll'),cv=$('#mapcv');const cell=mapState.cell,cols=mapState.cols;
  const firstRow=Math.max(0,Math.floor(sc.scrollTop/cell));
  const visRows=Math.ceil(sc.clientHeight/cell)+1;
  const lastRow=Math.min(mapState.rows,firstRow+visRows);
  const h=Math.max(cell,(lastRow-firstRow)*cell);
  const dpr=Math.min(2,window.devicePixelRatio||1);
  cv.width=cols*cell*dpr;cv.height=h*dpr;cv.style.width=(cols*cell)+'px';cv.style.height=h+'px';cv.style.top=(firstRow*cell)+'px';
  const ctx=cv.getContext('2d');ctx.setTransform(dpr,0,0,dpr,0,0);
  ctx.fillStyle='#080d15';ctx.fillRect(0,0,cols*cell,h);
  const CM=clsMap();
  const selIno=state.mapSel?state.mapSel.ino:0;
  const curB=(state.mapSel&&state.mapSel.cur>0)?state.mapSel.cur:-1;
  for(let r=firstRow;r<lastRow;r++){const y=(r-firstRow)*cell;
    for(let c=0;c<cols;c++){const b=r*cols+c;if(b>=m.fsize)break;
      ctx.fillStyle=CM[m.classes[b]].c;ctx.fillRect(c*cell,y,cell-1,cell-1);
      if(selIno){ if(m.owners[b]===selIno){ctx.strokeStyle='rgba(63,251,140,.95)';ctx.lineWidth=1;ctx.strokeRect(c*cell+0.5,y+0.5,cell-2,cell-2);}
        else{ctx.fillStyle='rgba(4,7,12,.6)';ctx.fillRect(c*cell,y,cell-1,cell-1);} }
      if(b===curB){ctx.strokeStyle='#ffffff';ctx.lineWidth=2;ctx.strokeRect(c*cell+1,y+1,cell-3,cell-3);}
    }}
  mapState.firstRow=firstRow;
}
function mapBlockAt(ev){
  const cv=$('#mapcv'),r=cv.getBoundingClientRect();
  const c=Math.floor((ev.clientX-r.left)/mapState.cell);const rr=Math.floor((ev.clientY-r.top)/mapState.cell);
  if(c<0||c>=mapState.cols)return null;
  const b=(mapState.firstRow+rr)*mapState.cols+c;
  return (b>=0&&b<state.map.fsize)?b:null;
}
function scrollMapToBlock(b){if(!b)return;const sc=$('#mapscroll');const row=Math.floor(b/mapState.cols);
  sc.scrollTop=Math.max(0,row*mapState.cell-sc.clientHeight/3);}
async function selectMapFile(path){
  try{
    const s=await j(`/api/inode?${V()}&path=${enc(path)}`);
    const blocks=s.blocks||[];
    state.mapSel={ino:s.meta.ino,path:s.path,meta:s.meta,links:s.links,blocks,raw_inode:s.raw_inode,kind:'file',bn:0,cur:blocks[0]||0};
    state.inspMode=(s.meta.type==='dir')?'entries':(blocks.length?'hex':(isFat()?'entry':'inode'));
    highlightMapTreeNode(path);drawMapVisible();
    const fp=blocks.find(x=>x>0);if(fp)scrollMapToBlock(fp);
    renderInspector();
  }catch(e){toast(e.message)}
}
async function selectMapBlock(b){
  const m=state.map,ino=m.owners[b];const ownerPath=ino?m.paths[String(ino)]:null;
  try{
    if(ownerPath){
      if(state.mapSel&&state.mapSel.ino===ino&&state.mapSel.kind==='file'){
        const bn=state.mapSel.blocks.indexOf(b);
        if(bn>=0){state.mapSel.bn=bn;state.mapSel.cur=b}
        else{state.mapSel={ino,path:ownerPath,kind:'phys',cur:b,pathLabel:ownerPath+' · indirect'};state.inspMode='hex'}
      }else{
        const s=await j(`/api/inode?${V()}&path=${enc(ownerPath)}`);const blocks=s.blocks||[];const bn=blocks.indexOf(b);
        if(bn>=0){state.mapSel={ino,path:ownerPath,meta:s.meta,links:s.links,blocks,raw_inode:s.raw_inode,kind:'file',bn,cur:b};state.inspMode=(s.meta.type==='dir')?'entries':'hex'}
        else{state.mapSel={ino,path:ownerPath,kind:'phys',cur:b,pathLabel:ownerPath+' · indirect'};state.inspMode='hex'}
      }
      highlightMapTreeNode(ownerPath);
    }else{
      state.mapSel={ino:0,path:null,kind:'phys',cur:b};
      state.inspMode=(!isFat()&&m.classes[b]===3)?'inodes':'hex';
      clearMapTreeActive();
    }
    drawMapVisible();renderInspector();
  }catch(e){toast(e.message)}
}
function inspStep(d){
  const s=state.mapSel;if(!s)return;
  if(s.kind==='file'){const n=s.bn+d;if(n<0||n>=s.blocks.length)return;s.bn=n;s.cur=s.blocks[n];}
  else{const n=s.cur+d;if(n<0||n>=state.map.fsize)return;s.cur=n;}
  drawMapVisible();renderInspector();
}
function renderInspector(){
  const s=state.mapSel,box=$('#inspector');
  if(!s){box.classList.add('hidden');return}
  box.classList.remove('hidden');
  const m=state.map;const isFile=s.kind==='file'&&s.meta;const isDir=isFile&&s.meta.type==='dir';
  let title,sub,metaHtml='',navHtml='',descHtml='';
  if(isFile){
    const mm=s.meta,total=s.blocks.length;
    title=esc(s.path.split('/').pop());sub=esc(s.path);
    metaHtml=`<div class="dgrid">${detailRows(s).map(r=>`<span class="k">${r[0]}</span><span class="v">${esc(r[1])}</span>`).join('')}</div>`;
    if(s.links&&s.links.length>1)metaHtml+=`<div class="links">links: ${s.links.map(esc).join(' · ')}</div>`;
    if(total===0)navHtml='<div class="empty">no data blocks</div>';
    else{const pos=s.cur===0?`block ${s.bn+1}/${total} · hole`:`block ${s.bn+1}/${total} · phys ${s.cur}`;
      navHtml=`<div class="inspnav"><button class="btn" id="inspprev" ${s.bn<=0?'disabled':''}>◀</button><span class="pos">${pos}</span><button class="btn" id="inspnext" ${s.bn>=total-1?'disabled':''}>▶</button></div>`;}
  }else{
    const b=s.cur;
    title=esc(roleTitle(b));sub=(isFat()?'sector ':'block ')+b+' / '+(m.fsize-1)+(s.pathLabel?' · '+esc(s.pathLabel):'');
    descHtml=`<div class="role-desc">${esc(roleDesc(b))}</div>`;
    navHtml=`<div class="inspnav"><button class="btn" id="inspprev" ${b<=0?'disabled':''}>◀</button><span class="pos">${isFat()?'sector':'block'} ${b}</span><button class="btn" id="inspnext" ${b>=m.fsize-1?'disabled':''}>▶</button></div>`;
  }
  const btn=(mo,l)=>`<button class="btn iview" data-m="${mo}">${l}</button>`;
  let views;
  if(isFile&&s.blocks.length===0)views=isFat()?btn('entry','Entry'):btn('inode','Inode');
  else if(isDir)views=btn('entries','Entries')+(isFat()?btn('entry','Entry'):btn('inode','Inode'))+btn('hex','Hex')+btn('text','Text');
  else if(isFile)views=(isFat()?btn('entry','Entry'):btn('inode','Inode'))+btn('hex','Hex')+btn('text','Text');
  else{
    views=(!isFat()&&m.classes[s.cur]===3)?btn('inodes','Inodes'):'';
    views+=btn('hex','Hex')+btn('text','Text');
  }
  box.innerHTML=`<button class="x" id="inspclose" title="close">✕</button><h3>${title}</h3><div class="sub">${sub}</div>
    ${descHtml}${metaHtml}${navHtml}<div class="inspview">${views}</div><div id="inspbody"></div>`;
  $('#inspclose').onclick=()=>{state.mapSel=null;box.classList.add('hidden');clearMapTreeActive();drawMapVisible()};
  const pv=$('#inspprev'),nx=$('#inspnext');if(pv)pv.onclick=()=>inspStep(-1);if(nx)nx.onclick=()=>inspStep(1);
  box.querySelectorAll('.iview').forEach(b=>b.onclick=()=>{state.inspMode=b.dataset.m;renderInspContent()});
  renderInspContent();
}
async function renderInspContent(){
  const s=state.mapSel;if(!s)return;const body=$('#inspbody');if(!body)return;
  const isFile=s.kind==='file'&&s.meta;const isDir=isFile&&s.meta.type==='dir';
  let mode=state.inspMode||'hex';
  if(mode==='entries'&&!isDir)mode='hex';
  if((mode==='inode'||mode==='entry')&&!isFile)mode='hex';
  if(mode==='inodes'&&(isFat()||state.map.classes[s.cur]!==3))mode='hex';
  document.querySelectorAll('#inspector .iview').forEach(b=>b.classList.toggle('on',b.dataset.m===mode));
  if(mode==='entries'){
    body.innerHTML='<div class="empty">loading…</div>';
    try{const d=await j(`/api/dirent?${V()}&path=${enc(s.path)}`);body.innerHTML=direntHTML(d);}
    catch(e){body.innerHTML='<div class="empty">'+esc(e.message)+'</div>'}
    return;
  }
  if(mode==='inode'){body.innerHTML=inodeHTML(s);return}
  if(mode==='entry'){body.innerHTML=fatEntryHTML(s);return}
  if(mode==='inodes'){
    body.innerHTML='<div class="empty">loading…</div>';
    try{const d=await j(`/api/inodeblock?${V()}&b=${s.cur}`);body.innerHTML=inodeBlockHTML(d);}
    catch(e){body.innerHTML='<div class="empty">'+esc(e.message)+'</div>'}
    return;
  }
  const token=++state.inspToken;const cur=s.cur;let buf;
  if(isFile&&cur===0){buf=new Uint8Array(state.map.bs);state.inspHole=true}
  else{state.inspHole=false;
    try{const r=await fetch(`/api/block?${V()}&b=${cur}`);if(!r.ok)throw new Error((await r.json()).error);
      buf=new Uint8Array(await r.arrayBuffer());}catch(e){toast(e.message);buf=new Uint8Array(0)}}
  if(token!==state.inspToken)return;
  state.inspBuf=buf;let out='';
  if(mode==='text')out=new TextDecoder('utf-8').decode(buf);
  else{const lines=[];
    for(let o=0;o<buf.length;o+=16){const row=buf.slice(o,o+16);
      const hex=Array.from(row).map(b=>b.toString(16).padStart(2,'0')).join(' ').padEnd(47);
      const asc=Array.from(row).map(b=>b>=32&&b<127?String.fromCharCode(b):'.').join('');
      lines.push(o.toString(16).padStart(4,'0')+'  '+hex+'  '+asc);}
    out=lines.join('\n');}
  if(state.inspHole)out='(hole — no block allocated; reads as zeros)\n\n'+out;
  body.innerHTML='<pre id="insppre"></pre>';$('#insppre').textContent=out;
}
function direntHTML(d){
  if(d.fat){
    let h='<div class="dirent-note">FAT directory · 32 bytes/entry · name[11] + attr + first-cluster + size + DOS dates. 0xE5 = deleted, 0x00 = end.</div>';
    d.slots.forEach(sl=>{
      if(sl.end){h+='<div class="dirent free"><div class="de-head"><span class="de-slot">slot '+sl.slot+'</span><span class="de-name">(end of directory)</span></div></div>';return}
      const a=sl.attr;const flags=[];if(a&1)flags.push('RO');if(a&2)flags.push('HID');if(a&4)flags.push('SYS');if(a&0x10)flags.push('DIR');if(a&0x20)flags.push('ARC');
      h+=`<div class="dirent ${sl.deleted?'free':''}"><div class="de-head"><span class="de-slot">slot ${sl.slot}</span>${badge(sl.is_dir?'dir':'file')}<span class="de-name">${esc(sl.name)}${sl.deleted?' (deleted)':''}</span></div>
        <div class="de-fields"><span><b>attr</b> 0x${a.toString(16).padStart(2,'0')} ${flags.join('/')}</span><span><b>cluster</b> ${sl.cluster}</span><span><b>size</b> ${sl.size.toLocaleString()}</span><span><b>mtime</b> ${esc(sl.mtime_s||'—')}</span></div></div>`;
    });
    return h;
  }
  let h='<div class="dirent-note">struct direct · 32 bytes/slot · <b>d_ino</b> (uint16) + <b>d_name</b> (char[30]). d_ino 0 = free slot. “.” and “..” are real entries.</div>';
  d.slots.forEach(sl=>{
    const t=sl.target;const free=sl.d_ino===0;
    const badgeT=(t&&!free)?badge(t.type):'';
    const name=free?'(free slot)':esc(sl.d_name);
    let fields=`<span><b>d_ino</b> ${sl.d_ino}</span><span><b>d_name</b> “${free?'':esc(sl.d_name)}”</span>`;
    if(t&&!free&&t.type!=='bad')fields+=`<span><b>type</b> ${t.type}</span><span><b>size</b> ${t.size.toLocaleString()}</span><span><b>mode</b> ${esc(t.perms)}</span><span><b>uid/gid</b> ${t.uid}/${t.gid}</span><span><b>mtime</b> ${esc(t.mtime_s||'—')}</span>`;
    h+=`<div class="dirent ${free?'free':''}"><div class="de-head"><span class="de-slot">blk ${sl.block} · slot ${sl.slot}</span>${badgeT}<span class="de-name">${name}</span></div><div class="de-fields">${fields}</div></div>`;
  });
  return h;
}
function permGrid(mode){
  const bits=[[0o400,'u+r'],[0o200,'u+w'],[0o100,'u+x'],[0o040,'g+r'],[0o020,'g+w'],[0o010,'g+x'],[0o004,'o+r'],[0o002,'o+w'],[0o001,'o+x'],[0o4000,'setuid'],[0o2000,'setgid'],[0o1000,'sticky']];
  return '<div class="permgrid">'+bits.map(b=>`<span class="perm ${mode&b[0]?'on':''}">${b[1]}</span>`).join('')+'</div>';
}
function inodeHTML(s){
  const m=s.meta;
  let h='<div class="de-head" style="font-size:15px;margin-bottom:2px"><span class="de-name">'+esc(s.path.split('/').pop())+'</span><span class="de-slot">inode '+s.meta.ino+'</span></div><div class="dirent-note">'+esc(s.path)+'</div>';
  h+='<div class="inode-note">This is the file’s <b>inode</b> — its on-disk metadata record. The filename above comes from the directory entry, NOT from the inode. Below: type/permission bits, hard-link count, owner, size, the three timestamps, and the 20 block pointers that locate the data. Fuzix/V7 has no creation time; ctime = last inode change.</div>';
  h+=permGrid(m.mode);
  const fields=[
    ['i_mode','0'+m.mode.toString(8),ftypeName(m.mode)+' · '+m.perms],
    ['i_nlink',m.nlink,'hard links sharing this inode'],
    ['i_uid / i_gid',m.uid+' / '+m.gid,'owner'],
    ['i_size',m.size.toLocaleString()+' B','file length'],
    ['i_atime',m.atime_s||'—','last access'],
    ['i_mtime',m.mtime_s||'—','last content modification'],
    ['i_ctime',m.ctime_s||'—','last inode change (not creation)'],
  ];
  fields.forEach(f=>{h+=`<div class="ifield"><span class="n">${f[0]}</span> = <span class="val">${esc(f[1])}</span><div class="desc">${esc(f[2])}</div></div>`});
  h+='<div class="dirent-note">Block pointers: i_addr[0..17] point straight at the first 18 data blocks; [18] is a single-indirect block (256 block numbers); [19] is double-indirect. 0 = hole (reads as zeros).</div>';
  h+='<table class="itab"><thead><tr><th>i_addr</th><th>role</th><th>block</th></tr></thead><tbody>';
  m.addr.forEach((a,i)=>{
    const role=i<18?('direct #'+i):(i===18?'single-indirect':'double-indirect');
    h+=`<tr><td>[${i}]</td><td>${role}</td><td>${a?a:'<span style="color:var(--faint)">hole</span>'}</td></tr>`;
  });
  h+='</tbody></table>';
  return h;
}
function fatEntryHTML(s){
  const m=s.meta;const a=m.attr;const flags=[];if(a&1)flags.push('read-only');if(a&2)flags.push('hidden');if(a&4)flags.push('system');if(a&0x10)flags.push('directory');if(a&0x20)flags.push('archive');
  let h='<div class="inode-note">FAT has no inodes — each file is a 32-byte directory entry plus a cluster chain in the FAT. FAT DOES store a creation time.</div>';
  const fields=[['name',s.path.split('/').pop(),'from the directory entry'],['attr','0x'+a.toString(16).padStart(2,'0'),flags.join(', ')||'none'],
    ['first cluster',m.cluster,'start of the FAT chain'],['clusters',m.clusters.join(', ')||'—','chain (EOC ends it)'],
    ['size',m.size.toLocaleString()+' B','file length'],['ctime · created',m.ctime_s||'—','FAT creation stamp'],
    ['mtime · written',m.mtime_s||'—','last write'],['atime · accessed',m.atime_s||'—','last access date']];
  fields.forEach(f=>{h+=`<div class="ifield"><span class="n">${f[0]}</span> = <span class="val">${esc(f[1])}</span><div class="desc">${esc(f[2])}</div></div>`});
  if(s.raw_inode){const bytes=s.raw_inode.match(/.{2}/g)||[];let hex='';
    for(let o=0;o<bytes.length;o+=16){hex+=o.toString(16).padStart(2,'0')+'  '+bytes.slice(o,o+16).join(' ')+'\n'}
    h+='<div class="dirent-note" style="margin-top:8px">raw 32-byte directory entry</div><pre id="insppre">'+esc(hex)+'</pre>';}
  return h;
}
function inodeBlockHTML(d){
  let h='<div class="dirent-note">This block is part of the inode table — '+d.inodes.length+' inodes of 64 bytes. Click an inode to open its file.</div>';
  h+='<table class="itab"><thead><tr><th>ino</th><th>type</th><th>mode</th><th class="num">size</th><th>nlink</th><th>mtime</th></tr></thead><tbody>';
  d.inodes.forEach(it=>{
    if(it.reserved){h+=`<tr><td>${it.ino}</td><td colspan="5" style="color:var(--faint)">reserved</td></tr>`;return}
    if(it.free){h+=`<tr><td>${it.ino}</td><td colspan="5" style="color:var(--faint)">free inode</td></tr>`;return}
    h+=`<tr><td class="ino-link" data-ino="${it.ino}">${it.ino}</td><td>${it.type}</td><td>${esc(it.perms)}</td><td class="num">${it.size.toLocaleString()}</td><td>${it.nlink}</td><td>${esc(it.mtime_s||'—')}</td></tr>`;
  });
  h+='</tbody></table>';
  setTimeout(()=>{document.querySelectorAll('#inspbody .ino-link').forEach(el=>el.onclick=async()=>{
    const ino=+el.dataset.ino;const p=state.map.paths[String(ino)];
    if(p)selectMapFile(p);else toast('inode '+ino+' has no path (detached)');
  })},0);
  return h;
}
function zoomBy(d){
  const sc=$('#mapscroll');const oldH=Math.max(1,mapState.rows*mapState.cell);const ratio=sc.scrollTop/oldH;
  mapState.cell=Math.max(10,Math.min(32,mapState.cell+d));mapLayout();
  sc.scrollTop=ratio*mapState.rows*mapState.cell;drawMapVisible();
}

/* ---- treemap ---- */
function layoutTreemap(entries,W,H,mode){
  let items=entries.slice();
  const totalReal=items.reduce((s,e)=>s+e.size,0);
  if(mode==='balanced'){
    const floor=Math.max(1,totalReal*0.03);
    items=items.map(e=>({...e,w:Math.max(e.size,floor)}));
  }else{
    items=items.filter(e=>e.size>0).map(e=>({...e,w:e.size}));
  }
  items.sort((a,b)=>b.w-a.w);
  const total=items.reduce((s,e)=>s+e.w,0);
  if(!total||W<=0||H<=0)return[];
  const scale=W*H/total,vals=items.map(e=>e.w*scale),rects=[];
  let x=0,y=0,w=W,h=H,i=0;
  while(i<vals.length){
    const side=Math.min(w,h);
    const worst=(row,sum)=>{const s2=sum*sum,mx=Math.max(...row),mn=Math.min(...row);return Math.max(side*side*mx/s2,s2/(side*side*mn))};
    let row=[vals[i]],sum=vals[i],wr=worst(row,sum),j2=i+1;
    while(j2<vals.length){const nr=[...row,vals[j2]],ns=sum+vals[j2],nw=worst(nr,ns);
      if(nw<=wr){row=nr;sum=ns;wr=nw;j2++}else break;}
    const thick=sum/side;let off=0;
    for(let k=0;k<row.length;k++){const len=row[k]/thick;
      if(w>=h)rects.push({e:items[i+k],x,y:y+off,w:thick,h:len});else rects.push({e:items[i+k],x:x+off,y,w:len,h:thick});
      off+=len;}
    if(w>=h){x+=thick;w-=thick}else{y+=thick;h-=thick}
    i=j2;
  }
  return rects;
}
async function loadTM(path){try{state.tmData=await j(`/api/treemap?${V()}&path=${enc(path)}`);state.tm=state.tmData.path;renderTM()}catch(e){toast(e.message)}}
function renderTM(){
  const d=state.tmData;if(!d)return;
  crumbs($('#tmcrumbs'),d.path,p=>loadTM(p));
  $('#tmup').disabled=d.parent===null;
  $('#tmmode').textContent=state.tmMode==='balanced'?'Balanced':'Proportional';
  $('#tmmode').classList.toggle('on',state.tmMode==='balanced');
  const box=$('#tm'),W=box.clientWidth-2,H=Math.max(340,Math.min(600,window.innerHeight-270));
  box.style.height=H+'px';box.innerHTML='';
  const rects=layoutTreemap(d.entries,W,H,state.tmMode);
  rects.forEach(r=>{
    const el=document.createElement('div');
    el.className='tmcell '+(r.e.type==='dir'?'tdir':(r.e.type==='file'?'tfile':'tspec'));
    el.style.cssText=`left:${r.x}px;top:${r.y}px;width:${Math.max(0,r.w)}px;height:${Math.max(0,r.h)}px`;
    el.title=`${r.e.name} · ${human(r.e.size)}`;
    if(r.w>40&&r.h>22)el.innerHTML=`<span class="tmname">${esc(r.e.name)}</span><span class="tmsize">${human(r.e.size)}</span>`;
    el.onclick=()=>{const p=join(d.path,r.e.name);if(r.e.type==='dir')loadTM(p);else selectTMFile(p)};
    box.appendChild(el);
  });
  const zero=state.tmMode==='balanced'?[]:d.entries.filter(e=>!e.size);
  $('#tmzero').innerHTML=zero.map(e=>`<span class="lg" data-p="${esc(join(d.path,e.name))}" data-t="${e.type}"><i style="background:${e.type==='dir'?'#3ffb8c':'#ffb454'}"></i>${esc(e.name)} · 0 B</span>`).join('');
  document.querySelectorAll('#tmzero .lg').forEach(el=>el.onclick=()=>{const p=el.dataset.p;if(el.dataset.t==='dir')loadTM(p);else selectTMFile(p)});
}
async function selectTMFile(path){
  try{const s=await j(`/api/inode?${V()}&path=${enc(path)}`);state.sel=s;const d=$('#tmdetail');
    renderDetailInto(d,s,{onClose:closeTMDetail,onOpenDir:(p)=>loadTM(p),openLabel:'▸ Zoom in'});
    d.classList.remove('hidden');$('#tab-tree').classList.add('withdetail');renderTM();}catch(e){toast(e.message)}
}
function closeTMDetail(){$('#tmdetail').classList.add('hidden');$('#tab-tree').classList.remove('withdetail');renderTM()}

/* ---- superblock ---- */
async function loadSuper(){
  try{
    const s=await j(`/api/super?${V()}`);
    $('#sbtitle').innerHTML=(isFat()?'FAT16 BIOS Parameter Block · sector 0 ':'struct filesys · block 1 ')+'<span id="sbbadge"></span>';
    $('#sbfields tbody').innerHTML=s.fields.map(f=>
      `<tr><td class="dim">${f.off}</td><td>${esc(f.name)}</td><td style="color:var(--phos)">${f.value===null?'…':esc(f.value)}</td><td class="dim">${esc(f.note)}</td></tr>`).join('');
    $('#sbbadge').innerHTML=isFat()?'<span class="badge ok">FAT16</span>':(s.fmod===1?'<span class="badge warn">DIRTY</span>':s.fmod===2?'<span class="badge ok">CLEAN</span>':'<span class="badge warn">fmod='+esc(s.fmod)+'</span>');
    $('#freestack').innerHTML=s.free_stack.map((b,i)=>`<span class="addr ${i===0?'chain':''}">${b}</span>`).join('')||'<span class="empty">'+(isFat()?'FAT uses a cluster table, not a free-block stack':'empty')+'</span>';
    $('#inostack').innerHTML=s.inode_stack.map(b=>`<span class="addr">${b}</span>`).join('')||'<span class="empty">'+(isFat()?'FAT has no inodes':'empty')+'</span>';
    $('#sbhex').textContent=s.hex;
    $('#sbuser').innerHTML=s.user?`<h3>volume label</h3><div class="dgrid"><span class="k">label</span><span class="v">“${esc(s.user.label)}”</span></div>`:'';
    const w=$('#sbwarn');
    if(s.warnings.length){w.innerHTML=s.warnings.map(x=>'⚠ '+esc(x)).join('<br>');w.classList.remove('hidden')}else w.classList.add('hidden');
  }catch(e){toast(e.message)}
}

/* ---- partitions ---- */
async function loadPart(){
  try{
    const d=await j('/api/mbr');
    $('#mbrsig').innerHTML=d.has_mbr?'<span class="badge ok">signature 55AA ✓</span>':'<span class="badge warn">no MBR</span>';
    $('#mbrnote').innerHTML=d.has_mbr?'Partition table at byte 446 (4 × 16 bytes). Both Fuzix and FAT16 partitions are decoded and browseable.':
      'No MBR partition table — whole image treated as one filesystem.';
    const th=$('#parttable thead'),tb=$('#parttable tbody');
    th.innerHTML='<tr><th>#</th><th>dev</th><th>boot</th><th>type</th><th class="num">LBA start</th><th class="num">blocks</th><th class="num">size</th><th>filesystem</th></tr>';
    tb.innerHTML='';
    d.partitions.forEach(p=>{
      const tr=document.createElement('tr');
      const vol=(p.vol_id!==null&&p.vol_id!==undefined)?state.info.volumes[p.vol_id]:state.info.volumes.find(v=>v.base===p.lba_start*512);
      if(vol&&vol.id===state.vol)tr.classList.add('active');
      let fs;
      if(p.type===0)fs='<span class="dim">empty</span>';
      else if(p.extended)fs='<span class="dim">extended (EBR)</span>';
      else if(vol)fs=`<span style="color:var(--phos)">${vol.fstype==='fat16'?'FAT16':'Fuzix'} ✓</span> <button class="btn partopen" data-v="${vol.id}">Open</button>`;
      else fs=`<span class="dim">${esc(p.type_name)} — not decoded</span>`;
      tr.innerHTML=`<td class="num">${p.index+1}</td><td class="dim">${esc(p.dev||('hda'+(p.index+1)))}</td><td class="dim">${p.boot===0x80?'yes':'—'}</td>
        <td class="dim">0x${p.type.toString(16).padStart(2,'0')} · ${esc(p.type_name)}</td>
        <td class="num">${p.lba_start.toLocaleString()}</td><td class="num">${p.lba_count.toLocaleString()}</td>
        <td class="num">${p.size_bytes?human(p.size_bytes):'—'}</td><td>${fs}</td>`;
      tb.appendChild(tr);
    });
    tb.querySelectorAll('.partopen').forEach(b=>b.onclick=async()=>{state.vol=+b.dataset.v;$('#vol').value=state.vol;await loadVol();loadPart();});
    $('#partvols').innerHTML='<div class="dirent-note">Decoded volumes: '+state.info.volumes.map(v=>`[${v.id}] ${v.fstype==='fat16'?'FAT16':'Fuzix'} · ${esc(v.label)} (${human(v.size_bytes)})`).join(' · ')+'</div>';
  }catch(e){toast(e.message)}
}

/* ---- preview ---- */
async function preview(path){
  try{const r=await fetch(`/api/file?${V()}&path=${enc(path)}&limit=131072`);
    if(!r.ok)throw new Error((await r.json()).error);
    const buf=new Uint8Array(await r.arrayBuffer());
    const s=state.sel&&state.sel.path===path?state.sel:null;
    state.pv={path,buf,mode:'text',full:s?s.meta.size:buf.length};
    $('#pvtitle').textContent=path;$('#pvdl').href=`/api/file?${V()}&path=${enc(path)}`;
    renderPV();$('#modal').classList.remove('hidden');}catch(e){toast(e.message)}
}
function renderPV(){
  const {buf,mode,full}=state.pv;let out='';
  if(mode==='text')out=new TextDecoder('utf-8').decode(buf);
  else{const lines=[];
    for(let o=0;o<buf.length;o+=16){const row=buf.slice(o,o+16);
      const hex=Array.from(row).map(b=>b.toString(16).padStart(2,'0')).join(' ').padEnd(47);
      const asc=Array.from(row).map(b=>b>=32&&b<127?String.fromCharCode(b):'.').join('');
      lines.push(o.toString(16).padStart(6,'0')+'  '+hex+'  '+asc);}
    out=lines.join('\n');}
  $('#pvpre').textContent=out;
  $('#pvfoot').textContent=`showing ${buf.length.toLocaleString()} of ${full.toLocaleString()} bytes · ${mode.toUpperCase()} · Esc to close`;
  $('#pvtext').classList.toggle('on',mode==='text');$('#pvhex').classList.toggle('on',mode==='hex');
}

/* ---- live view ---- */
async function pathExists(p){try{await j(`/api/list?${V()}&path=${enc(p)}`);return true}catch(e){return false}}
function startLive(){const my=++liveState.token;liveLoop(my)}
async function liveLoop(my){
while(liveState.on&&liveState.token===my){
if(document.hidden){await new Promise(r=>setTimeout(r,1500));continue}
try{
const r=await j(`/api/watch?gen=${liveState.gen}`);
liveState.fail=0;
if(!(liveState.on&&liveState.token===my))break;
if(r.gen!==liveState.gen){const ok=await liveRefresh();if(!ok)await new Promise(r2=>setTimeout(r2,1000));}
}catch(e){
if(!(liveState.on&&liveState.token===my))break;
liveState.fail++;
await new Promise(r=>setTimeout(r,Math.min(5000,500*liveState.fail)));
}
}
}
async function liveRefresh(){
if(liveState.busy)return false;liveState.busy=true;
try{
const info=await j('/api/info');
state.info=info;liveState.gen=info.gen||0;
const keepVol=Math.min(state.vol,info.volumes.length-1);
const sel=$('#vol');sel.innerHTML='';
info.volumes.forEach(v=>{const o=document.createElement('option');o.value=v.id;
o.textContent=`[${v.fstype==='fat16'?'FAT16':'Fuzix'}] ${v.label} — ${human(v.size_bytes)}`;sel.appendChild(o)});
sel.value=keepVol;
$('#imgname').textContent=info.image.name+' · '+human(info.image.size);
if(keepVol!==state.vol){state.vol=keepVol;await loadVol();}
else{
const v=info.volumes[state.vol];
state.fstype=v.fstype||'fuzix';
$('#fsline').textContent=`${v.fstype==='fat16'?'FAT16':'Fuzix'} · ${v.fsize} ${v.fstype==='fat16'?'sectors':'blocks'} × ${v.bs} B · ${v.files} files · ${v.dirs} dirs`;
const wb=$('#warnbar');
if(v.warnings.length){wb.innerHTML=v.warnings.map(w=>'⚠ '+esc(w)).join('<br>');wb.classList.remove('hidden')}else wb.classList.add('hidden');
const openSet=new Set(Object.values(treeNodes).filter(o=>o.kids&&!o.kids.classList.contains('hidden')).map(o=>o.n.path));
state.tree=await j('/api/tree?'+V());
renderTree();
openSet.forEach(p=>{const o=treeNodes[p];if(o&&o.kids){o.kids.classList.remove('hidden');if(o.n.children.length)o.caret.textContent='▾'}});
if(state.tab==='browser'&&!$('#backc')){
const sp=state.sel&&state.sel.path;
let p=state.path;
while(p!=='/'&&!(await pathExists(p)))p=parent(p);
await nav(p);
if(sp&&document.querySelector(`#files tr[data-path="${CSS.escape(sp)}"]`))select(sp);
}
if(state.tab==='map'){
const sc=$('#mapscroll');const top=sc.scrollTop;
const keep=state.mapSel&&state.mapSel.path;const keepMode=state.inspMode;
state.map=null;await loadMap();
if(keep&&mapTreeNodes[keep]){await selectMapFile(keep);state.inspMode=keepMode;renderInspector();}
sc.scrollTop=top;drawMapVisible();
}
if(state.tab==='super')loadSuper();
if(state.tab==='tree')loadTM(state.tm);
if(state.tab==='part')loadPart();
}
const b=$('#live');b.classList.remove('pulse');void b.offsetWidth;b.classList.add('pulse');
return true;
}catch(e){return false /* transient (e.g. mid-reload); retried at <=1 Hz */}
finally{liveState.busy=false}
}
/* ---- tabs & wiring ---- */
function setTab(t){
  state.tab=t;
  document.querySelectorAll('.tabs button').forEach(b=>b.classList.toggle('active',b.dataset.tab===t));
  document.querySelectorAll('.panel').forEach(p=>p.classList.toggle('active',p.id==='tab-'+t));
  if(t==='map'){if(!state.map)loadMap();else mapLayout()}
  if(t==='super')loadSuper();
  if(t==='part')loadPart();
  if(t==='tree'&&!state.tmData)loadTM(state.tm);else if(t==='tree')renderTM();
}
document.querySelectorAll('.tabs button').forEach(b=>b.onclick=()=>setTab(b.dataset.tab));
$('#vol').onchange=e=>{state.vol=+e.target.value;loadVol()};
$('#reload').onclick=async()=>{try{const v=state.vol;state.info=await j('/api/reload',{method:'POST'});state.vol=Math.min(v,state.info.volumes.length-1);await init();toast('image re-read')}catch(e){toast(e.message)}};
$('#search').addEventListener('keydown',async e=>{
  if(e.key==='Enter'){const q=e.target.value.trim();if(!q){nav(state.path);return}
    try{renderSearch(await j(`/api/search?${V()}&q=${enc(q)}`),q)}catch(err){toast(err.message)}}
  if(e.key==='Escape'){e.target.value='';nav(state.path)}
});
$('#tmup').onclick=()=>{if(state.tmData&&state.tmData.parent!==null)loadTM(state.tmData.parent)};
$('#tmmode').onclick=()=>{state.tmMode=state.tmMode==='balanced'?'bytes':'balanced';renderTM()};
$('#zoomin').onclick=()=>zoomBy(2);$('#zoomout').onclick=()=>zoomBy(-2);
$('#mapscroll').addEventListener('scroll',()=>requestAnimationFrame(drawMapVisible));
$('#mapcv').addEventListener('mousemove',ev=>{
  if(!state.map)return;const b=mapBlockAt(ev);const el=$('#mapinfo');
  if(b===null){el.textContent='Hover a block · click to identify & inspect.';return}
  const m=state.map,ino=m.owners[b],p=ino?m.paths[String(ino)]:null;
  el.innerHTML=`<b>${esc(roleTitle(b))}</b> · ${isFat()?'sector':'block'} ${b}${p?` · <b>${esc(p)}</b>`:''} — click to inspect`;
});
$('#mapcv').addEventListener('click',ev=>{if(!state.map)return;const b=mapBlockAt(ev);if(b!==null)selectMapBlock(b)});
$('#pvclose').onclick=()=>$('#modal').classList.add('hidden');
$('#modal').addEventListener('click',e=>{if(e.target.id==='modal')$('#modal').classList.add('hidden')});
$('#pvtext').onclick=()=>{state.pv.mode='text';renderPV()};
$('#pvhex').onclick=()=>{state.pv.mode='hex';renderPV()};
window.addEventListener('resize',()=>{if(state.tab==='map')mapLayout();if(state.tab==='tree')renderTM()});
document.addEventListener('keydown',e=>{
  if(e.key==='Escape')$('#modal').classList.add('hidden');
  const tag=(document.activeElement||{}).tagName;
  if(tag==='INPUT'||tag==='SELECT'||tag==='TEXTAREA')return;
  if(e.key==='/'){e.preventDefault();setTab('browser');$('#search').focus()}
  if(e.key==='Backspace'&&state.tab==='browser'){e.preventDefault();const p=parent(state.path);if(state.path!=='/')nav(p)}
  if(state.tab==='map'&&state.mapSel){
    if(e.key==='ArrowDown'){e.preventDefault();inspStep(1)}
    if(e.key==='ArrowUp'){e.preventDefault();inspStep(-1)}
  }
});
$('#live').onclick=()=>{liveState.on=!liveState.on;const b=$('#live');
b.classList.toggle('on',liveState.on);b.textContent=liveState.on?'● Live':'○ Paused';
if(liveState.on)startLive();};
init().then(()=>startLive()).catch(e=>toast('init failed: '+e.message));
</script>
</body>
</html>
"""

if __name__ == '__main__':
    main()
