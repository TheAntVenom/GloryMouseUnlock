"""Thumb disassembly of the firmware image, with literal-pool values resolved.

usage: python disasm.py FIRMWARE START_ADDR [LENGTH]      (addresses in hex, image based at 0x08007000)
       python disasm.py FIRMWARE refs ADDR                 (find literal pools / BL calls that reference ADDR)
"""
import struct
import sys

from capstone import CS_ARCH_ARM, CS_MODE_THUMB, CS_MODE_MCLASS, Cs

BASE = 0x08007000
d = open(sys.argv[1], "rb").read()
md = Cs(CS_ARCH_ARM, CS_MODE_THUMB | CS_MODE_MCLASS)
md.detail = False


def word(addr):
    o = addr - BASE
    return struct.unpack_from("<I", d, o)[0] if 0 <= o <= len(d) - 4 else None


def dis(start, length):
    code = d[start - BASE:start - BASE + length]
    for ins in md.disasm(code, start):
        extra = ""
        if ins.mnemonic.startswith("ldr") and "[pc" in ins.op_str:
            try:
                imm = int(ins.op_str.split("#")[-1].rstrip("]"), 0)
            except ValueError:
                imm = 0
            lit = ((ins.address + 4) & ~3) + imm
            v = word(lit)
            if v is not None:
                extra = f"   ; ={v:#010x}"
        print(f"{ins.address:08x}: {ins.bytes.hex():<10} {ins.mnemonic:<8} {ins.op_str}{extra}")


def refs(target):
    # literal pool words equal to target (or target|1 for function pointers)
    for i in range(0, len(d) - 3, 4):
        v = struct.unpack_from("<I", d, i)[0]
        if v in (target, target | 1):
            print(f"literal {BASE + i:#010x} = {v:#010x}")
    # BL / B.W calls
    for i in range(0, len(d) - 3, 2):
        for ins in md.disasm(d[i:i + 4], BASE + i):
            if ins.mnemonic in ("bl", "b.w", "blx") and ins.op_str.startswith("#"):
                if int(ins.op_str[1:], 0) == target:
                    print(f"{ins.mnemonic} from {ins.address:#010x}")
            break


if sys.argv[2] == "refs":
    refs(int(sys.argv[3], 16))
else:
    dis(int(sys.argv[2], 16), int(sys.argv[3], 16) if len(sys.argv) > 3 else 0x100)
