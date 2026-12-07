# Lab 15 - SoftSPI loopback on VIA Port B (PB0=SCK, PB1=MOSI, PB2=MISO)
from machine import Pin, SoftSPI


def run():
    spi = SoftSPI(
        baudrate=100_000,
        polarity=0,
        phase=0,
        sck=Pin(8),
        mosi=Pin(9),
        miso=Pin(10),
    )
    tx = bytes([0xA5, 0x5A, 0x0F, 0xF0])
    rx = bytearray(len(tx))
    spi.write_readinto(tx, rx)
    print("TX:", list(tx), "RX:", list(rx))
    return list(tx), list(rx)


if __name__ == "__main__":
    run()
