#!/usr/bin/env python3
"""Brings App Store Connect in line with store/ios/ of the repository.

Standard library plus the openssl command line (for the ES256 signature of
the API token), so no fastlane, Ruby or Apple client library is needed.
Called by `werkbank asc`.

    asc.py --bundle <id> --store store/ios --langs "de-DE en-US"
           [--build <number>] [--platform ios|macos|tvos|visionos]...
           [--group <name>]... [--wait <minutes>] [--dry-run]

What it reads (every file optional; a missing one leaves that field alone):

  metadata/<lang>/name.txt, subtitle.txt, privacy_url.txt          app info
  metadata/<lang>/description.txt, keywords.txt, promotional_text.txt,
                  support_url.txt, marketing_url.txt                the version being prepared
  metadata/review_information/first_name.txt, last_name.txt,
                  email_address.txt, phone_number.txt, notes.txt    contact for both reviews
  testflight/description_<lang>.txt                                 TestFlight: beta app description
  testflight/feedback_email.txt                                     TestFlight: feedback address
  testflight/whats_new_<lang>.txt                                   TestFlight: "What to test"
                                                                    (whats_new_<build>_<lang>.txt goes first)

With --build, that build gets its "What to test" on every platform it was uploaded
for (iOS, macOS, tvOS, visionOS), and with --group each is added to that TestFlight
group (repeatable). A missing group is created as internal. For an external group
the build is also submitted to Apple's beta review, once per build. --wait waits
up to that many minutes until Apple has processed the build. Apple needs a
different time for each platform, so an upload names its own with --platform
(repeatable): only those get text and groups, and one that does not show up in
time is an error. Without --platform it takes what is there and says what that
was. Version texts are written only when App Store Connect has a version in preparation.

--shots replaces the screenshots of the versions in preparation (every platform)
with those under store/<platform>/screenshots/<lang>/, sorted by file name. A set
that already matches stays, and so does one the repository has no pictures for.
The heroes go with them: store/hero/<lang>/header.png (3840×1646, product page) and
search.png (3840×2560, search results).
Nothing is submitted, and a version that waits for the review is left alone.

--pull goes the other way: it files the texts and screenshots of the version in
preparation under store/, only where there is no file yet, and names texts that
differ. Contact data for the review is never fetched.
"""

import argparse
import base64
import hashlib
import json
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

API = "https://api.appstoreconnect.apple.com/v1"
EDITABLE = {"PREPARE_FOR_SUBMISSION", "DEVELOPER_REJECTED", "REJECTED", "METADATA_REJECTED", "WAITING_FOR_REVIEW"}

# Fields per file name, by resource.
APP_INFO = {"name": "name", "subtitle": "subtitle", "privacy_url": "privacyPolicyUrl"}
VERSION = {
    "description": "description",
    "keywords": "keywords",
    "promotional_text": "promotionalText",
    "support_url": "supportUrl",
    "marketing_url": "marketingUrl",
}
REVIEW = {
    "first_name": "contactFirstName",
    "last_name": "contactLastName",
    "email_address": "contactEmail",
    "phone_number": "contactPhone",
    "notes": "notes",
}
# Plattformen, auf denen ein Build gleicher Nummer liegen kann, und ihr Name in der Ausgabe.
PLATFORMS = ["IOS", "MAC_OS", "TV_OS", "VISION_OS"]
PLATFORM_ARGS = {"ios": "IOS", "macos": "MAC_OS", "tvos": "TV_OS", "visionos": "VISION_OS"}
PLATFORM_NAMES = {"IOS": "iOS", "MAC_OS": "macOS", "TV_OS": "tvOS", "VISION_OS": "visionOS"}

LIMITS = {"name": 30, "subtitle": 30, "keywords": 100, "promotionalText": 170, "description": 4000, "whatsNew": 4000}


def b64(data):
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def der_to_raw(der):
    """openssl writes an ECDSA signature as DER; a JWT wants r and s, 32 bytes each."""
    def integer(at):
        assert der[at] == 0x02
        length = der[at + 1]
        value = der[at + 2:at + 2 + length]
        return value.lstrip(b"\0").rjust(32, b"\0"), at + 2 + length
    at = 2 if der[1] < 0x80 else 3
    r, at = integer(at)
    s, _ = integer(at)
    return r + s


