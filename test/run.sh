#!/usr/bin/env bash
# Tests of the werkbank CLI in throwaway repositories (no Flutter needed).
# shellcheck disable=SC2016 # check() evaluates its command in the test repo
set -euo pipefail
wb="$(cd "$(dirname "$0")/.." && pwd)/bin/werkbank"
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
fails=0
# Tests must not touch the clipboard of whoever runs them.
export WB_NO_CLIPBOARD=1
ok() { printf 'ok   %s\n' "$1"; }
bad() { printf 'FAIL %s\n' "$1"; fails=$((fails + 1)); }
# check <name> <command…>: passes if the command succeeds.
check() { if (cd "$repo" && eval "${*:2}") >/dev/null 2>&1; then ok "$1"; else bad "$1"; fi; }
expect_ok() { if (cd "$repo" && "$wb" "${@:2}" >/dev/null 2>"$tmp/err"); then ok "$1"; else bad "$1"; cat "$tmp/err"; fi; }
expect_fail() { if (cd "$repo" && "$wb" "${@:2}" >/dev/null 2>&1); then bad "$1"; else ok "$1"; fi; }
add() { mkdir -p "$repo/$(dirname "$1")" && echo x >"$repo/$1" && git -C "$repo" add "$1"; }

repo="$tmp/app"
mkdir -p "$repo"
git -C "$repo" init -q
printf 'name: demo_app\nversion: 1.2.3+45\n' >"$repo/pubspec.yaml"
git -C "$repo" add pubspec.yaml
add lib/main.dart
add assets/icon.png
add docs/images/start/a.png
add test/goldens/x.png
add test/ui/goldens/y.png
add store/ios/screenshots/de-DE/iphone69_01_start.png

expect_ok "layout: standard repository" layout
check "version" '[ "$("$wb" version)" = "1.2.3+45" ]'
check "version name" '[ "$("$wb" version name)" = "1.2.3" ]'
check "version build" '[ "$("$wb" version build)" = "45" ]'
# Without +build the commits are counted; the texts then carry no number.
cnt="$tmp/count"
git init -q -b main "$cnt"
printf 'name: count_app\nversion: 2.1.0\n' >"$cnt/pubspec.yaml"
git -C "$cnt" add -A
for i in 1 2 3; do git -C "$cnt" -c user.name=t -c user.email=t@e commit -q --allow-empty -m "c$i"; done
cw() { (cd "$cnt" && "$wb" "$@"); }
check "version: counts the commits without +build" '[ "$(cw version)" = 2.1.0+3 ] && [ "$(cw version build)" = 3 ] && [ "$(cw version name)" = 2.1.0 ]'
check "version: WB_BUILD overrides the count" '[ "$(WB_BUILD=9 cw version)" = 2.1.0+9 ] && ! WB_BUILD=x cw version'
check "version: a shallow clone is refused, the name still works" \
  'git clone -q --depth 1 "file://$cnt" "$tmp/shallow" && cd "$tmp/shallow" && ! "$wb" version && [ "$("$wb" version name)" = 2.1.0 ]'
check "build args: only where commits are counted" \
  '. "$(dirname "$wb")/../lib/common.sh"; [ -z "$(wb_build_args)" ] && cd "$cnt" && [ "$(wb_build_args)" = --build-number=3 ]'
check "notes: files without a number, from the draft to complete" \
  'cw notes --draft; cd "$cnt" && [ -f store/android/play-notes.txt ] && grep -q ENTWURF store/ios/testflight/whats_new_de-DE.txt && ! cw notes &&
   for l in de-DE en-US; do echo Neu. >"store/ios/testflight/whats_new_$l.txt"; done &&
   printf "<de-DE>\nNeu.\n</de-DE>\n<en-US>\nNew.\n</en-US>\n" >store/android/play-notes.txt && cw notes'
git -C "$cnt" add -A
git -C "$cnt" -c user.name=t -c user.email=t@e commit -q -m texts
git -C "$cnt" -c user.name=t -c user.email=t@e tag -a v2.1.0+4 -m v
check "notes: text of the last tag is named, --draft starts a new one" \
  'cw notes 2>"$tmp/err" && grep -q "still the text of v2.1.0+4" "$tmp/err" && ! cw notes --draft; grep -q ENTWURF "$cnt/store/ios/testflight/whats_new_de-DE.txt"'
