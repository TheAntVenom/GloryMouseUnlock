"""Checks two findings from the firmware on the real mouse, using only commands the disassembly shows are safe:

  07 82 PP  -> the mouse copies profile PP's saved lighting (from its EEPROM) into its read buffer (read only)
  07 23 00 R G B -> all LEDs to one colour in RAM only (effect 9, nothing saved)

Reads the saved lighting, sets a RAM-only colour, then reads the saved lighting again: if the second read still
shows the old colour, the direct command didn't touch the EEPROM.
"""
import sys
import time

import hid

VID, PID = 0x320F, 0x827A


def open_mouse():
    for d in hid.enumerate(VID, PID):
        if d["usage_page"] == 0xFF01 and d["usage"] == 0x01:
            dev = hid.device()
            dev.open_path(d["path"])
            return dev
    sys.exit("mouse not found")


def cmd(dev, *payload):
    buf = bytearray(64)
    buf[: len(payload)] = bytes(payload)
    dev.send_feature_report(bytes(buf))
    time.sleep(0.05)


def read_saved_lighting(dev, profile):
    cmd(dev, 0x07, 0x82, profile)
    r = bytes(dev.get_feature_report(0x07, 520))  # feature report 7 is 520 bytes on this mouse
    return r


dev = open_mouse()
try:
    before = read_saved_lighting(dev, 1)
    print("saved lighting before:", before[:48].hex(" "))
    rgb = bytes.fromhex(sys.argv[1] if len(sys.argv) > 1 else "0000ff")
    cmd(dev, 0x07, 0x23, 0x00, *rgb)
    print("sent RAM-only colour", rgb.hex())
    after = read_saved_lighting(dev, 1)
    print("saved lighting after: ", after[:48].hex(" "))
    print("EEPROM unchanged" if before == after else "EEPROM CHANGED")
finally:
    dev.close()
