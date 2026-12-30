#!/usr/bin/env python3
"""Store pictures from raw screenshots: headline above, the device below it.

Called by `werkbank frames [device …]` in the root of a project; needs Pillow.
What to show stands in store/frames.json:

    {
      "background": ["#1F6B3A", "#123F22"],      top and bottom colour
      "headline": "#FFFFFF", "line": "#DDEFE2",
      "fonts": {"headline": "<path>", "line": "<path>"},   optional: a file of
                                                 Horizont or a path in the project; default Mona Sans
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

With store/hero/strip.html the pictures stand in one scene instead of on a
colour (lib/store_strip.py): it runs behind the devices and partly in front of
them. "size" gives other result sizes per device: {"android-tablet":
[[1200, 1920], [1600, 2560]]}, one per folder; "width" the share of a device;
"folder" another raw folder: {"ipad": "{lang}-land"}; "trim" cuts pixels off all
edges of the raw picture. "feature": {"de": ["Name", "What it does"]} draws the
Google Play banner from the same scene (device=feature) and store/graphics/link-<lang>.jpg,
the 1200 x 630 picture for og:image of the product's page.
"""

import glob
import json
import os
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

from store_strip import Strip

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


def words(size, headline, line, fonts):
    """The lines of text as (text, font, y) and where the device may start."""
    w, h = size
    upright = h > w
    big = ImageFont.truetype(str(fonts[0]), round(w * (0.095 if upright else 0.046)))
    lines = balanced(headline, big, w * 0.88)
    big = fitting(fonts[0], max(lines, key=big.getlength), big.size, w * 0.9)
    small = fitting(fonts[1], line, round(w * (0.043 if upright else 0.021)), w * 0.9)
    y, out = round(h * 0.045), []
    for text in lines:
        out.append((text, big, y))
        y += round(big.size * 1.12)
    y += round(big.size * 0.2)
    out.append((line, small, y))
    return out, y + round(small.size * 2.2)