def token(key_id, issuer, key_path):
    now = int(time.time())
    header = b64(json.dumps({"alg": "ES256", "kid": key_id, "typ": "JWT"}).encode())
    claims = b64(json.dumps({"iss": issuer, "iat": now, "exp": now + 1200, "aud": "appstoreconnect-v1"}).encode())
    signing = f"{header}.{claims}".encode()
    der = subprocess.run(["openssl", "dgst", "-sha256", "-sign", key_path], input=signing,
                         capture_output=True, check=True).stdout
    return f"{header}.{claims}.{b64(der_to_raw(der))}"


class Asc:
    # Apple's tokens live for 20 minutes, waiting for a build can take longer.
    TOKEN_AGE = 15 * 60

    def __init__(self, new_token, dry_run):
        self.new_token = new_token
        self.dry_run = dry_run
        self.renew()

    def renew(self):
        self.jwt = self.new_token()
        self.since = time.time()

    def open(self, method, url, data):
        """Right after an upload Apple now and then answers 401 to a valid token. Such a
        request was not carried out, so it goes out again with a fresh one, at most twice."""
        if time.time() - self.since > self.TOKEN_AGE:
            self.renew()
        for attempt in range(3):
            request = urllib.request.Request(url, data=data, method=method, headers={
                "Authorization": f"Bearer {self.jwt}", "Content-Type": "application/json"})
            try:
                with urllib.request.urlopen(request, timeout=60) as response:
                    return response.read()
            except urllib.error.HTTPError as e:
                if e.code != 401 or attempt == 2:
                    raise
            time.sleep(5 * (attempt + 1))
            self.renew()

    def call(self, method, path, body=None, query=None):
        url = path if path.startswith("http") else API + path
        if query:
            url += "?" + urllib.parse.urlencode(query)
        if self.dry_run and method != "GET":
            print(f"  would {method} {path}")
            return {"data": {"id": "dry-run", "attributes": {}}}
        data = json.dumps(body).encode() if body is not None else None
        try:
            text = self.open(method, url, data)
        except urllib.error.HTTPError as e:
            detail = e.read().decode(errors="replace")
            try:
                errors = json.loads(detail)["errors"]
                detail = "; ".join(f"{x.get('title')}: {x.get('detail')}" for x in errors)
            except (ValueError, KeyError):
                pass
            raise SystemExit(f"error: {method} {path}: HTTP {e.code} – {detail}")
        return json.loads(text) if text else {}

    def get(self, path, **query):
        return self.call("GET", path, query=query or None)["data"]


def read(folder, name):
    path = os.path.join(folder, name)
    if not os.path.isfile(path):
        return None
    with open(path, encoding="utf-8") as f:
        text = f.read().strip()
    if "ENTWURF" in text:
        raise SystemExit(f"error: {path} is still a draft (ENTWURF)")
    return text


def fields(folder, mapping):
    out = {}
    for name, attribute in mapping.items():
        value = read(folder, f"{name}.txt")
        if value is None:
            continue
        limit = LIMITS.get(attribute)
        if limit and len(value) > limit:
            raise SystemExit(f"error: {folder}/{name}.txt has {len(value)} characters, App Store Connect takes {limit}")
        out[attribute] = value
    return out


def sync_localized(asc, kind, parent_type, parent_id, relationship, existing, lang, values, label):
    """Creates or updates the localization of [lang]; prints what changed."""
    if not values:
        return
    current = next((x for x in existing if x["attributes"]["locale"] == lang), None)
    if current is None:
        asc.call("POST", f"/{kind}", {"data": {
            "type": kind, "attributes": {"locale": lang, **values},
            "relationships": {relationship: {"data": {"type": parent_type, "id": parent_id}}}}})
        print(f"  {label} {lang}: created ({', '.join(values)})")
        return
    changed = {k: v for k, v in values.items() if current["attributes"].get(k) != v}
    if not changed:
        print(f"  {label} {lang}: unchanged")
        return
    asc.call("PATCH", f"/{kind}/{current['id']}", {"data": {"type": kind, "id": current["id"], "attributes": changed}})
    print(f"  {label} {lang}: {', '.join(changed)}")


