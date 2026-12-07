# Lab 16 - Bridged I2C(0) bus scan and DS3231M RTC read
from machine import I2C


def run():
    i2c = I2C(0, freq=100_000)
    devs = i2c.scan()
    print("I2C devices:", [hex(a) for a in devs])
    raw = None
    if 0x68 in devs:
        raw = i2c.readfrom_mem(0x68, 0x00, 7)
        print("DS3231M raw BCD:", [hex(b) for b in raw])
    return devs, raw


if __name__ == "__main__":
    run()