nat="$tmp/native"
git init -q -b main "$nat"
printf 'name: Nat\nsettings:\n  MARKETING_VERSION: "1.2"\n  CURRENT_PROJECT_VERSION: "0"\n' >"$nat/project.yml"
git -C "$nat" add -A
git -C "$nat" -c user.name=t -c user.email=t@e commit -q -m one
check "version: native app, build 0 counts the commits" '[ "$(cd "$nat" && "$wb" version)" = 1.2+1 ]'
check "version: native app keeps a number of its own" 'cd "$nat" && sed -i.bak "s/\"0\"/\"7\"/" project.yml && [ "$("$wb" version)" = 1.2+7 ]; git checkout -q project.yml; rm project.yml.bak'
mkdir -p "$tmp/natbin"
printf '#!/usr/bin/env bash\nmkdir -p Nat.xcodeproj\n' >"$tmp/natbin/xcodegen"
cat >"$tmp/natbin/xcodebuild" <<'FAKE'
#!/usr/bin/env bash
for a in "$@"; do
  case "$a" in CURRENT_PROJECT_VERSION=*) n=${a#*=} ;; esac
  [ "${prev:-}" = -archivePath ] && out=$a
  prev=$a
done
mkdir -p "$out"
python3 -c 'import plistlib, sys; plistlib.dump({"ApplicationProperties": {"CFBundleVersion": sys.argv[2]}}, open(sys.argv[1], "wb"))' "$out/Info.plist" "${FAKE_BUILD:-$n}"
FAKE
chmod +x "$tmp/natbin/"*
check "bump: patch and minor, native and pubspec" \
  'cd "$nat" && "$wb" bump patch && [ "$("$wb" version name)" = 1.2.1 ] && "$wb" bump minor && [ "$("$wb" version name)" = 1.3.0 ] && git checkout -q project.yml && cd "$cnt" && "$wb" bump minor && [ "$("$wb" version name)" = 2.2.0 ]; r=$?; git -C "$cnt" checkout -q pubspec.yaml; [ $r = 0 ]'
check "version guard: a delivered version only from its own commit" \
  'cd "$cnt" && . "$(dirname "$wb")/../lib/common.sh" && wb_load_conf && git tag delivered/2.1.0 HEAD~1 && ! (wb_version_guard) && (WB_SAME_VERSION=1 wb_version_guard) && git tag -f delivered/2.1.0 HEAD && (wb_version_guard); r=$?; git tag -d delivered/2.1.0; [ $r = 0 ]'
printf '#!/usr/bin/env bash\n[ "$2" = view ] || echo "$*" >>"%s/gh.log"\n' "$tmp" >"$tmp/natbin/gh"
chmod +x "$tmp/natbin/gh"
check "reports: the version goes to the reports a commit names; the store closes them" \
  'cd "$nat" && git -c user.name=t -c user.email=t@e commit -q --allow-empty -m "Fix feedback#12, other/feedback#3, backfeedback#4 and #5" && . "$(dirname "$wb")/../lib/common.sh" && (PATH="$tmp/natbin:$PATH"; WB_FEEDBACK_REPO=o/feedback; wb_tell_reports testflight 1.3.0 HEAD "" && wb_tell_reports store 1.3.0 HEAD "") && [ "$(paste -sd"|" "$tmp/gh.log")" = "issue comment 12 -R o/feedback --body /testflight 1.3.0|issue comment 12 -R o/feedback --body /store 1.3.0|issue close 12 -R o/feedback --reason completed" ]; r=$?; git reset -q --hard HEAD~1; [ $r = 0 ]'
check "reports: told on TestFlight even when Play had the version first" \
  'cd "$nat" && rm -f "$tmp/gh.log" && git -c user.name=t -c user.email=t@e commit -q --allow-empty -m "Fix feedback#7" && . "$(dirname "$wb")/../lib/common.sh" && v=$("$wb" version name) && git tag "delivered/$v" && (PATH="$tmp/natbin:$PATH"; WB_FEEDBACK_REPO=o/feedback; wb_mark_delivered testflight) && grep -q "comment 7 .*testflight $v" "$tmp/gh.log"; r=$?; git tag -d "delivered/$v"; git reset -q --hard HEAD~1; [ $r = 0 ]'
mkdir -p "$tmp/media/streuwerk/media" && printf 'media:\n  - id: a\n    path: gone.png\n    kind: screenshot\n' >"$tmp/media/streuwerk/media/media.yaml"
check "media: a picture that is gone fails" \
  '! (cd "$tmp/media" && python3 "$(dirname "$wb")/../lib/product_media.py")'
check "archive: native app with the counted build number" \
  'cd "$nat" && env -u ASC_KEY_ID PATH="$tmp/natbin:$PATH" "$wb" archive Nat ios && [ -d build/release/Nat-ios-1.2+1.xcarchive ]; r=$?; rm -rf build Nat.xcodeproj; [ $r = 0 ]'
check "archive: another number in the archive fails" \
  'cd "$nat" && ! env -u ASC_KEY_ID FAKE_BUILD=5 PATH="$tmp/natbin:$PATH" "$wb" archive Nat ios; r=$?; rm -rf build Nat.xcodeproj; [ $r = 0 ]'

# The Flutter version pinned in the CI goes first in the PATH, a missing one is named.
mkdir -p "$cnt/.github/workflows" "$tmp/home/flutter/3.1.2/bin"
printf 'jobs:\n  a:\n    with:\n      flutter-version: "3.1.2" # pin\n' >"$cnt/.github/workflows/ci.yml"
printf '#!/bin/sh\n' >"$tmp/home/flutter/3.1.2/bin/flutter"
chmod +x "$tmp/home/flutter/3.1.2/bin/flutter"
# shellcheck source=/dev/null
fl() { (cd "$cnt" && unset CI && export HOME="$1" && . "$(dirname "$wb")/../lib/common.sh" && wb_load_conf && "${@:2}"); }
check "flutter: the version the CI pins is used" '[ "$(fl "$tmp/home" command -v flutter)" = "$tmp/home/flutter/3.1.2/bin/flutter" ] && [ -z "$(fl "$tmp/home" wb_flutter_check 2>&1)" ]'
check "flutter: a missing pinned version is named" 'fl "$tmp" wb_flutter_check 2>"$tmp/err"; grep -q "Flutter 3.1.2" "$tmp/err"'
check "runs from a subfolder" 'cd lib && "$wb" layout'

echo x >"$repo/untracked.txt"
expect_fail "layout: new file not yet added" layout
rm "$repo/untracked.txt"
printf 'ignored/\n' >"$repo/.gitignore"
mkdir -p "$repo/ignored" && echo x >"$repo/ignored/a.png"
git -C "$repo" add .gitignore
expect_ok "layout: ignored files do not count" layout

add notes.txt
expect_fail "layout: unknown top-level file" layout
git -C "$repo" rm -q -f notes.txt

add docs/shot.png
expect_fail "layout: image loose in docs/" layout
git -C "$repo" rm -q -f docs/shot.png

add notes.txt
add docs/shot.png
check "layout: reports top-level and media problems together" '! "$wb" layout 2>"$tmp/err"; grep -q notes.txt "$tmp/err" && grep -q docs/shot.png "$tmp/err"'
git -C "$repo" rm -q -f notes.txt docs/shot.png

add tool/case.stl
expect_fail "layout: model in tool/" layout
mkdir -p "$repo/tool"
printf "WB_MEDIA_EXTRA='tool/'\n" >"$repo/tool/werkbank.conf"
expect_ok "layout: WB_MEDIA_EXTRA allows it" layout

add box/setup.sh
expect_fail "layout: product folder without WB_TOP_EXTRA" layout
printf "WB_MEDIA_EXTRA='tool/'\nWB_TOP_EXTRA='box'\n" >"$repo/tool/werkbank.conf"
expect_ok "layout: WB_TOP_EXTRA allows it" layout

printf 'WB_APP=demo\n' >>"$repo/tool/werkbank.conf"
check "doctor reads the conf" '"$wb" doctor 2>/dev/null | grep -q "app demo, version 1.2.3+45"'

printf 'verify_quick_extra() { echo quick-hook; }\nverify_extra() { echo slow-hook; }\n' >>"$repo/tool/werkbank.conf"
check "hooks are loaded from the conf" '. "$(dirname "$wb")/../lib/common.sh"; wb_load_conf; wb_has_hook verify_quick_extra && wb_has_hook verify_extra'

web="$tmp/blog"
git init -q "$web"
mkdir -p "$tmp/built/a" "$web/static/demo/keep"
echo new >"$tmp/built/a/index.html"
echo old >"$web/static/demo/stale.html"
echo kept >"$web/static/demo/keep/x.html"
check "site blog copies, deletes stale files, keeps --keep" \
  '. "$(dirname "$wb")/../lib/common.sh"; wb_load_conf; WEBSITE_REPO="$web" wb_site_blog "$tmp/built" demo --keep /keep/ &&
   [ -f "$web/static/demo/a/index.html" ] && [ ! -e "$web/static/demo/stale.html" ] && [ -f "$web/static/demo/keep/x.html" ]'
git -C "$web" add -A
git -C "$web" -c user.name=test -c user.email=test@example.com commit -q -m site
check "site blog --push with nothing changed succeeds" \
  '. "$(dirname "$wb")/../lib/common.sh"; wb_load_conf; WEBSITE_REPO="$web" wb_site_blog "$tmp/built" demo --keep /keep/ --push | grep -q "nothing to push"'

expect_fail "collect: missing file" collect ipa nothing.ipa
echo ipa >"$tmp/x.ipa"
check "collect ipa copies to build/release" '"$wb" collect ipa "$tmp/x.ipa" && [ -f build/release/demo-1.2.3+45.ipa ]'

check "collect with variant" '"$wb" collect ipa "$tmp/x.ipa" wear && [ -f build/release/demo-wear-1.2.3+45.ipa ]'
mkdir -p "$repo/tool/werkbank"
cp -R "$(dirname "$wb")/../bin" "$(dirname "$wb")/../lib" "$repo/tool/werkbank/"
check "a copy in tool/werkbank acts on its project from anywhere" 'cd / && "$repo/tool/werkbank/bin/werkbank" version | grep -q 1.2.3+45'
rm -rf "$repo/tool/werkbank"

# Release texts: drafts from merged pull requests, refused while marked, then complete.
git -C "$repo" -c user.name=t -c user.email=t@example.com commit -q -m init
git -C "$repo" tag v1.2.3+44
git -C "$repo" checkout -q -b feature
git -C "$repo" -c user.name=t -c user.email=t@example.com commit -q --allow-empty -m work
git -C "$repo" checkout -q -
git -C "$repo" -c user.name=t -c user.email=t@example.com merge -q --no-ff feature -m 'Merge pull request #7 from o/feature

Neue Ansicht'
expect_fail "notes: missing texts" notes
check "notes --draft creates drafts from merged pull requests" \
  '"$wb" notes --draft >/dev/null 2>&1; grep -q "^- Neue Ansicht" store/ios/testflight/whats_new_45_de-DE.txt && grep -q "<en-US>" store/android/play-notes-45.txt'
expect_fail "notes: drafts are not finished texts" notes
printf 'Neu: eine Ansicht.\n' >"$repo/store/ios/testflight/whats_new_45_de-DE.txt"
printf 'New: a view.\n' >"$repo/store/ios/testflight/whats_new_45_en-US.txt"
printf '<de-DE>\nNeu: eine Ansicht.\n</de-DE>\n<en-US>\nNew: a view.\n</en-US>\n' >"$repo/store/android/play-notes-45.txt"
check "notes: complete texts, Play block printed" '"$wb" notes 2>/dev/null | grep "<de-DE>" >/dev/null'
python3 -c 'print("<de-DE>" + "x" * 501 + "</de-DE>")' >"$repo/store/android/play-notes-45.txt"
expect_fail "notes: Play notes over 500 characters" notes
printf '<de-DE>\nNur Deutsch.\n</de-DE>\n' >"$repo/store/android/play-notes-45.txt"
expect_fail "notes: a store language without Play notes" notes
printf '<de-DE>\nNeu.\n</de-DE>\n' >"$repo/store/android/play-notes-45.txt"
echo aab >"$tmp/a.aab"
check "play upload (dry run) reads package, track and notes" \
  'python3 "$(dirname "$wb")/../lib/play_upload.py" --key none --package de.demo.app --aab "$tmp/a.aab" --track alpha --status draft --notes store/android/play-notes-45.txt --dry-run | grep -q "de.demo.app, track alpha (draft), notes: de-DE"'
mkdir -p "$tmp/play/de-DE/images/phoneScreenshots" && touch "$tmp/play/de-DE/images/icon.png" "$tmp/play/de-DE/images/phoneScreenshots/"{01,02}.png
check "play upload lists the pictures of the listing" \
  'python3 "$(dirname "$wb")/../lib/play_upload.py" --key none --package de.demo.app --images "$tmp/play" --dry-run | grep -q "de-DE phoneScreenshots: 2"'
check "play upload refuses an odd package name" \
  '! python3 "$(dirname "$wb")/../lib/play_upload.py" --key none --package "x;rm" --aab "$tmp/a.aab" --dry-run'
expect_fail "upload-play without WB_PLAY_PACKAGE" upload-play "$tmp/a.aab"
expect_fail "upload-apple without archive" upload-apple "$tmp/none.xcarchive"

# Device tests with a stand-in flutter: two devices plus the web, one test fails on one device.
mkdir -p "$tmp/bin" "$repo/integration_test"
cat >"$tmp/bin/flutter" <<'FAKE'
#!/usr/bin/env bash
if [ "$1" = devices ]; then
  echo '[{"id":"phone1","name":"BoPhone","targetPlatform":"ios"},{"id":"macos","name":"macOS","targetPlatform":"darwin"},{"id":"chrome","name":"Chrome","targetPlatform":"web-javascript"}]'
  exit 0
fi
echo "flutter $*" >>"$FAKE_LOG"
case "$*" in *--keep-app-running*) ;; *) exit 3 ;; esac
case "$*" in *--target=integration_test/b_test.dart*"-d phone1"*) exit 1 ;; esac
exit 0
FAKE
chmod +x "$tmp/bin/flutter"
mkdir -p "$repo/ios" "$repo/macos"
add integration_test/a_test.dart
add integration_test/b_test.dart
check "devicetest: every device but the web, every test, report with the failure" \
  'export FAKE_LOG="$tmp/flutter.log"; ! PATH="$tmp/bin:$PATH" "$wb" devicetest >/dev/null 2>&1;
   [ "$(grep -c "flutter drive --keep-app-running" "$FAKE_LOG")" = 4 ] && ! grep -q chrome "$FAKE_LOG" &&
   grep -q "| BoPhone | integration_test/b_test.dart | FAILED |" build/devicetest/*/report.md &&
   grep -q "| macOS | integration_test/a_test.dart | ok |" build/devicetest/*/report.md'