# Screenshot folders and file prefixes (STANDARD.md, store/), by display type.
SHOTS = {
    "APP_IPHONE_67": ("ios", "iphone69"), "APP_IPHONE_61": ("ios", "iphone63"),
    "APP_IPAD_PRO_3GEN_129": ("ios", "ipad13"), "APP_DESKTOP": ("macos", "mac"),
    "APP_APPLE_TV": ("tvos", "tv"), "APP_WATCH_ULTRA": ("watchos", "watch"),
}
PLATFORM_FOLDERS = {"IOS": "ios", "MAC_OS": "macos", "TV_OS": "tvos", "VISION_OS": "visionos"}


def shot_name(prefix, number, original):
    """iphone69_01_start.png from whatever the uploaded file was called."""
    stem = os.path.splitext(os.path.basename(original))[0].lower()
    stem = re.sub(r"^(iphone|ipad|mac|tv|watch)\d*[-_]+", "", stem)
    stem = re.sub(r"^\d+[-_]+", "", stem)
    stem = re.sub(r"[^a-z0-9]+", "_", stem).strip("_") or "bild"
    return f"{prefix}_{number:02d}_{stem}.png"


def png_size(path):
    with open(path, "rb") as f:
        head = f.read(24)
    return int.from_bytes(head[16:20], "big"), int.from_bytes(head[20:24], "big")


def local_shots(folder, prefix):
    """The pictures of one device in store order; more than ten Apple does not take."""
    if not os.path.isdir(folder):
        return []
    files = sorted(os.path.join(folder, f) for f in os.listdir(folder)
                   if f.startswith(prefix + "_") and f.endswith(".png"))
    if len(files) > 10:
        raise SystemExit(f"error: {folder} has {len(files)} pictures for {prefix}, App Store Connect takes 10")
    return files


def display_type(platform, prefix, files):
    if prefix == "watch":
        return "APP_WATCH_SERIES_10" if png_size(files[0]) in ((416, 496), (374, 446)) else "APP_WATCH_ULTRA"
    return next(k for k, (p, x) in SHOTS.items() if (p, x) == (platform, prefix))


def upload_shot(asc, set_id, path):
    with open(path, "rb") as f:
        data = f.read()
    made = asc.call("POST", "/appScreenshots", {"data": {
        "type": "appScreenshots", "attributes": {"fileName": os.path.basename(path), "fileSize": len(data)},
        "relationships": {"appScreenshotSet": {"data": {"type": "appScreenshotSets", "id": set_id}}}}})["data"]
    if asc.dry_run:
        return made["id"]
    for part in made["attributes"]["uploadOperations"]:
        request = urllib.request.Request(
            part["url"], data=data[part["offset"]:part["offset"] + part["length"]], method=part["method"],
            headers={h["name"]: h["value"] for h in part["requestHeaders"]})
        with urllib.request.urlopen(request, timeout=300):
            pass
    asc.call("PATCH", f"/appScreenshots/{made['id']}", {"data": {
        "type": "appScreenshots", "id": made["id"],
        "attributes": {"uploaded": True, "sourceFileChecksum": hashlib.md5(data).hexdigest()}}})
    return made["id"]


def wait_for_shots(asc, set_id, minutes=10):
    """Apple checks each picture after the upload; a refused one is an error."""
    end = time.time() + minutes * 60
    while True:
        shots = asc.get(f"/appScreenshotSets/{set_id}/appScreenshots")
        states = {x["attributes"]["fileName"]: x["attributes"].get("assetDeliveryState") or {} for x in shots}
        for name, state in states.items():
            if state.get("state") == "FAILED":
                raise SystemExit(f"error: App Store Connect refused {name}: {state.get('errors')}")
        if all(state.get("state") == "COMPLETE" for state in states.values()):
            return
        if time.time() > end:
            raise SystemExit("error: App Store Connect is still checking the pictures; look again later")
        time.sleep(5)


