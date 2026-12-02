#!/usr/bin/env python3
import sys

def hex_to_bin(hex_path, bin_path, size=4096, fill=0xFF):
    buf = bytearray([fill] * size)
    with open(hex_path, "r") as f:
        for line in f:
            line = line.strip()
            if not line.startswith(":"):
                continue
            count = int(line[1:3], 16)
            addr  = int(line[3:7], 16)
            rtype = int(line[7:9], 16)
            if rtype == 0x00:
                for i in range(count):
                    if addr + i < size:
                        buf[addr + i] = int(line[9 + i*2 : 11 + i*2], 16)
    with open(bin_path, "wb") as f:
        f.write(buf)

if __name__ == "__main__":
    hex_to_bin(sys.argv[1], sys.argv[2], int(sys.argv[3], 0) if len(sys.argv) > 3 else 4096)