check "devicetest leaves out platforms the project does not have" \
  'rmdir ios; rm -rf build/devicetest; export FAKE_LOG="$tmp/flutter3.log"; PATH="$tmp/bin:$PATH" "$wb" devicetest >/dev/null 2>&1;
   ! grep -q phone1 "$FAKE_LOG" && grep -q "\-d macos" "$FAKE_LOG"; s=$?; mkdir ios; exit $s'
check "devicetest skips a device whose devicetest_before fails" \
  'cp tool/werkbank.conf "$tmp/conf.bak"; printf "devicetest_before() { [ \"\$2\" != ios ]; }\n" >>tool/werkbank.conf;
   rm -rf build/devicetest; export FAKE_LOG="$tmp/flutter4.log"; ! PATH="$tmp/bin:$PATH" "$wb" devicetest >/dev/null 2>&1;
   s=1; ! grep -q phone1 "$FAKE_LOG" && grep -q "| BoPhone | – | skipped" build/devicetest/*/report.md && s=0;
   cp "$tmp/conf.bak" tool/werkbank.conf; exit $s'
check "devicetest --device runs one device only" \
  'rm -rf build/devicetest; export FAKE_LOG="$tmp/flutter2.log"; PATH="$tmp/bin:$PATH" "$wb" devicetest --device macos integration_test/a_test.dart >/dev/null 2>&1;
   [ "$(grep -c . "$FAKE_LOG")" = 1 ] && grep -q "\-d macos" "$FAKE_LOG"'

# Release: a fresh project with an origin, one product built by a hook.
rel="$tmp/rel"
git init -q --bare -b main "$tmp/rel-origin.git"
git init -q -b main "$rel"
git -C "$rel" config user.name t
git -C "$rel" config user.email t@example.com
printf 'name: rel\nversion: 2.0.0+7\n' >"$rel/pubspec.yaml"
printf '# Changelog\n\n## 1.0.0\n\n- old\n' >"$rel/CHANGELOG.md"
mkdir -p "$rel/tool"
cat >"$rel/tool/werkbank.conf" <<'CONF'
WB_PLATFORMS_app=''
verify_release() { echo verified >>build/calls; }
release_app() { mkdir -p build/release; echo "built upload=$1" >>build/calls; echo x >build/release/rel-2.0.0+7.zip; [ -z "${FAKE_RESOLVE:-}" ] || echo resolved-anew >"$FAKE_RESOLVE"; }
CONF
printf 'build/\n' >"$rel/.gitignore"
resolved=ios/Runner.xcworkspace/xcshareddata/swiftpm/Package.resolved
mkdir -p "$rel/$(dirname "$resolved")" && echo pinned >"$rel/$resolved"
git -C "$rel" add -A
git -C "$rel" commit -q -m init
git -C "$rel" remote add origin "$tmp/rel-origin.git"
git -C "$rel" push -q -u origin main
rr() { (cd "$rel" && "$wb" "$@"); }
check "release: a build_ios hook replaces the werkbank iOS build" \
  '[ "$(cd "$rel" && . "$(dirname "$wb")/../lib/common.sh" && wb_load_conf && unset -f release_app && WB_PLATFORMS_app=ios &&
     build_ios() { echo "hook upload=$1"; } && wb_ios() { echo werkbank-ios; } && wb_release_build app true)" = "hook upload=true" ]'
if rr release --dry-run >/dev/null 2>"$tmp/err"; then bad "release: dry run refuses a version without changelog section"; else
  if grep -q 'no finished section "## 2.0.0' "$tmp/err"; then ok "release: dry run refuses a version without changelog section"; else bad "release: dry run names the missing section"; fi
fi
printf '# Changelog\n\n## 2.0.0 – 2026-11-05\n\n- new\n\n## 1.0.0\n\n- old\n' >"$rel/CHANGELOG.md"
printf '# Änderungen\n\n## 2.0.0 – 2026-11-05\n\n- neu\n' >"$rel/CHANGELOG.de.md"
git -C "$rel" add -A
git -C "$rel" commit -q -m changelog
git -C "$rel" push -q
check "release: changelog section without the heading" '[ "$(cd "$rel" && . "$(dirname "$wb")/../lib/common.sh" && wb_load_conf && wb_changelog_section 2.0.0)" = "- new" ]'
check "release: dry run asks for the release review" '! rr release --dry-run 2>"$tmp/err" >/dev/null && grep -q "no release review for HEAD" "$tmp/err"'
check "reviewed: notes HEAD as reviewed" 'rr reviewed >/dev/null 2>&1 && [ "$(cat "$rel/.git/werkbank-stamp-review")" = "$(git -C "$rel" rev-parse HEAD)" ]'
check "release: dry run is ready and changes nothing" 'rr release --dry-run 2>&1 | grep "would release app 2.0.0+7" >/dev/null && [ -z "$(git -C "$rel" tag)" ] && [ ! -e "$rel/build/calls" ]'
echo dirty >"$rel/dirty.txt"
check "release: refuses uncommitted changes" '! rr release >/dev/null 2>&1 && [ -z "$(git -C "$rel" tag)" ]'
rm "$rel/dirty.txt"
check "resolved: a check outside a hook promises no upload happened" \
  'echo resolved-anew >"$rel/$resolved"; ! (cd "$rel" && . "$(dirname "$wb")/../lib/common.sh" && wb_resolved_guard) 2>"$tmp/err"; git -C "$rel" checkout -q -- "$resolved"; grep -q "nothing was uploaded or tagged" "$tmp/err"'
check "resolved: unchanged Package.resolved passes" 'rr resolved >/dev/null 2>&1'
echo resolved-anew >"$rel/$resolved"
check "resolved: a rewritten Package.resolved fails and is named" '! rr resolved 2>"$tmp/err" >/dev/null && grep -q "$resolved" "$tmp/err"'
check "release: dry run names a rewritten Package.resolved" '! rr release --dry-run 2>"$tmp/err" >/dev/null && grep -q "Package.resolved changed.*$resolved" "$tmp/err" && ! grep -q "uncommitted changes" "$tmp/err"'
git -C "$rel" checkout -q -- "$resolved"
mkdir -p "$rel/macos/Runner.xcworkspace"
echo new >"$rel/macos/Runner.xcworkspace/Package.resolved"
check "resolved: a new untracked Package.resolved counts" '! rr resolved >/dev/null 2>&1'
rm -r "$rel/macos"
check "release: a build that rewrites Package.resolved stops before the tag" \
  '! FAKE_RESOLVE="$resolved" rr release 2>"$tmp/err" >/dev/null && grep -q "commit them via PR" "$tmp/err" && grep -q "already in the store" "$tmp/err" && [ -z "$(git -C "$rel" tag)" ] &&
   ! git --git-dir="$tmp/rel-origin.git" rev-parse -q --verify refs/tags/v2.0.0+7 >/dev/null'
git -C "$rel" checkout -q -- "$resolved"
rm -f "$rel/build/calls"
check "release: verify, build, tag pushed, report" 'rr release >/dev/null 2>&1 && grep -q verified "$rel/build/calls" && grep -q "built upload=false" "$rel/build/calls" &&
   git --git-dir="$tmp/rel-origin.git" rev-parse -q --verify refs/tags/v2.0.0+7 >/dev/null && grep -q "tag v2.0.0+7" "$rel"/build/release/report-*.md'
check "release: a released version is skipped" 'rr release 2>&1 | grep "already released" >/dev/null'
check "release: products and tag prefixes from the conf" \
  'printf "WB_PRODUCTS=\"app addon\"\nWB_VERSION_FILE_addon=addon.yaml\nWB_TAG_PREFIX_app=app-v\n" >>"$rel/tool/werkbank.conf"; printf "version: \"1.4.0\"\n" >"$rel/addon.yaml";
   out=$(cd "$rel" && . "$(dirname "$wb")/../lib/common.sh" && wb_load_conf && echo "$(wb_product_version addon) $(wb_tag_prefix addon) $(wb_tag_prefix app)"); [ "$out" = "1.4.0 addon-v app-v" ]'

# Changelog: "Unreleased" becomes the version, otherwise a marked draft; heading format checked.
cl="$tmp/cl"
git init -q -b main "$cl"
printf 'name: cl\nversion: 3.1.0+9\n' >"$cl/pubspec.yaml"
printf '# Changelog\n\nIntro.\n\n## Unreleased\n\n### New\n\n- A view\n\n## 3.0.0 – 2026-10-01\n\n- old\n' >"$cl/CHANGELOG.md"
cc() { (cd "$cl" && "$wb" "$@"); }
check "changelog: missing German file and section" '! cc changelog >/dev/null 2>&1'
check "changelog --draft: Unreleased becomes the version with today, German drafted" \
  'cc changelog --draft >/dev/null 2>&1; grep -q "^## 3.1.0 – $(date +%F)$" "$cl/CHANGELOG.md" && ! grep -q Unreleased "$cl/CHANGELOG.md" &&
   grep -q "^## 3.1.0 – " "$cl/CHANGELOG.de.md" && grep -q ENTWURF "$cl/CHANGELOG.de.md"'
check "changelog: a draft is not finished" '! cc changelog >/dev/null 2>&1'
sed -i.bak '/ENTWURF/d' "$cl/CHANGELOG.de.md" && rm "$cl/CHANGELOG.de.md.bak"
check "changelog: complete in both languages" 'cc changelog >/dev/null 2>&1'
sed -i.bak 's/^## 3.1.0 – .*/## 3.1.0/' "$cl/CHANGELOG.md" && rm "$cl/CHANGELOG.md.bak"
check "changelog: heading needs the date" '! cc changelog >/dev/null 2>&1'

