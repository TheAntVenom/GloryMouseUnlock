"""List 32-bit literals in the firmware that look like peripheral / RAM / flash addresses, with counts."""
import collections
import struct
import sys

BASE = 0x08007000
d = open(sys.argv[1], "rb").read()
c = collections.Counter()
where = collections.defaultdict(list)
for i in range(0, len(d) - 3, 4):
    v = struct.unpack_from("<I", d, i)[0]
    if 0x40000000 <= v < 0x60000000 or 0xE0000000 <= v < 0xE0100000 or 0x1FF00000 <= v < 0x20000000:
        c[v] += 1
        where[v].append(BASE + i)
for v, n in sorted(c.items()):
    print(f"{v:#010x} x{n}  first at {where[v][0]:#010x}")