def push_shots(asc, app, root, langs):
    versions = [v for v in asc.get(f"/apps/{app['id']}/appStoreVersions")
                if v["attributes"]["appStoreState"] in EDITABLE - {"WAITING_FOR_REVIEW"}]
    if not versions:
        print("  screenshots: no version in preparation in App Store Connect, left alone")
    for version in versions:
        platform = PLATFORM_FOLDERS[version["attributes"]["platform"]]
        # The watch app has no version of its own: its pictures belong to the iPhone's.
        folders = [platform] + (["watchos"] if platform == "ios" else [])
        for loc in asc.get(f"/appStoreVersions/{version['id']}/appStoreVersionLocalizations"):
            lang = loc["attributes"]["locale"]
            if lang not in langs:
                continue
            sets = {x["attributes"]["screenshotDisplayType"]: x["id"]
                    for x in asc.get(f"/appStoreVersionLocalizations/{loc['id']}/appScreenshotSets")}
            for folder, prefix in ((p, x) for p, x in SHOTS.values() if p in folders):
                files = local_shots(os.path.join(root, folder, "screenshots", lang), prefix)
                if not files:
                    continue
                label = f"{version['attributes']['versionString']} {folder} {lang} {prefix}"
                kind = display_type(folder, prefix, files)
                old = asc.get(f"/appScreenshotSets/{sets[kind]}/appScreenshots") if kind in sets else []
                sums = [hashlib.md5(open(f, "rb").read()).hexdigest() for f in files]
                if [x["attributes"].get("sourceFileChecksum") for x in old] == sums:
                    print(f"  {label}: unchanged")
                    continue
                if kind not in sets:
                    sets[kind] = asc.call("POST", "/appScreenshotSets", {"data": {
                        "type": "appScreenshotSets", "attributes": {"screenshotDisplayType": kind},
                        "relationships": {"appStoreVersionLocalization": {
                            "data": {"type": "appStoreVersionLocalizations", "id": loc["id"]}}}}})["data"]["id"]
                for x in old:
                    asc.call("DELETE", f"/appScreenshots/{x['id']}")
                ids = [upload_shot(asc, sets[kind], f) for f in files]
                asc.call("PATCH", f"/appScreenshotSets/{sets[kind]}/relationships/appScreenshots",
                         {"data": [{"type": "appScreenshots", "id": x} for x in ids]})
                if not asc.dry_run:
                    wait_for_shots(asc, sets[kind])
                print(f"  {label}: {len(old)} replaced by {len(ids)}")


HEROES = {"header": ("PRODUCT_PAGE_HEADER_ASSET", (3840, 1646)),
          "search": ("APP_STORE_SEARCH_RESULTS_ASSET", (3840, 2560))}


def upload_library_image(asc, library, path, name):
    """Puts a picture into the asset library and waits until Apple has checked it."""
    with open(path, "rb") as f:
        data = f.read()
    made = asc.call("POST", "/appAssetLibraryImages", {"data": {
        "type": "appAssetLibraryImages",
        "attributes": {"fileName": os.path.basename(path), "fileSize": len(data),
                       "category": "CREATIVE_ASSETS", "referenceName": name},
        "relationships": {"assetLibrary": {"data": {"type": "appAssetLibraries", "id": library}}}}})["data"]
    if asc.dry_run:
        return made["id"]
    for part in made["attributes"]["uploadOperations"]:
        request = urllib.request.Request(
            part["url"], data=data[part["offset"]:part["offset"] + part["length"]], method=part["method"],
            headers={h["name"]: h["value"] for h in part["requestHeaders"]})
        with urllib.request.urlopen(request, timeout=300):
            pass
    asc.call("PATCH", f"/appAssetLibraryImages/{made['id']}", {"data": {
        "type": "appAssetLibraryImages", "id": made["id"], "attributes": {"uploaded": True}}})
    end = time.time() + 600
    while True:
        a = asc.call("GET", f"/appAssetLibraryImages/{made['id']}")["data"]["attributes"]
        if a["state"] == "FAILED":
            raise SystemExit(f"error: App Store Connect refused {path}: {a.get('stateDetails')}")
        if a["state"] not in ("AWAITING_UPLOAD", "UPLOAD_COMPLETE"):
            return made["id"]
        if time.time() > end:
            raise SystemExit("error: App Store Connect is still checking the picture; look again later")
        time.sleep(5)


