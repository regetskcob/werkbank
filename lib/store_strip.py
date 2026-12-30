"""The scene of the store pictures: store/hero/strip.html, drawn by Chrome.

One scene runs through all pictures of a device, so they belong together and to
the header picture (hero.html). `.back` lies behind the devices, `.front` before
them. The page links lib/strip.js, which knows size, number and layer.
Used by store_frames.py and by projects that frame their pictures themselves:

    from store_strip import Strip
    strip = Strip(Path("store/hero/strip.html"))
    back, front = strip.layers("iphone", "de", (1320, 2868), count=5)[0]
"""

import os
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from PIL import Image

CHROMES = ["/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
           "/Applications/Chromium.app/Contents/MacOS/Chromium", "/usr/bin/google-chrome", "/usr/bin/chromium"]


def points(size):
    """The page's size in points for a picture of [size] pixels."""
    w, h = size
    high = 956 if h > w else 720
    return round(w * high / h), high


class Strip:
    def __init__(self, page):
        self.page = Path(page).resolve()
        self.chrome = os.environ.get("WB_CHROME") or next((c for c in CHROMES if os.path.exists(c)), None)
        if not self.chrome:
            sys.exit("error: no Chrome found (WB_CHROME=<path>)")

    def shoot(self, *job):
        # Headless Chrome dies now and then on a busy machine.
        for wait in (2, 10, 30, 0):
            try:
                return self.once(*job)
            except (subprocess.SubprocessError, OSError):
                if not wait:
                    raise
                time.sleep(wait)

    def once(self, device, lang, size, count, index, layer):
        w, h = points(size)
        with tempfile.TemporaryDirectory() as tmp:
            shot = Path(tmp, "shot.png")
            # Chrome cuts the window by its frame; the picture is taken taller and cropped.
            run = subprocess.run(
                [self.chrome, "--enable-logging=stderr", "--headless=new", "--hide-scrollbars", "--allow-file-access-from-files",
                 f"--user-data-dir={tmp}/profile", f"--force-device-scale-factor={size[1] / h:.5f}",
                 "--default-background-color=00000000", f"--window-size={max(w, 500)},{h + 200}",
                 "--virtual-time-budget=4000", f"--screenshot={shot}",
                 f"{self.page.as_uri()}?w={w}&h={h}&n={count}&i={index}&layer={layer}&device={device}&lang={lang}"],
                check=True, capture_output=True, timeout=120)
            broken = [x for x in run.stderr.decode(errors="replace").splitlines() if "Uncaught" in x]
            if broken:
                sys.exit(f"error: {self.page.name}: {broken[0].split('] ', 1)[-1]}")
            picture = Image.open(shot).convert("RGBA").crop((0, 0, round(w * size[1] / h), size[1]))
            return picture if picture.size == size else picture.resize(size, Image.LANCZOS)

    def layers(self, device, lang, size, count):
        """(back, front) for each of the [count] pictures."""
        jobs = [(i, layer) for i in range(count) for layer in ("back", "front")]
        with ThreadPoolExecutor(4) as pool:
            done = list(pool.map(lambda j: self.shoot(device, lang, size, count, *j), jobs))
        return [(done[2 * i].convert("RGB"), done[2 * i + 1]) for i in range(count)]
