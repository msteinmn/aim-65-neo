# Lab 18 - Appending to SD-card log files ("a" and "ab")
import os
import struct


def run(text_file="APPLOG.TXT", bin_file="APPBIN.BIN"):
    # Text append: write header once, then append records in separate opens
    with open(text_file, "w") as f:
        f.write("seq,event\n")

    for seq, label in ((1, "BOOT"), (2, "SAMPLE"), (3, "DONE")):
        with open(text_file, "a") as f:
            f.write("%d,%s\n" % (seq, label))

    with open(text_file, "r") as f:
        lines = [line.rstrip() for line in f]

    # Binary append: write two 16-bit records, then append two more
    with open(bin_file, "wb") as f:
        f.write(struct.pack("<HH", 100, 200))

    with open(bin_file, "ab") as f:
        f.write(struct.pack("<HH", 300, 400))

    with open(bin_file, "rb") as f:
        raw = f.read()

    vals = struct.unpack("<HHHH", raw)
    print("TEXT LINES:", lines)
    print("BIN LEN:", len(raw), "VALS:", vals)
    return lines, vals


if __name__ == "__main__":
    run()
