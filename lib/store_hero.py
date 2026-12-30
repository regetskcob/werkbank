#!/usr/bin/env python3
"""The two wide store pictures (App Store: product page header and search result)
from one page of the project.

Called by `werkbank hero` in the root of a project; needs Chrome and Pillow.
store/hero/hero.html draws the scene, store/hero/<lang>/{header,search}.png come
out of it. The page is opened as hero.html?lang=de&surface=header (search) in
1920 × 823 (1920 × 1280) points at twice the density. It may link
lib/hero.css for device frames. What matters belongs into the middle: Apple
covers and crops the edges, --guides draws the safe area for a look.
--macos draws the pictures of the Mac version alone (hero.html?…&platform=macos)
into store/hero/macos/<lang>/; `werkbank asc --shots` prefers them there.
"""

import os
import subprocess
import sys
import tempfile
from pathlib import Path

from PIL import Image, ImageDraw

# Surface → size, safe area (x, y, width, height)
SURFACES = {"header": ((3840, 1646), (1097, 493, 1646, 661)),
            "search": ((3840, 2560), (836, 765, 2168, 1030))}
CHROMES = ["/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
           "/Applications/Chromium.app/Contents/MacOS/Chromium", "/usr/bin/google-chrome", "/usr/bin/chromium"]


def main():
    guides = "--guides" in sys.argv
    platform = "macos" if "--macos" in sys.argv else ""
    langs = [a for a in sys.argv[1:] if not a.startswith("-")]
    page = Path("store/hero/hero.html").resolve()
    chrome = os.environ.get("WB_CHROME") or next((c for c in CHROMES if os.path.exists(c)), None)
    if not chrome:
        sys.exit("error: no Chrome found (WB_CHROME=<path>)")
    for loc in langs:
        for surface, (size, safe) in SURFACES.items():
            out = page.parent / platform / loc / f"{surface}.png"
            with tempfile.TemporaryDirectory() as tmp:
                shot = Path(tmp, "shot.png")
                # Chrome cuts the window by its frame; the picture is taken taller and cropped.
                run = subprocess.run([chrome, "--enable-logging=stderr", "--headless=new", "--hide-scrollbars", "--allow-file-access-from-files",
                                f"--user-data-dir={tmp}/profile", "--force-device-scale-factor=2",
                                f"--window-size={size[0] // 2},{size[1] // 2 + 200}", "--virtual-time-budget=4000",
                                f"--screenshot={shot}", f"{page.as_uri()}?lang={loc[:2]}&surface={surface}&platform={platform}"],
                               check=True, capture_output=True, timeout=120)
                broken = [x for x in run.stderr.decode(errors="replace").splitlines() if "Uncaught" in x]
                if broken:
                    sys.exit(f"error: {page.name}: {broken[0].split('] ', 1)[-1]}")
                image = Image.open(shot).convert("RGB").crop((0, 0, *size))
            if guides:
                x, y, w, h = safe
                ImageDraw.Draw(image).rectangle((x, y, x + w, y + h), outline="#FF00AA", width=6)
                out = Path("build/hero") / platform / loc / f"{surface}.png"
            out.parent.mkdir(parents=True, exist_ok=True)
            image.save(out, optimize=True)
            print(f"  {out}: {size[0]} × {size[1]}")


main()
