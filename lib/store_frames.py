#!/usr/bin/env python3
"""Store pictures from raw screenshots: headline above, the device below it.

Called by `werkbank frames [device …]` in the root of a project; needs Pillow.
What to show stands in store/frames.json:

    {
      "background": ["#1F6B3A", "#123F22"],      top and bottom colour
      "headline": "#FFFFFF", "line": "#DDEFE2",
      "fonts": {"headline": "<path>", "line": "<path>"},   optional, relative to the
                                                 project; default Mona Sans from Horizont
      "devices": {
        "iphone": [
          {"raw": "01_tour.png", "name": "tour",
           "de": ["Rundtour auf Knopfdruck", "Ort wählen, Länge sagen, losgehen"],
           "en": ["Round trips in one tap", "Pick a place and a length, and go"]}
        ]
      }
    }

The raw pictures lie in store/raw/<device>/<de|en>/ and give the size: the
result is as large as the screenshot, upright or sideways. Devices are iphone,
ipad, mac, tv, android-phone and android-tablet. An entry may carry colours of
its own. The old pictures of a device are removed first, so the order in the
file is the order in the store.
"""

import glob
import json
import os
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

LANGS = {"de": "de-DE", "en": "en-US"}
# Device → where its pictures go and how the files start.
TARGETS = {
    "iphone": [("ios/screenshots/{loc}", "iphone69_")],
    "ipad": [("ios/screenshots/{loc}", "ipad13_")],
    "mac": [("macos/screenshots/{loc}", "mac_")],
    "tv": [("tvos/screenshots/{loc}", "tv_")],
    "android-phone": [("android/metadata/{loc}/images/phoneScreenshots", "")],
    "android-tablet": [("android/metadata/{loc}/images/sevenInchScreenshots", ""),
                       ("android/metadata/{loc}/images/tenInchScreenshots", "")],
}
# Bezel, corner radius and buttons, as shares of the shorter side.
BODY = {
    "iphone": (0.034, 0.165), "android-phone": (0.030, 0.10), "ipad": (0.040, 0.055),
    "android-tablet": (0.040, 0.045), "mac": (0.028, 0.034), "tv": (0.020, 0.012),
}


def rounded(size, radius):
    mask = Image.new("L", (size[0] * 2, size[1] * 2), 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, size[0] * 2 - 1, size[1] * 2 - 1), max(1, radius) * 2, fill=255)
    return mask.resize(size, Image.LANCZOS)