def push_heroes(asc, app, root, langs):
    """store/hero/<lang>/header.png and search.png: the wide picture on the product
    page and the one in the search results, for every version in preparation."""
    found = {(lang, k): os.path.join(root, "hero", lang, k + ".png") for lang in langs for k in HEROES}
    # A platform may bring its own pictures: store/hero/macos/<lang>/header.png
    own = {(p, lang, k): os.path.join(root, "hero", p.lower().replace("_", ""), lang, k + ".png")
           for p in ("MAC_OS", "TV_OS", "VISION_OS") for lang in langs for k in HEROES}
    found = {k: v for k, v in found.items() if os.path.isfile(v)}
    own = {k: v for k, v in own.items() if os.path.isfile(v)}
    if not found:
        return
    for (*_, surface), path in [*found.items(), *own.items()]:
        if png_size(path) != HEROES[surface][1]:
            raise SystemExit(f"error: {path} is {png_size(path)}, App Store Connect wants {HEROES[surface][1]}")
    library, uploaded = asc.call("GET", f"/apps/{app['id']}/assetLibrary")["data"]["id"], {}
    known = {x["attributes"]["referenceName"]: x["id"] for x in asc.get(f"/appAssetLibraries/{library}/images")
             if x["attributes"]["state"] not in ("FAILED", "AWAITING_UPLOAD", "REJECTED", "ARCHIVED")}
    for version in asc.get(f"/apps/{app['id']}/appStoreVersions"):
        if version["attributes"]["appStoreState"] not in EDITABLE - {"WAITING_FOR_REVIEW"}:
            continue
        for loc in asc.get(f"/appStoreVersions/{version['id']}/appStoreVersionLocalizations"):
            lang = loc["attributes"]["locale"]
            if not any(k[0] == lang for k in found):
                continue
            answer = asc.call("GET", f"/appStoreVersionLocalizations/{loc['id']}/placements?include=image&limit=200")
            names = {x["id"]: x["attributes"].get("referenceName") for x in answer.get("included", [])}
            for surface, (kind, _) in HEROES.items():
                path = own.get((version["attributes"]["platform"], lang, surface)) or found.get((lang, surface))
                if not path:
                    continue
                name = f"{surface} {lang} {hashlib.md5(open(path, 'rb').read()).hexdigest()[:10]}"
                label = f"{version['attributes']['versionString']} {version['attributes']['platform']} {lang} {surface}"
                old = [x for x in answer["data"] if x["attributes"]["placementType"] == kind]
                image = lambda x: ((x["relationships"].get("image") or {}).get("data") or {}).get("id")
                if any(names.get(image(x)) == name for x in old):
                    print(f"  {label}: unchanged")
                    continue
                if name not in known:
                    known[name] = upload_library_image(asc, library, path, name)
                for x in old:
                    asc.call("DELETE", f"/appAssetLibraryPlacements/{x['id']}")
                asc.call("POST", "/appAssetLibraryPlacements", {"data": {
                    "type": "appAssetLibraryPlacements",
                    "attributes": {"placementType": kind, "placementGroup": "DEFAULT_PROFILE"},
                    "relationships": {
                        "image": {"data": {"type": "appAssetLibraryImages", "id": known[name]}},
                        "appStoreVersionLocalization": {"data": {"type": "appStoreVersionLocalizations", "id": loc["id"]}}}}})
                print(f"  {label}: set")


