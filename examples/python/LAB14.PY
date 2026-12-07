# Lab 14 - 8-bit additive checksum tool
def checksum(name):
    s = 0
    with open(name, "rb") as f:
        while True:
            chunk = f.read(64)
            if not chunk:
                break
            for b in chunk:
                s = (s + b) & 0xFF
    return s


def run(name="HELLO.TXT"):
    with open(name, "w") as f:
        f.write("AIM-65 NEO\n")
    s = checksum(name)
    print("SUM8 = %02X" % s)
    return s


if __name__ == "__main__":
    run()