def compose(shot, kind, canvas, text, top, ink, soft, share, front=None):
    """Text and device on [canvas]; a device that is too tall runs out at the bottom."""
    w, h = canvas.size
    draw = ImageDraw.Draw(canvas)
    for i, (words_, font, y) in enumerate(text):
        draw.text((w / 2, y), words_, font=font, fill=soft if i == len(text) - 1 else ink, anchor="ma")
    body = device(shot, kind, round(w * share))
    x = (w - body.width) // 2
    if front:  # a small device does not hang below the text but stands in the scene
        top += max(0, round(h * 0.93) - top - body.height) // 2
    shadow = Image.new("L", canvas.size, 0)
    shadow.paste(body.getchannel("A").point(lambda a: a * 90 // 255), (x, top + round(h * 0.008)))
    canvas.paste((0, 0, 0), (0, 0), shadow.filter(ImageFilter.GaussianBlur(round(w * 0.014))))
    canvas.paste(body, (x, top), body)
    if front:
        canvas.paste(front, (0, 0), front)
    return canvas


def share_of(conf, kind, size, scene):
    """How wide the device is; in a scene there is room around it."""
    if kind in conf.get("width", {}):
        return conf["width"][kind]
    if size[1] > size[0]:
        # In a scene the whole device is in the picture, whatever its height.
        return {"iphone": 0.70, "android-phone": 0.56}.get(kind, 0.64) if scene else 0.84
    return (0.66 if scene else 0.78) if kind in ("ipad", "android-tablet") else 0.64 if scene else 0.76 if kind == "mac" else 0.74


def horizont_font(name):
    """Mona Sans from the newest Horizont package in the pub cache."""
    cache = os.environ.get("PUB_CACHE") or os.path.expanduser("~/.pub-cache")
    found = sorted(glob.glob(f"{cache}/git/horizont-*/flutter/fonts/{name}"), key=os.path.getmtime)
    if not found:
        raise SystemExit(f"error: {name} not found – name the fonts in store/frames.json")
    return Path(found[-1])


def banner(strip, lang, name, line, fonts, conf, size):
    """Name and line above the scene: the picture above the listing in Google
    Play, and the one messengers show for a link to the product's page."""
    w, h = size
    k = h / 500
    canvas, front = strip.layers("feature", lang, size, 1)[0]
    canvas.paste(front, (0, 0), front)
    draw = ImageDraw.Draw(canvas)
    big = fitting(fonts[0], name, round(84 * k), round(w * 0.84))
    draw.text((w / 2, 48 * k), name, font=big, fill=conf["headline"], anchor="ma")
    small = fitting(fonts[1], line, round(34 * k), round(w * 0.84))
    draw.text((w / 2, 62 * k + big.size * 1.12), line, font=small, fill=conf["line"], anchor="ma")
    return canvas


def banners(strip, fonts, conf, store):
    play = (store / "android").is_dir()
    for lang, text in conf["feature"].items():
        pictures = [(store / "graphics" / f"link-{lang}.jpg", (1200, 630))]
        if play:
            pictures.append((store / "android" / "metadata" / LANGS[lang] / "images" / "featureGraphic.png", (1024, 500)))
        for out, size in pictures:
            out.parent.mkdir(parents=True, exist_ok=True)
            banner(strip, lang, *text, fonts, conf, size).save(out, optimize=True, quality=88)
            print(out)


def main():
    store = Path("store")
    conf = json.loads((store / "frames.json").read_text(encoding="utf-8"))
    named = conf.get("fonts", {})
    # A bare file name is a font of Horizont, anything else a path in the project.
    fonts = [Path(name) if "/" in name else horizont_font(name) for name in
             (named.get("headline", "MonaSans-SemiBold.ttf"), named.get("line", "MonaSans-Medium.ttf"))]
    page = store / "hero" / "strip.html"
    strip = Strip(page) if page.is_file() else None
    if strip and "feature" in conf and not sys.argv[1:]:
        banners(strip, fonts, conf, store)
    for kind in sys.argv[1:] or conf["devices"]:
        if kind not in TARGETS or kind not in conf["devices"]:
            raise SystemExit(f"error: store/frames.json has no pictures for {kind}")
        entries = conf["devices"][kind]
        sizes = conf.get("size", {}).get(kind)
        for lang in (x for x in LANGS if x in entries[0]):
            shots = []
            for entry in entries:
                raw = store / "raw" / kind / conf.get("folder", {}).get(kind, "{lang}").format(lang=lang) / entry["raw"]
                if not raw.is_file():
                    raise SystemExit(f"error: {raw} missing")
                shot, trim = Image.open(raw).convert("RGB"), conf.get("trim", 0)
                shots.append(shot.crop((trim, trim, shot.width - trim, shot.height - trim)))
            drawn = {}
            for n, (folder, prefix) in enumerate(TARGETS[kind]):
                size = tuple(sizes[n]) if sizes else shots[0].size
                # Everything is drawn before the first old picture goes.
                if size not in drawn:
                    scene = strip.layers(kind, lang, size, len(entries)) if strip else None
                    text = [words(size, *entry[lang], fonts) for entry in entries]
                    drawn[size] = []
                    for i, entry in enumerate(entries):
                        back, front = scene[i] if scene else (gradient(size, *entry.get("background", conf["background"])), None)
                        # In a scene all devices stand at the same height.
                        top = max(t for _, t in text) if scene else text[i][1]
                        drawn[size].append((f"{i + 1:02d}_{entry['name']}.png", compose(
                            shots[i], kind, back, text[i][0], top, entry.get("headline", conf["headline"]),
                            entry.get("line", conf["line"]), share_of(conf, kind, size, scene), front)))
                target = store / folder.format(loc=LANGS[lang])
                target.mkdir(parents=True, exist_ok=True)
                for old in target.glob(f"{prefix}*.png"):
                    old.unlink()
                for name, picture in drawn[size]:
                    picture.save(target / f"{prefix}{name}", optimize=True)
                print(f"{target}/{prefix}* ({len(drawn[size])})")


if __name__ == "__main__":
    main()
