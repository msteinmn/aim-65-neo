from __future__ import annotations


def test_rtc_set_with_backspace_and_read(aim65) -> None:
    aim65.boot()

    # 'T' -> CMD_T (Set RTC Time & Date)
    aim65.send("T")
    aim65.expect("TIME (HHMMSS)=")
    # Type '199', backspace the '9', then finish '1500' -> 19:15:00
    aim65.send("199\x081500\r")

    aim65.expect("DATE (DDMMYY)=")
    aim65.send("241126\r")

    aim65.expect("DAY (1-7)=")
    aim65.send("2\r")

    aim65.expect("DONE")
    aim65.expect("<")

    # '0' -> CMD_C (Show RTC Time & Date)
    out = aim65.send_command("0", append_cr=False)
    assert "TIME: 19:15:" in out
    assert "24.11.26" in out
