"""Linear-sweep helpers over the firmware image.

usage: python scan.py FIRMWARE switches          list tbb/tbh switch statements with the compare before them
       python scan.py FIRMWARE cmpimm VALUE      list 'cmp rX, #VALUE' sites
       python scan.py FIRMWARE funcs             list function starts (push {.., lr}) and BL targets
"""
import struct
import sys

from capstone import CS_ARCH_ARM, CS_MODE_MCLASS, CS_MODE_THUMB, Cs

BASE = 0x08007000
d = open(sys.argv[1], "rb").read()
md = Cs(CS_ARCH_ARM, CS_MODE_THUMB | CS_MODE_MCLASS)


def sweep():
    """Linear sweep that resyncs on undecodable halfwords."""
    off = 0x0C0  # after the vector table
    out = []
    while off < len(d) - 1:
        got = False
        for ins in md.disasm(d[off:off + 4], BASE + off, count=1):
            out.append(ins)
            off += ins.size
            got = True
        if not got:
            off += 2
    return out


ins_list = sweep()
mode = sys.argv[2]
if mode == "switches":
    for i, ins in enumerate(ins_list):
        if ins.mnemonic in ("tbb", "tbh"):
            ctx = ins_list[max(0, i - 4):i + 1]
            print(" | ".join(f"{x.address:08x} {x.mnemonic} {x.op_str}" for x in ctx))
elif mode == "cmpimm":
    v = int(sys.argv[3], 0)
    for i, ins in enumerate(ins_list):
        if ins.mnemonic.startswith("cmp") and ins.op_str.endswith(f"#{v:#x}") or ins.op_str.endswith(f"#{v}"):
            if ins.mnemonic.startswith("cmp"):
                ctx = ins_list[max(0, i - 2):i + 2]
                print(" | ".join(f"{x.address:08x} {x.mnemonic} {x.op_str}" for x in ctx))
elif mode == "funcs":
    targets = {}
    for ins in ins_list:
        if ins.mnemonic == "bl":
            t = int(ins.op_str[1:], 0)
            targets[t] = targets.get(t, 0) + 1
    for t, n in sorted(targets.items()):
        print(f"{t:#010x} called {n}x")
