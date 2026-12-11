"""Minimal read-only asar reader: list files, grep, and extract selected entries.

usage:
  python asar.py ARCHIVE list [substring]
  python asar.py ARCHIVE grep REGEX [path-substring]
  python asar.py ARCHIVE extract PATH OUTDIR
"""
import json, os, re, struct, sys


def open_asar(path):
    f = open(path, "rb")
    # Chromium pickle: [4: size of header pickle][4: pickle payload size][4: json len][json]
    f.seek(0)
    _, header_size, _, json_len = struct.unpack("<IIII", f.read(16))
    header = json.loads(f.read(json_len).decode("utf-8"))
    base = 8 + header_size
    return f, header, base


def walk(node, prefix=""):
    for name, child in node.get("files", {}).items():
        p = f"{prefix}/{name}" if prefix else name
        if "files" in child:
            yield from walk(child, p)
        else:
            yield p, child


def read(f, base, entry):
    if entry.get("unpacked"):
        return None
    f.seek(base + int(entry["offset"]))
    return f.read(entry["size"])


def main():
    archive, cmd = sys.argv[1], sys.argv[2]
    f, header, base = open_asar(archive)
    if cmd == "list":
        sub = sys.argv[3] if len(sys.argv) > 3 else ""
        for p, e in walk(header):
            if sub in p:
                print(e.get("size", 0), p)
    elif cmd == "grep":
        rx = re.compile(sys.argv[3].encode())
        sub = sys.argv[4] if len(sys.argv) > 4 else ""
        for p, e in walk(header):
            if sub not in p or e.get("size", 0) > 50_000_000:
                continue
            data = read(f, base, e)
            if not data:
                continue
            for m in rx.finditer(data):
                s = max(0, m.start() - 120)
                ctx = data[s:m.end() + 120].decode("utf-8", "replace").replace("\n", " ")
                print(f"{p} @{m.start()}: {ctx}")
    elif cmd == "extract":
        target, outdir = sys.argv[3], sys.argv[4]
        for p, e in walk(header):
            if p == target or p.startswith(target + "/"):
                data = read(f, base, e)
                if data is None:
                    continue
                out = os.path.join(outdir, *p.split("/"))
                os.makedirs(os.path.dirname(out), exist_ok=True)
                with open(out, "wb") as o:
                    o.write(data)
                print("extracted", p)


if __name__ == "__main__":
    main()