def pull(asc, app, root):
    """Files the store entry under [root]; existing files stay as they are."""
    def put(path, text):
        if not text:
            return
        full = os.path.join(root, path)
        if os.path.isfile(full):
            with open(full, encoding="utf-8") as f:
                if f.read().strip() != text.strip():
                    print(f"  differs: {path}")
            return
        if not asc.dry_run:
            os.makedirs(os.path.dirname(full), exist_ok=True)
            with open(full, "w", encoding="utf-8") as f:
                f.write(text.strip() + "\n")
        print(f"  new: {path}")

    infos = asc.get(f"/apps/{app['id']}/appInfos")
    info = next((i for i in infos if i["attributes"].get("appStoreState") in EDITABLE), infos[0])
    for loc in asc.get(f"/appInfos/{info['id']}/appInfoLocalizations"):
        for name, attribute in APP_INFO.items():
            put(f"ios/metadata/{loc['attributes']['locale']}/{name}.txt", loc["attributes"].get(attribute))
    for loc in asc.get(f"/apps/{app['id']}/betaAppLocalizations"):
        put(f"ios/testflight/description_{loc['attributes']['locale']}.txt", loc["attributes"].get("description"))

    versions = [v for v in asc.get(f"/apps/{app['id']}/appStoreVersions") if v["attributes"]["appStoreState"] in EDITABLE]
    versions.sort(key=lambda v: v["attributes"]["platform"] != "IOS")  # iOS first: the others only add what differs
    first = {}
    for version in versions:
        folder = PLATFORM_FOLDERS[version["attributes"]["platform"]]
        for loc in asc.get(f"/appStoreVersions/{version['id']}/appStoreVersionLocalizations"):
            lang = loc["attributes"]["locale"]
            for name, attribute in VERSION.items():
                text = loc["attributes"].get(attribute)
                if first.setdefault((lang, name), text) == text:
                    put(f"ios/metadata/{lang}/{name}.txt", text)
                else:
                    put(f"{folder}/metadata/{lang}/{name}.txt", text)
            for group in asc.get(f"/appStoreVersionLocalizations/{loc['id']}/appScreenshotSets"):
                kind = group["attributes"]["screenshotDisplayType"]
                target, prefix = SHOTS.get(kind, (folder, kind.lower()))
                out = os.path.join(root, target, "screenshots", lang)
                have = [f for f in os.listdir(out) if f.startswith(prefix)] if os.path.isdir(out) else []
                shots = asc.get(f"/appScreenshotSets/{group['id']}/appScreenshots")
                if have:
                    if len(have) != len(shots):
                        print(f"  differs: {target}/screenshots/{lang}/{prefix}_*: {len(have)} files, {len(shots)} in App Store Connect")
                    continue
                for number, shot in enumerate(shots, 1):
                    image = shot["attributes"].get("imageAsset")
                    if not image:
                        print(f"  not processed yet: {shot['attributes'].get('fileName')}")
                        continue
                    name = shot_name(prefix, number, shot["attributes"].get("fileName") or "")
                    print(f"  new: {target}/screenshots/{lang}/{name}")
                    if asc.dry_run:
                        continue
                    url = image["templateUrl"]
                    for key, value in (("{w}", image["width"]), ("{h}", image["height"]), ("{c}", "bb"), ("{f}", "png")):
                        url = url.replace(key, str(value))
                    with urllib.request.urlopen(url, timeout=60) as response:
                        data = response.read()
                    os.makedirs(out, exist_ok=True)
                    with open(os.path.join(out, name), "wb") as f:
                        f.write(data)


def platform_list(builds):
    return ", ".join(PLATFORM_NAMES.get(b["_platform"], b["_platform"]) for b in builds)