# Sites: preview builds only, --live deploys to gh-pages (stand-in hugo, local "GitHub").
cat >"$tmp/bin/hugo" <<'FAKE'
#!/usr/bin/env bash
while [ $# -gt 0 ]; do [ "$1" = --destination ] && dest=$2; shift; done
mkdir -p "$dest" && echo "<h1>site</h1>" >"$dest/index.html"
FAKE
chmod +x "$tmp/bin/hugo"
mkdir -p "$tmp/gh/o" "$rel/site"
git init -q --bare -b main "$tmp/gh/o/pages.git"
echo "WB_SITES='web=site|https://example.org/|ghpages:o/pages:example.org'" >>"$rel/tool/werkbank.conf"
check "site-deploy: preview builds, deploys nothing" 'PATH="$tmp/bin:$PATH" rr site-deploy web 2>&1 | grep Preview >/dev/null && ! git --git-dir="$tmp/gh/o/pages.git" rev-parse -q --verify gh-pages >/dev/null'
check "site-deploy --live: gh-pages with CNAME and .nojekyll" \
  'PATH="$tmp/bin:$PATH" WB_GIT_BASE="$tmp/gh/" rr site-deploy web --live >/dev/null 2>&1 &&
   [ "$(git --git-dir="$tmp/gh/o/pages.git" show gh-pages:CNAME)" = example.org ] && git --git-dir="$tmp/gh/o/pages.git" show gh-pages:.nojekyll >/dev/null &&
   git --git-dir="$tmp/gh/o/pages.git" show gh-pages:index.html | grep -q site'
mkdir -p "$tmp/failbin"
printf '#!/usr/bin/env bash\necho "ERROR render failed" >&2\nexit 1\n' >"$tmp/failbin/hugo"
chmod +x "$tmp/failbin/hugo"
check "site-deploy: a failing hugo build fails the command" '! PATH="$tmp/failbin:$PATH" rr site-deploy web >/dev/null 2>&1'
check "site-deploy: a failing hugo build deploys nothing" '! PATH="$tmp/failbin:$PATH" WB_GIT_BASE="$tmp/gh/" rr site-deploy web --live 2>&1 | grep -q "pushed"'
git clone -q "$tmp/gh/o/pages.git" "$tmp/pages-edit" -b gh-pages
mkdir -p "$tmp/pages-edit/socials" && echo social >"$tmp/pages-edit/socials/index.html"
git -C "$tmp/pages-edit" add -A && git -C "$tmp/pages-edit" -c user.name=t -c user.email=t@e commit -q -m socials && git -C "$tmp/pages-edit" push -q
echo "WB_SITE_KEEP_web='socials'" >>"$rel/tool/werkbank.conf"
check "site-deploy --live keeps folders the build lacks (WB_SITE_KEEP_<name>)" \
  'PATH="$tmp/bin:$PATH" WB_GIT_BASE="$tmp/gh/" rr site-deploy web --live >/dev/null 2>&1 &&
   git --git-dir="$tmp/gh/o/pages.git" show gh-pages:socials/index.html | grep -q social'
expect_fail "site-deploy: unknown site" site-deploy nope

# Verify stamp: a clean tree is stamped, push marks exactly that commit on GitHub.
st="$tmp/stamp"
git init -q --bare -b main "$tmp/stamp-origin.git"
git init -q -b main "$st"
git -C "$st" -c user.name=t -c user.email=t@e commit -q --allow-empty -m one
git -C "$st" remote add origin "$tmp/stamp-origin.git"
mkdir -p "$tmp/ghbin"
cat >"$tmp/ghbin/gh" <<'FAKE'
#!/usr/bin/env bash
case "$1" in
  repo) echo o/stamp ;;
  api) echo "$*" >>"$GH_LOG" ;;
