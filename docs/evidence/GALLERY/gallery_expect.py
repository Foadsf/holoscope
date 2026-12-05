"""Expected gallery split (user / test) of the phone's capture folder, from the rules alone (not the app's code).

Usage: python -I gallery_expect.py <names.txt> <dir with the PNG heads> <dir with the report_*.json>
names.txt: the folder's file names, one per line. A PNG head is its first 256 KB (the holoscope iTXt chunk is written
before IDAT). Prints JSON: counts, and the names in each group, newest first is not known here (sorted by name).

Rules (the orchestrator's brief and Report.source in #68): a gallery file is photo_* or stitch_* with .png or .jpg.
It is the user's if its image metadata says source "user"; else if its run's report says "user" (the run id is the
name without prefix and extension, then with trailing _parts removed, longest first, the first report that exists);
with no field in either, if its name is the shutter's: (photo|stitch)_YYYYMMDD-HHMMSS(_suffix)?.(png|jpg).
"""
import json
import os
import re
import struct
import sys
import zlib

UI_NAME = re.compile(r"^(photo|stitch)_\d{8}-\d{6}(_[a-z]+)?\.(png|jpg)$")


def png_text(path, keyword="holoscope"):
    try:
        b = open(path, "rb").read()
    except OSError:
        return None
    if b[1:4] != b"PNG":
        return None
    i = 8
    while i + 8 <= len(b):
        n, = struct.unpack(">I", b[i:i + 4])
        t = b[i + 4:i + 8]
        d = b[i + 8:i + 8 + n]
        if t in (b"iTXt", b"tEXt"):
            z = d.find(b"\0")
            if d[:z].decode("latin-1") == keyword:
                if t == b"tEXt":
                    return d[z + 1:].decode("latin-1")
                comp = d[z + 1]
                lang = d.find(b"\0", z + 3)
                trans = d.find(b"\0", lang + 1)
                body = d[trans + 1:]
                return (zlib.decompress(body) if comp else body).decode("utf-8")
        if t in (b"IDAT", b"IEND"):
            return None
        i += 12 + n
    return None


def candidates(name):
    stem = name.rsplit(".", 1)[0]
    for p in ("photo_", "stitch_"):
        if stem.startswith(p):
            run = stem[len(p):]
            break
    else:
        return []
    out = []
    while run:
        out.append(run)
        if "_" not in run[1:]:
            break
        run = run[:run.rindex("_")]
    return out


def main():
    names = [l.strip() for l in open(sys.argv[1]) if l.strip()]
    heads, reps = sys.argv[2], sys.argv[3]
    gallery = [n for n in names if (n.startswith("photo_") or n.startswith("stitch_")) and n.endswith((".png", ".jpg"))]
    present = set(names)
    user, test = [], []
    for n in sorted(gallery):
        src = None
        if n.endswith(".png"):
            t = png_text(os.path.join(heads, n))
            if t:
                try:
                    src = json.loads(t).get("source")
                except ValueError:
                    src = None
        if src is None:
            for run in candidates(n):
                r = "report_%s.json" % run
                if r in present:
                    try:
                        src = json.load(open(os.path.join(reps, r), encoding="utf-8")).get("source")
                    except (OSError, ValueError):
                        src = None
                    break
        is_user = src == "user" if src is not None else bool(UI_NAME.match(n))
        (user if is_user else test).append(n)
    print(json.dumps({"total": len(gallery), "user": len(user), "test": len(test), "user_files": user,
                      "test_files": test}, indent=1))


if __name__ == "__main__":
    main()