def device(shot, kind, width):
    """[shot] on the screen of a drawn device that is [width] wide."""
    short = width * min(1, shot.height / shot.width)
    bezel, corner = (round(short * x) for x in BODY[kind])
    rim = max(3, round(short * 0.007))
    screen = (width - 2 * bezel, round(shot.height * (width - 2 * bezel) / shot.width))
    height = screen[1] + 2 * bezel
    hand = kind in ("iphone", "android-phone", "ipad", "android-tablet")
    side = rim * 2 if hand else round(width * 0.07) if kind == "mac" else 0
    foot = round(width * {"mac": 0.035, "tv": 0.045}.get(kind, 0))
    out = Image.new("RGBA", (width + 2 * side, height + (side if hand else foot)))
    draw = ImageDraw.Draw(out)
    metal = (150, 154, 160)
    if hand and height > width:
        left = {"iphone": (0.16, 0.225, 0.29)}.get(kind, ())
        right = {"iphone": (0.24,), "ipad": (0.08,), "android-phone": (0.18, 0.27), "android-tablet": (0.10,)}[kind]
        for x, places in ((0, left), (width + side - 1, right)):
            for y in places:
                draw.rounded_rectangle((x, round(height * y), x + side * 2, round(height * (y + 0.05))),
                                       side // 2, fill=metal)
    if kind == "mac":
        draw.rounded_rectangle((0, height - rim, out.width - 1, height + foot - 1), foot // 2, fill=metal)
        draw.rectangle((0, height - rim, out.width - 1, height + foot // 3), fill=(196, 199, 204))
    if kind == "tv":
        for x in (0.18, 0.76):
            draw.polygon([(width * (x + 0.02), height), (width * (x + 0.04), height),
                          (width * (x + 0.06), height + foot - 1), (width * x, height + foot - 1)], fill=(110, 114, 120))
    for inset, colour in ((0, (128, 132, 138)), (rim // 3, (205, 208, 212)), (rim, (12, 13, 16))):
        box = (width - 2 * inset, height - 2 * inset)
        out.paste(Image.new("RGB", box, colour), (side + inset, inset), rounded(box, corner - inset))
    picture = shot.convert("RGB").resize(screen, Image.LANCZOS)
    out.paste(picture, (side + bezel, bezel), rounded(screen, corner - bezel))
    if kind == "iphone" and height > width:
        w, h = round(screen[0] * 0.29), round(screen[0] * 0.082)
        x, y = side + bezel + (screen[0] - w) // 2, bezel + round(screen[0] * 0.028)
        draw.rounded_rectangle((x, y, x + w, y + h), h // 2, fill=(0, 0, 0))
    return out


def fitting(path, text, size, width):
    """The largest font up to [size] in which [text] is no wider than [width]."""
    while size > 8 and ImageFont.truetype(str(path), size).getlength(text) > width:
        size -= 2
    return ImageFont.truetype(str(path), size)


def balanced(text, font, width):
    """One line if it fits, else two of about the same length."""
    words = text.split()
    if font.getlength(text) <= width or len(words) < 2:
        return [text]
    return min(([" ".join(words[:i]), " ".join(words[i:])] for i in range(1, len(words))),
               key=lambda lines: max(font.getlength(x) for x in lines))


def gradient(size, top, bottom):
    if top == bottom:
        return Image.new("RGB", size, top)
    mask = Image.linear_gradient("L").resize(size)
    return Image.composite(Image.new("RGB", size, bottom), Image.new("RGB", size, top), mask)


def compose(shot, kind, canvas, headline, line, fonts, ink, soft):
    """Headline, line and device on [canvas]; the device runs out at the bottom."""
    w, h = canvas.size
    upright = h > w
    draw = ImageDraw.Draw(canvas)
    big = ImageFont.truetype(str(fonts[0]), round(w * (0.095 if upright else 0.046)))
    lines = balanced(headline, big, w * 0.88)
    big = fitting(fonts[0], max(lines, key=big.getlength), big.size, w * 0.9)
    small = fitting(fonts[1], line, round(w * (0.043 if upright else 0.021)), w * 0.9)
    y = round(h * 0.045)
    for text in lines:
        draw.text((w / 2, y), text, font=big, fill=ink, anchor="ma")
        y += round(big.size * 1.12)
    y += round(big.size * 0.2)
    draw.text((w / 2, y), line, font=small, fill=soft, anchor="ma")
    y += round(small.size * 2.2)
    width = round(w * (0.84 if upright else {"mac": 0.76, "tv": 0.74}.get(kind, 0.78)))
    body = device(shot, kind, width)
    x = (w - body.width) // 2
    shadow = Image.new("L", canvas.size, 0)
    shadow.paste(body.getchannel("A").point(lambda a: a * 90 // 255), (x, y + round(h * 0.008)))
    canvas.paste((0, 0, 0), (0, 0), shadow.filter(ImageFilter.GaussianBlur(round(w * 0.014))))
    canvas.paste(body, (x, y), body)
    return canvas


def horizont_font(name):
    """Mona Sans from the newest Horizont package in the pub cache."""
    cache = os.environ.get("PUB_CACHE") or os.path.expanduser("~/.pub-cache")
    found = sorted(glob.glob(f"{cache}/git/horizont-*/flutter/fonts/{name}"), key=os.path.getmtime)
    if not found:
        raise SystemExit(f"error: {name} not found – name the fonts in store/frames.json")
    return Path(found[-1])


def main():
    store = Path("store")
    conf = json.loads((store / "frames.json").read_text(encoding="utf-8"))
    named = conf.get("fonts", {})
    fonts = [Path(named["headline"]) if "headline" in named else horizont_font("MonaSans-SemiBold.ttf"),
             Path(named["line"]) if "line" in named else horizont_font("MonaSans-Medium.ttf")]
    for kind in sys.argv[1:] or conf["devices"]:
        if kind not in TARGETS or kind not in conf["devices"]:
            raise SystemExit(f"error: store/frames.json has no pictures for {kind}")
        entries = conf["devices"][kind]
        for lang in (x for x in LANGS if x in entries[0]):
            # Everything is drawn before the first old picture goes.
            done = []
            for i, entry in enumerate(entries, 1):
                raw = store / "raw" / kind / lang / entry["raw"]
                if not raw.is_file():
                    raise SystemExit(f"error: {raw} missing")
                shot = Image.open(raw).convert("RGB")
                top, bottom = entry.get("background", conf["background"])
                done.append((f"{i:02d}_{entry['name']}.png", compose(
                    shot, kind, gradient(shot.size, top, bottom), *entry[lang], fonts,
                    entry.get("headline", conf["headline"]), entry.get("line", conf["line"]))))
            for folder, prefix in TARGETS[kind]:
                target = store / folder.format(loc=LANGS[lang])
                target.mkdir(parents=True, exist_ok=True)
                for old in target.glob(f"{prefix}*.png"):
                    old.unlink()
                for name, picture in done:
                    picture.save(target / f"{prefix}{name}", optimize=True)
                print(f"{target}/{prefix}* ({len(done)})")


if __name__ == "__main__":
    main()