esac
FAKE
chmod +x "$tmp/ghbin/gh"
# shellcheck source=/dev/null
sw() { (cd "$st" && . "$(dirname "$wb")/../lib/common.sh" && "$@"); }
check "stamp: a quick verify stamps only where the CI runs quick (WB_CI_VERIFY)" \
  'rm -f "$st/.git/werkbank-verified"; (cd "$st" && . "$(dirname "$wb")/../lib/common.sh" && wb_load_conf && WB_CI_VERIFY=quick &&
     [ "$WB_CI_VERIFY" = quick ] && wb_stamp_verified >/dev/null) && [ -f "$st/.git/werkbank-verified" ]'
check "stamp: a clean tree after verify is stamped with HEAD" \
  'sw wb_stamp_verified >/dev/null && [ "$(cat "$st/.git/werkbank-verified")" = "$(git -C "$st" rev-parse HEAD)" ]'
echo x >"$st/new.txt"
check "stamp: untracked files mean no stamp" '! { sw wb_stamp_verified >/dev/null; [ -f "$st/.git/werkbank-verified" ]; }'
rm "$st/new.txt"
sw wb_stamp_verified >/dev/null
check "push: the stamped HEAD gets status werkbank/verify" \
  'export GH_LOG="$tmp/gh1.log"; PATH="$tmp/ghbin:$PATH" sw wb_push -q -u origin main >/dev/null 2>&1 &&
   grep -q "statuses/$(git -C "$st" rev-parse HEAD) -f state=success -f context=werkbank/verify" "$GH_LOG"'
git -C "$st" -c user.name=t -c user.email=t@e commit -q --allow-empty -m two
mkdir -p "$st/tool"
printf '#!/bin/sh\necho "$*" >>"$VERIFY_LOG"\nexit "${VERIFY_EXIT:-0}"\n' >"$st/tool/release.sh"
chmod +x "$st/tool/release.sh"
git -C "$st" add tool
git -C "$st" -c user.name=t -c user.email=t@e commit -q -m "release.sh"
export VERIFY_LOG="$tmp/verify.log"
check "push: an unchecked commit is verified first, a failure pushes nothing" \
  '! PATH="$tmp/ghbin:$PATH" GH_LOG=/dev/null VERIFY_EXIT=1 sw wb_push -q 2>"$tmp/err" && grep -q "nothing was pushed" "$tmp/err" &&
   [ "$(cat "$VERIFY_LOG")" = verify ] &&
   [ "$(git --git-dir="$tmp/stamp-origin.git" rev-parse main)" != "$(git -C "$st" rev-parse HEAD)" ]'
check "push: uncommitted changes are refused" \
  'echo x >"$st/new.txt"; ! sw wb_push -q 2>"$tmp/err"; r=$?; rm "$st/new.txt"; [ $r = 0 ] && grep -q "uncommitted changes" "$tmp/err"'
