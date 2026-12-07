# Lab 17 - Board control with the neo module
import neo
import machine


def run():
    si = neo.sys_info()
    mi = neo.mem_info()
    sdp = neo.sd_present()
    sdc = neo.sd_media_changed()
    print("System:", si)
    print("Heap:", mi)
    print("SD present:", sdp, "changed:", sdc)

    neo.slow_mode(True)
    f_slow = machine.freq()
    print("Slow mode freq:", f_slow, "Hz")
    neo.slow_mode(False)
    f_norm = machine.freq()
    print("Normal freq:", f_norm, "Hz")
    return si, mi, sdp, sdc, f_slow, f_norm


if __name__ == "__main__":
    run()
