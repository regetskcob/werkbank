#!/usr/bin/env python3
"""streuwerk/media/media.yaml – the pictures and recordings of a product that Streuwerk
may use in posts (its docs/product-media.md) – checked against the files.

    product_media.py                               is every entry right?
    product_media.py --add <file> <id> <device> <alt text>   append an entry

Checks what Streuwerk refuses on import: files that are gone, a size that does not fit
the picture, an id used twice, a recording without still or length. Standard library
only, so the manifest is read as the simple list it is, not as YAML in general.
"""

import os
import re
import struct
import subprocess
import sys

MANIFEST = "streuwerk/media/media.yaml"


def entries(text):
    """The entries with their line number; values stay text."""
    found = []
    for n, line in enumerate(text.splitlines(), 1):
        start = re.match(r"\s*- id:\s*(\S+)", line)
        if start:
            found.append({"id": start.group(1).strip("'\""), "at": n})
            continue
        field = re.match(r"\s+(\w+):\s*(.*?)\s*$", line)
        if field and found:
            found[-1][field.group(1)] = re.sub(r"\s+#.*$", "", field.group(2)).strip("'\"")
    return found


def png_size(path):
    with open(path, "rb") as f:
        head = f.read(24)
    return list(struct.unpack(">II", head[16:24])) if head[:8] == b"\x89PNG\r\n\x1a\n" else None


def problems(text):
    seen, out = set(), []
    for e in entries(text):
        where = f"{MANIFEST}:{e['at']} {e['id']}"
        if e["id"] in seen:
            out.append(f"{where}: id used twice")
        seen.add(e["id"])
        for key in ("path", "poster"):
            if e.get(key) and not os.path.isfile(e[key]):
                out.append(f"{where}: {e[key]} is gone")
        if not e.get("path"):
            out.append(f"{where}: no path")
        elif e.get("size") and os.path.isfile(e["path"]):
            real = png_size(e["path"])
            if real and real != [int(x) for x in re.findall(r"\d+", e["size"])]:
                out.append(f"{where}: size {e['size']}, the picture has {real}")
        if e.get("kind") == "recording" and not (e.get("poster") and e.get("seconds")):
            out.append(f"{where}: a recording needs poster and seconds")
    return out


def add(path, ident, device, alt):
    text = open(MANIFEST, encoding="utf-8").read() if os.path.exists(MANIFEST) else (
        "# Product media for Streuwerk (its docs/product-media.md), paths from the root of the repository.\nmedia:\n")
    if any(e["id"] == ident for e in entries(text)):
        raise SystemExit(f"error: {ident} is there already")
    if not os.path.isfile(path):
        raise SystemExit(f"error: {path} missing")
    video = path.lower().endswith((".mp4", ".mov"))
    lines = [f"  - id: {ident}", f"    path: {path}", f"    kind: {'recording' if video else 'screenshot'}",
             f"    device: {device}"]
    if video:
        still = os.path.splitext(path)[0] + ".png"
        if not os.path.isfile(still):
            raise SystemExit(f"error: {still} missing – werkbank record writes it")
        length = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", path],
                                capture_output=True, text=True, check=True).stdout.strip()
        lines += [f"    poster: {still}", f"    seconds: {float(length):.1f}"]
    elif png_size(path):
        lines.append(f"    size: {png_size(path)}")
    # Quoted, as an alt text may hold a colon.
    lines.append("    alt: '" + alt.replace("'", "''") + "'")
    os.makedirs(os.path.dirname(MANIFEST), exist_ok=True)
    with open(MANIFEST, "w", encoding="utf-8") as f:
        f.write(text.rstrip("\n") + "\n" + "\n".join(lines) + "\n")
    print(f"{MANIFEST}: {ident} added")


def main():
    if sys.argv[1:2] == ["--add"]:
        if len(sys.argv) != 6:
            raise SystemExit("usage: werkbank media --add <file> <id> <phone|tablet|desktop> <alt text>")
        return add(*sys.argv[2:])
    if not os.path.exists(MANIFEST):
        print(f"no {MANIFEST}")
        return
    text = open(MANIFEST, encoding="utf-8").read()
    wrong = problems(text)
    for line in wrong:
        print(line, file=sys.stderr)
    if wrong:
        raise SystemExit(1)
    print(f"{MANIFEST}: {len(entries(text))} media, all there")


if __name__ == "__main__":
    main()