check "push --no-verify: no check, no status, the push still happens" \
  'rm -f "$VERIFY_LOG"; export GH_LOG="$tmp/gh2.log"; PATH="$tmp/ghbin:$PATH" sw wb_push -q --no-verify >/dev/null 2>"$tmp/err" &&
   [ ! -s "$GH_LOG" ] && grep -q "CI runs in full" "$tmp/err" &&
   [ ! -f "$VERIFY_LOG" ] &&
   [ "$(git --git-dir="$tmp/stamp-origin.git" rev-parse main)" = "$(git -C "$st" rev-parse HEAD)" ]'
git -C "$st" -c user.name=t -c user.email=t@e commit -q --allow-empty -m checked
check "push: a green check pushes" \
  'PATH="$tmp/ghbin:$PATH" GH_LOG=/dev/null sw wb_push -q && grep -q verify "$VERIFY_LOG" &&
   [ "$(git --git-dir="$tmp/stamp-origin.git" rev-parse main)" = "$(git -C "$st" rev-parse HEAD)" ]'

sw wb_stamp_verified >/dev/null
git -C "$st" -c user.name=t -c user.email=t@e tag -a v0 -m v0
check "push-tag: refused without a release review" \
  'PATH="$tmp/ghbin:$PATH" GH_LOG=/dev/null sw wb_push_tag v0 >/dev/null 2>"$tmp/err"; [ $? -ne 0 ] &&
   grep -q "no release review" "$tmp/err" &&
   ! git --git-dir="$tmp/stamp-origin.git" rev-parse -q --verify refs/tags/v0 >/dev/null'
check "push-tag: WB_NO_REVIEW=1 tags without review" \
  'PATH="$tmp/ghbin:$PATH" GH_LOG=/dev/null WB_NO_REVIEW=1 sw wb_push_tag v0 >/dev/null 2>&1'
sw wb_stamp review >/dev/null
git -C "$st" -c user.name=t -c user.email=t@e tag -a v1 -m v1
check "push-tag: the tag is pushed and the stamped commit gets werkbank/verify" \
  'export GH_LOG="$tmp/gh3.log"; PATH="$tmp/ghbin:$PATH" sw wb_push_tag v1 >/dev/null 2>&1 &&
   git --git-dir="$tmp/stamp-origin.git" rev-parse -q --verify refs/tags/v1 >/dev/null &&
   grep -q "statuses/$(git -C "$st" rev-parse HEAD) -f state=success -f context=werkbank/verify" "$GH_LOG"'
check "stamp: a named stamp gets its own status werkbank/<name>" \
  'export GH_LOG="$tmp/gh4.log"; sw wb_stamp smoke >/dev/null && PATH="$tmp/ghbin:$PATH" sw wb_push -q >/dev/null 2>&1 &&
   grep -q "context=werkbank/smoke" "$GH_LOG" && grep -q "context=werkbank/verify" "$GH_LOG"'
git -C "$st" -c user.name=t -c user.email=t@e commit -q --allow-empty -m three
git -C "$st" -c user.name=t -c user.email=t@e tag -a v2 -m v2
check "review-range: from the last tag before HEAD" '[[ "$(sw wb_review_range)" =~ ^v[01]\.\.HEAD$ ]]'
check "push-tag: a tag on a commit verify did not check gets no status" \
  'export GH_LOG="$tmp/gh5.log"; PATH="$tmp/ghbin:$PATH" sw wb_push_tag v2 >/dev/null 2>"$tmp/err" &&
   [ ! -s "$GH_LOG" ] && grep -q "CI runs in full" "$tmp/err"'
printf 'version: 1.0.1\n' >"$st/pubspec.yaml"
git -C "$st" add pubspec.yaml
git -C "$st" -c user.name=t -c user.email=t@e commit -q -m bump
git -C "$st" -c user.name=t -c user.email=t@e tag -a v3 -m v3
check "push-tag: only a version bump since the review is fine" \
  'PATH="$tmp/ghbin:$PATH" GH_LOG=/dev/null sw wb_push_tag v3 >/dev/null 2>&1'
echo x >"$st/code.dart"
git -C "$st" add code.dart
git -C "$st" -c user.name=t -c user.email=t@e commit -q -m code
git -C "$st" -c user.name=t -c user.email=t@e tag -a v4 -m v4
check "push-tag: code changed since the review is refused" \
  '! PATH="$tmp/ghbin:$PATH" GH_LOG=/dev/null sw wb_push_tag v4 >/dev/null 2>&1'

expect_fail "asc without WB_ASC_BUNDLE" asc
check "asc: DER signature becomes r||s of 32 bytes each" \
  'python3 -c "import sys; sys.path.insert(0, \"$(dirname "$wb")/../lib\"); import asc; \
r = asc.der_to_raw(bytes([0x30, 0x46, 0x02, 0x21, 0]) + bytes([0x80] * 32) + bytes([0x02, 0x21, 0]) + bytes([0x81] * 32)); \
assert r == bytes([0x80] * 32 + [0x81] * 32); \
assert asc.der_to_raw(bytes([0x30, 0x06, 0x02, 0x01, 5, 0x02, 0x01, 7])) == bytes(31) + bytes([5]) + bytes(31) + bytes([7])"'
# Two platforms of one build are never done at the same moment; Apple's 401 after an upload.
cat >"$tmp/asc_test.py" <<'PY'
import contextlib, io, sys, urllib.error
sys.path.insert(0, sys.argv[1])
import asc
clock = [0.0]
asc.time.time = lambda: clock[0]
asc.time.sleep = lambda s: clock.__setitem__(0, clock[0] + s)
def b(platform, state="VALID"): return {"_platform": platform, "attributes": {"processingState": state}}
def run(rounds, platforms, wait, need=True):
    clock[0] = 0.0
    left = list(rounds)
    find = lambda: left.pop(0) if len(left) > 1 else left[0]
    with contextlib.redirect_stdout(io.StringIO()):
        try: return [x["_platform"] for x in asc.wait_for_builds(find, "7", platforms, wait, need)]
        except SystemExit as e: return str(e)
mac, ios = b("MAC_OS"), b("IOS")
assert run([[], [mac], [mac, b("IOS", "PROCESSING")], [mac, ios]], ["IOS", "MAC_OS"], 5) == ["MAC_OS", "IOS"]
assert run([[], [], [ios]], ["IOS"], 5) == ["IOS"]
assert "for iOS is not in App Store Connect" in run([[mac]], ["IOS", "MAC_OS"], 2)
assert run([[mac]], [], 0) == ["MAC_OS"]
assert "still processing" in run([[b("IOS", "PROCESSING")]], ["IOS"], 1)
assert run([[b("IOS", "PROCESSING")]], ["IOS"], 0, need=False) == ["IOS"]
assert "for iOS is INVALID" in run([[b("IOS", "INVALID")]], ["IOS"], 0)

answers, seen = [], []
class Reply(io.BytesIO):
    pass
def urlopen(request, timeout):
    seen.append(request.get_header("Authorization"))
    code = answers.pop(0)
    if code == 200: return Reply(b'{"data": []}')
    raise urllib.error.HTTPError(request.full_url, code, "", {}, io.BytesIO(b"{}"))
asc.urllib.request.urlopen = urlopen
def call(codes):
    answers[:], seen[:] = codes, []
    tokens = iter("abcdefgh")
    a = asc.Asc(lambda: next(tokens), False)
    try: return a.get("/apps"), list(seen), a
    except SystemExit as e: return str(e)[:32], list(seen), a