def wait_for_builds(find_builds, number, platforms, wait, need_valid):
    """The builds with this number, once Apple has processed them.

    platforms: the ones that have to be there; empty: whatever there is. One platform
    being done says nothing about the others, even when they were uploaded together."""
    deadline = time.time() + wait * 60
    while True:
        builds = find_builds()
        there = {b["_platform"] for b in builds}
        missing = [PLATFORM_NAMES[x] for x in platforms if x not in there]
        pending = [b for b in builds if b["attributes"].get("processingState") == "PROCESSING"]
        if builds and not missing and not pending:
            break
        if time.time() >= deadline:
            if missing or not builds:
                what = f"build {number}" + (f" for {', '.join(missing)}" if missing else "")
                raise SystemExit(f"error: {what} is not in App Store Connect (yet) – upload it, or wait until Apple has processed it")
            if need_valid:
                raise SystemExit(f"error: build {number} for {platform_list(pending)} is still processing – try again with --wait")
            break
        state = ([f"{', '.join(missing)} not there yet"] if missing else []) + ([f"{platform_list(pending)} processing"] if pending else [])
        print(f"  build {number}: {', '.join(state) or 'not there yet'}, waiting …", flush=True)
        time.sleep(30)
    bad = [b for b in builds if b["attributes"].get("processingState") not in ("VALID", "PROCESSING")]
    if bad:
        raise SystemExit(f"error: build {number} for {platform_list(bad)} is {bad[0]['attributes'].get('processingState')} in App Store Connect")
    return builds


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--bundle", required=True)
    p.add_argument("--store", required=True)
    p.add_argument("--langs", default="de-DE en-US")
    p.add_argument("--build")
    p.add_argument("--platform", action="append", default=[], choices=sorted(PLATFORM_ARGS),
                   help="only this platform of the build, and wait for it (repeatable)")
    p.add_argument("--group", action="append", default=[])
    p.add_argument("--wait", type=float, default=0, help="minutes to wait until the build is processed")
    p.add_argument("--dry-run", action="store_true")
    p.add_argument("--shots", action="store_true", help="replace the screenshots of the versions in preparation")
    p.add_argument("--pull", action="store_true", help="file the store entry under store/ instead")
    a = p.parse_args()

    key_id, issuer = os.environ.get("ASC_KEY_ID"), os.environ.get("ASC_ISSUER_ID")
    key = os.environ.get("ASC_KEY_PATH") or os.path.expanduser(f"~/.appstoreconnect/private_keys/AuthKey_{key_id}.p8")
    if not key_id or not issuer or not os.path.isfile(key):
        raise SystemExit("error: ASC_KEY_ID, ASC_ISSUER_ID and the key file are needed (STANDARD.md, Schlüssel)")
    asc = Asc(lambda: token(key_id, issuer, key), a.dry_run)
    langs = a.langs.split()
    meta = os.path.join(a.store, "metadata")
    tf = os.path.join(a.store, "testflight")

    apps = asc.get("/apps", **{"filter[bundleId]": a.bundle})
    if not apps:
        raise SystemExit(f"error: no app with bundle id {a.bundle} in App Store Connect – create it there first")
    app = apps[0]
    print(f"{app['attributes']['name']} ({a.bundle})")
    if a.shots:
        push_shots(asc, app, os.path.dirname(a.store.rstrip("/")), langs)
        push_heroes(asc, app, os.path.dirname(a.store.rstrip("/")), langs)
        return
    if a.pull:
        pull(asc, app, os.path.dirname(a.store.rstrip("/")))
        return

    # App info: the one that can still be edited.
    infos = asc.get(f"/apps/{app['id']}/appInfos")
    info = next((i for i in infos if i["attributes"].get("appStoreState") in EDITABLE | {"PREPARE_FOR_SUBMISSION"}), infos[0])
    existing = asc.get(f"/appInfos/{info['id']}/appInfoLocalizations")
    for lang in langs:
        sync_localized(asc, "appInfoLocalizations", "appInfos", info["id"], "appInfo", existing, lang,
                       fields(os.path.join(meta, lang), APP_INFO), "app info")

    # Version texts: only while a version is being prepared.
    versions = asc.get(f"/apps/{app['id']}/appStoreVersions", **{"filter[platform]": "IOS"})
    version = next((v for v in versions if v["attributes"]["appStoreState"] in EDITABLE), None)
    if version is None:
        print("  version texts: no version in preparation in App Store Connect, left alone")
    else:
        existing = asc.get(f"/appStoreVersions/{version['id']}/appStoreVersionLocalizations")
        for lang in langs:
            sync_localized(asc, "appStoreVersionLocalizations", "appStoreVersions", version["id"], "appStoreVersion",
                           existing, lang, fields(os.path.join(meta, lang), VERSION),
                           f"version {version['attributes']['versionString']}")

    # Review contact, for TestFlight's beta review (and the store review once there is a version).
    review = fields(os.path.join(meta, "review_information"), REVIEW)
    if review:
        detail = asc.call("GET", f"/apps/{app['id']}/betaAppReviewDetail")["data"]
        changed = {k: v for k, v in review.items() if detail["attributes"].get(k) != v}
        if changed:
            asc.call("PATCH", f"/betaAppReviewDetails/{detail['id']}",
                     {"data": {"type": "betaAppReviewDetails", "id": detail["id"], "attributes": changed}})
        print(f"  beta review contact: {', '.join(changed) or 'unchanged'}")

    # TestFlight: description and feedback address per language.
    existing = asc.get(f"/apps/{app['id']}/betaAppLocalizations")
    feedback = read(tf, "feedback_email.txt")
    for lang in langs:
        values = {}
        description = read(tf, f"description_{lang}.txt")
        if description is not None:
            values["description"] = description
        if feedback is not None:
            values["feedbackEmail"] = feedback
        sync_localized(asc, "betaAppLocalizations", "apps", app["id"], "app", existing, lang, values, "TestFlight")

    if not a.build:
        if a.platform:
            raise SystemExit("error: --platform needs a build number")
        return
    wanted = [PLATFORM_ARGS[x] for x in dict.fromkeys(a.platform)]
    # Ein Build gleicher Nummer je Plattform (iOS, Mac, Apple TV, Vision): jeder bekommt den Text und die Gruppe.
    # Die Abfrage läuft je Plattform, weil App Store Connect ohne Plattform-Filter nicht immer alle liefert.
    def find_builds():
        found = []
        for platform in wanted or PLATFORMS:
            for b in asc.get("/builds", **{
                    "filter[app]": app["id"], "filter[version]": a.build,
                    "filter[preReleaseVersion.platform]": platform, "limit": "1"}):
                found.append({**b, "_platform": platform})
        return found

    # Nach dem Upload braucht Apple einige Minuten: erst dann gibt es den Build, und erst gültige Builds
    # lassen sich Gruppen zuweisen.
    builds = wait_for_builds(find_builds, a.build, wanted, a.wait, bool(a.group))
    texts = {}
    for lang in langs:
        # Counted build numbers: the file carries none (STANDARD.md, Version).
        text = read(tf, f"whats_new_{a.build}_{lang}.txt") or read(tf, f"whats_new_{lang}.txt")
        if text is not None and len(text) > LIMITS["whatsNew"]:
            raise SystemExit(f"error: the TestFlight text ({lang}) has {len(text)} characters, TestFlight takes 4000")
        texts[lang] = text
    groups = []
    if a.group:
        existing_groups = asc.get(f"/apps/{app['id']}/betaGroups")
        for name in a.group:
            # An internal and an external group may share a name: the build goes to both.
            named = [g for g in existing_groups if g["attributes"]["name"] == name]
            if not named:
                group = asc.call("POST", "/betaGroups", {"data": {
                    "type": "betaGroups", "attributes": {"name": name, "isInternalGroup": True},
                    "relationships": {"app": {"data": {"type": "apps", "id": app["id"]}}}}})["data"]
                print(f"  group {name}: created (internal)")
                named = [group]
            groups.extend(named)
    for build in builds:
        platform = PLATFORM_NAMES.get(build["_platform"], build["_platform"])
        label = f"build {a.build} {platform}"
        existing = asc.get(f"/builds/{build['id']}/betaBuildLocalizations")
        for lang in langs:
            text = texts[lang]
            sync_localized(asc, "betaBuildLocalizations", "builds", build["id"], "build", existing, lang,
                           {"whatsNew": text} if text else {}, label)
        external = False
        for group in groups:
            name = group["attributes"]["name"]
            if group["attributes"].get("isInternalGroup") is False:
                external = True
            if group["attributes"].get("hasAccessToAllBuilds"):
                print(f"  group {name}: gets every build already")
            else:
                # Vom Build aus zuweisen: Der Weg über die Gruppe (/betaGroups/…/relationships/builds)
                # antwortet bei externen Gruppen mit 404, obwohl der Build gültig ist (Bahnbaron, 17.12.2026).
                asc.call("POST", f"/builds/{build['id']}/relationships/betaGroups",
                         {"data": [{"type": "betaGroups", "id": group["id"]}]})
                print(f"  group {name}: {label} added")
        if external:
            submit_beta_review(asc, build, label)
    rest = "" if wanted else ", all there was – --platform waits for a certain one"
    print(f"  build {a.build} done for {platform_list(builds)}{rest}")


def submit_beta_review(asc, build, label):
    """Externe Tester sehen einen Build erst nach Apples Beta-Review: einmal je Build einreichen."""
    if asc.dry_run and build["id"] == "dry-run":
        return
    detail = asc.call("GET", f"/builds/{build['id']}/buildBetaDetail")["data"]
    state = detail["attributes"].get("externalBuildState")
    if state != "READY_FOR_BETA_SUBMISSION":
        print(f"  beta review {label}: {state or 'unknown'}")
        return
    asc.call("POST", "/betaAppReviewSubmissions", {"data": {
        "type": "betaAppReviewSubmissions",
        "relationships": {"build": {"data": {"type": "builds", "id": build["id"]}}}}})
    print(f"  beta review {label}: submitted")

if __name__ == "__main__":
    try:
        main()
    except subprocess.CalledProcessError as e:
        sys.exit(f"error: openssl could not sign the token ({e.stderr.decode(errors='replace').strip()})")