assert call([401, 200])[:2] == ([], ["Bearer a", "Bearer b"])
assert call([401, 401, 401])[1] == ["Bearer a", "Bearer b", "Bearer c"]
assert call([403])[1] == ["Bearer a"]
_, _, a = call([200])
clock[0] += 16 * 60
answers[:], seen[:] = [200], []
a.get("/apps")
assert seen == ["Bearer b"]
PY
check "asc: waits for every named platform, renews the token" 'python3 "$tmp/asc_test.py" "$(dirname "$wb")/../lib"'
check "asc --platform needs a known name" \
  '! python3 "$(dirname "$wb")/../lib/asc.py" --bundle x --store y --build 7 --platform iphone 2>/dev/null'
# Apple signing without an account in Xcode: fake flutter, xcodebuild, xcrun and
# security; the "profiles" are plain plists.
ap="$tmp/apple"
mkdir -p "$ap/bin" "$ap/app/ios" "$ap/home/Library/MobileDevice/Provisioning Profiles"
git -C "$ap/app" init -q
printf 'name: demo\nversion: 1.0.0+1\n' >"$ap/app/pubspec.yaml"
echo k >"$ap/AuthKey_K1.p8"
cat >"$ap/make.py" <<'EOS'
"""make.py archive <path> [mac] | profile <file> <bundle> <cert> [expired|dev|mac]"""
import datetime, os, plistlib, sys
kind, path, *rest = sys.argv[1:]
def dump(file, data):
    os.makedirs(os.path.dirname(file), exist_ok=True)
    with open(file, "wb") as f:
        plistlib.dump(data, f)
if kind == "archive":
    mac = "mac" in rest
    dump(f"{path}/Info.plist", {"ApplicationProperties": {"Team": "TEAM1", "ApplicationPath": "Applications/Runner.app"}})
    app = f"{path}/Products/Applications/Runner.app" + ("/Contents" if mac else "")
    dump(f"{app}/Info.plist", {"CFBundleIdentifier": "de.demo.app", "CFBundleSupportedPlatforms": ["MacOSX" if mac else "iPhoneOS"]})
    if not mac:
        dump(f"{app}/PlugIns/W.appex/Info.plist", {"CFBundleIdentifier": "de.demo.app.widget"})
        dump(f"{app}/Frameworks/F.framework/X.app/Info.plist", {"CFBundleIdentifier": "de.demo.framework"})
else:
    bundle, cert, *flags = rest
    year = 2001 if "expired" in flags else 2999
    key = "com.apple.application-identifier" if "mac" in flags else "application-identifier"
    data = {"Name": os.path.basename(path).split(".")[0], "UUID": "uuid-" + os.path.basename(path).split(".")[0],
            "TeamIdentifier": ["TEAM1"], "Platform": ["OSX"] if "mac" in flags else ["iOS", "xrOS", "visionOS"],
            "ExpirationDate": datetime.datetime(year, 1, 1), "DeveloperCertificates": [cert.encode()],
            "Entitlements": {key: "TEAM1." + bundle, "get-task-allow": "dev" in flags}}
    if "dev" in flags:
        data["ProvisionedDevices"] = ["x"]
    dump(path, data)
EOS
cat >"$ap/bin/security" <<'EOS'
#!/usr/bin/env bash
if [ "$1" = cms ]; then cat "$4"; exit; fi
sha=$(python3 -c 'import hashlib; print(hashlib.sha1(b"new").hexdigest().upper())')
[ -n "${NO_CERT:-}" ] || printf '  1) %s "Apple Distribution: Demo (TEAM1)"\n' "$sha"
EOS
# FAKE_FLUTTER: ok (IPA), noipa (archive, export refused), noarchive, broken (no signing error).
cat >"$ap/bin/flutter" <<'EOS'
#!/usr/bin/env bash
echo "flutter $*" >>"$APPLE_LOG"
[ "$2" = ipa ] || exit 0
[ "$FAKE_FLUTTER" = broken ] && { echo "Error: lib/main.dart: Expected ';'"; exit 1; }
[ "$FAKE_FLUTTER" = noarchive ] && { echo "Error (Xcode): No Accounts: Add a new account in Accounts settings." >&2; exit 1; }
python3 "$APPLE_MAKE" archive build/ios/archive/Runner.xcarchive
[ "$FAKE_FLUTTER" = noipa ] && { echo "error: exportArchive No Accounts" >&2; exit 0; }
mkdir -p build/ios/ipa && echo auto >build/ios/ipa/demo.ipa
EOS
# FAKE_UPLOAD: what the automatic export with upload says (empty: it works).
cat >"$ap/bin/xcodebuild" <<'EOS'
#!/usr/bin/env bash
echo "xcodebuild $*" >>"$APPLE_LOG"
while [ $# -gt 0 ]; do
  case "$1" in
    -archivePath) archive=$2 ;; -exportPath) out=$2 ;; -exportOptionsPlist) options=$2 ;; archive) making=1 ;;
  esac
  shift
done
if [ -n "${making:-}" ]; then python3 "$APPLE_MAKE" archive "$archive"; exit; fi
if grep -q '<string>upload</string>' "$options"; then
  [ -z "${FAKE_UPLOAD:-}" ] || { echo "error: exportArchive $FAKE_UPLOAD" >&2; exit 70; }
  exit 0
fi
cp "$options" "$APPLE_LOG.plist"
mkdir -p "$out" && echo manual >"$out/demo.${FAKE_EXT:-ipa}"
EOS
printf '#!/usr/bin/env bash\necho "xcrun $*" >>"$APPLE_LOG"\n' >"$ap/bin/xcrun"
chmod +x "$ap/bin/"*
export APPLE_MAKE="$ap/make.py" APPLE_LOG="$ap/log"
profile() { python3 "$ap/make.py" profile "$ap/home/Library/MobileDevice/Provisioning Profiles/$1" "${@:2}"; }
# apple <werkbank args>: a fresh run in the demo app, with the API key unless NO_KEY is set.
apple() {
  : >"$APPLE_LOG"
  rm -f "$APPLE_LOG.plist"
  (cd "$ap/app" && unset ASC_KEY_ID ASC_ISSUER_ID ASC_KEY_PATH &&
    { [ -n "${NO_KEY:-}" ] || export ASC_KEY_ID=K1 ASC_ISSUER_ID=I1 ASC_KEY_PATH="$ap/AuthKey_K1.p8"; } &&
    HOME="$ap/home" PATH="$ap/bin:$PATH" "$wb" "$@") >"$ap/out" 2>&1
}
option() { python3 -c 'import plistlib, sys; print(eval("p" + sys.argv[2], {"p": plistlib.load(open(sys.argv[1], "rb"))}))' "$APPLE_LOG.plist" "$1"; }
# shellcheck disable=SC2034 # used inside check()
ipa="$ap/app/build/release/demo-1.0.0+1.ipa"

check "ios: with an account the Flutter IPA is taken, nothing else runs" \
  'FAKE_FLUTTER=ok apple ios && grep -q auto "$ipa" && ! grep -q xcodebuild "$APPLE_LOG"'
check "ios: without profiles it names every bundle and stops" \
  '! FAKE_FLUTTER=noipa apple ios && grep -q "de.demo.app: none installed" "$ap/out" && grep -q "de.demo.app.widget: none installed" "$ap/out" &&
   ! grep -q de.demo.framework "$ap/out" && ! grep -q xcodebuild "$APPLE_LOG"'
profile app_old.mobileprovision de.demo.app old
profile app_expired.mobileprovision de.demo.app new expired
profile app_dev.mobileprovision de.demo.app new dev
profile app_mac.provisionprofile de.demo.app new mac
profile widget.mobileprovision de.demo.app.widget new
check "ios: profiles of another certificate or expired ones are named, not used" \
  '! FAKE_FLUTTER=noipa apple ios && grep -q "\"app_old\" belongs to another certificate" "$ap/out" && grep -q "\"app_expired\" has expired" "$ap/out" &&
   ! grep -q app_dev "$ap/out" && ! grep -q "de.demo.app.widget:" "$ap/out"'
profile wild.mobileprovision "de.demo.*" new
profile app_new.mobileprovision de.demo.app new
check "ios: export refused – the archive is kept and signed by hand, without the key" \
  'NO_KEY=1 FAKE_FLUTTER=noipa apple ios && grep -q manual "$ipa" && [ "$(option "[\"signingStyle\"]")" = manual ] &&
   [ "$(option "[\"provisioningProfiles\"]")" = "{'"'de.demo.app': 'uuid-app_new', 'de.demo.app.widget': 'uuid-widget'"'}" ] &&
   ! grep -q allowProvisioningUpdates "$APPLE_LOG"'
check "ios: no archive – xcodebuild archives with the key and the Flutter arguments" \
  'FAKE_FLUTTER=noarchive apple ios -- --flavor pro --dart-define=A=1 && grep -q manual "$ipa" &&
   grep -q "flutter build ios --release --config-only --flavor pro --dart-define=A=1" "$APPLE_LOG" &&
   grep -q "scheme pro -configuration Release-pro .*-authenticationKeyID K1" "$APPLE_LOG"'
check "ios: no archive and no key – says how to go on" \
  '! NO_KEY=1 FAKE_FLUTTER=noarchive apple ios && grep -q "sign in (Xcode" "$ap/out"'
check "ios --upload: the IPA signed by hand goes to altool" \
  'FAKE_FLUTTER=noipa apple ios --upload && grep -q "altool --upload-app --type ios -f build/release/demo-1.0.0+1.ipa" "$APPLE_LOG"'
check "ios: a compile error is no signing error" \
  '! FAKE_FLUTTER=broken apple ios && ! grep -q xcodebuild "$APPLE_LOG" && grep -q "flutter build ipa failed" "$ap/out"'
check "ios: own export options are not replaced" \
  '! FAKE_FLUTTER=noipa apple ios -- --export-method ad-hoc && ! grep -q xcodebuild "$APPLE_LOG"'
check "ios: no distribution certificate" \
  '! NO_CERT=1 FAKE_FLUTTER=noipa apple ios && grep -q "no valid certificate" "$ap/out"'

python3 "$ap/make.py" archive "$ap/x.xcarchive"
python3 "$ap/make.py" archive "$ap/mac.xcarchive" mac
check "upload-apple: automatic signing stays the first way" \
  'apple upload-apple "$ap/x.xcarchive" && [ "$(grep -c . "$APPLE_LOG")" = 1 ]'
check "upload-apple: cloud signing refused – signed by hand, sent with altool" \
  'FAKE_UPLOAD="Cloud signing permission error" apple upload-apple "$ap/x.xcarchive" &&
   [ "$(grep -c xcodebuild "$APPLE_LOG")" = 2 ] && grep -q "altool --upload-app --type ios" "$APPLE_LOG"'
check "upload-apple: a Mac archive uses the Mac profile and goes up as pkg" \
  'FAKE_EXT=pkg FAKE_UPLOAD="No Accounts" apple upload-apple "$ap/mac.xcarchive" &&
   [ "$(option "[\"provisioningProfiles\"][\"de.demo.app\"]")" = uuid-app_mac ] && grep -q "type macos .*demo.pkg" "$APPLE_LOG"'
check "upload-apple: a lost connection is retried, not signed by hand" \
  '! FAKE_UPLOAD="The network connection was lost" apple upload-apple "$ap/x.xcarchive" &&
   [ "$(grep -c xcodebuild "$APPLE_LOG")" = 2 ] && ! grep -q altool "$APPLE_LOG"'

# Native Apple app: project.yml instead of pubspec.yaml.
flutter_repo="$repo"
repo="$tmp/native"
mkdir -p "$repo/tool"
git -C "$repo" init -q
printf 'name: Demo\nsettings:\n  base:\n    MARKETING_VERSION: "1.4"   # Store\n    CURRENT_PROJECT_VERSION: "7"\ntargets:\n  Other:\n    MARKETING_VERSION: "9.9"\n' >"$repo/project.yml"
printf '#!/bin/sh\ntouch build-ran\nexit "${CHECK_EXIT:-0}"\n' >"$repo/tool/check.sh"
printf 'build-ran\n' >"$repo/.gitignore"
chmod +x "$repo/tool/check.sh"
git -C "$repo" add project.yml tool .gitignore
add Apps/Main/App.swift
add Apps/Main/Assets.xcassets/icon.png
add DemoKit/Package.swift
add Config/Demo.storekit
add store/macos/screenshots/de-DE/mac_01_start.png
expect_ok "native: layout" layout
check "native: version from project.yml" '[ "$("$wb" version)" = "1.4+7" ] && [ "$("$wb" version build)" = 7 ]'
expect_ok "native: verify runs tool/check.sh" verify
check "native: check.sh ran" '[ -f build-ran ]'
check "native: verify fails with check.sh" '! CHECK_EXIT=1 "$wb" verify'
check "native: product version" 'out=$("$wb" release --dry-run 2>&1 || true); grep -q "app 1.4+7" <<<"$out"'
add store/ios/testflight/whats_new_7_de-DE.txt
add store/ios/testflight/whats_new_7_en-US.txt
expect_ok "native: notes need no Play file" notes
add Widget/Widget.swift
expect_fail "native: target folder outside Apps/" layout
repo="$flutter_repo"
add Apps/Main/App.swift
expect_fail "layout: Apps/ is only for native apps" layout
git -C "$repo" rm -q -f Apps/Main/App.swift
check "asc --pull: file names" 'python3 -c "
import sys; sys.path.insert(0, \"$(dirname "$wb")/../lib\")
from asc import shot_name as n
assert n(\"iphone69\", 1, \"iphone69_01_Wer spielt.png\") == \"iphone69_01_wer_spielt.png\"
assert n(\"mac\", 2, \"mac-2-library.png\") == \"mac_02_library.png\"
assert n(\"tv\", 3, \"03.png\") == \"tv_03_03.png\""'

expect_fail "android without key.properties" android
expect_fail "unknown command" frobnicate

if [ "$fails" != 0 ]; then
  echo "$fails failed"
  exit 1
fi
echo "all tests passed"
