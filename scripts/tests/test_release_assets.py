"""One canonical checksum file for four distinct release downloads."""
import re
import shutil
import zipfile
import io
from unittest import mock

from _common import ROOT, check, done, make_tmp_dir
from installer import release_assets as assets

tmp = make_tmp_dir("release-")
parts = tmp / "parts"
bundle = tmp / "bundle"


def rejected(call, why, message=""):
    try:
        call()
    except ValueError as exc:
        check(message in str(exc), f"{why}: {exc}")
    else:
        raise AssertionError(f"accepted {why}")


def make_parts():
    for platform, names in assets.GROUPS.items():
        folder = parts / platform
        folder.mkdir(parents=True)
        for name in names:
            if name.endswith(".zip"):
                with zipfile.ZipFile(folder / name, "w") as archive:
                    for member in assets.PORTABLE_FILES:
                        archive.writestr("Libre-Terminal/" + member, member)
            else:
                (folder / name).write_bytes(name.encode("ascii"))
        assets.partial(platform, folder)


make_parts()
assets.merge(parts, bundle)
sums = bundle / "SHA256SUMS.txt"
expected = {"Libre-Terminal-Setup.exe", "Libre-Terminal-Windows.zip", "Libre-Terminal-macOS.dmg", "Libre-Terminal-Unix.tar.gz"}
check({p.name for p in bundle.iterdir()} == expected | {sums.name}, "exact final bundle")
raw = sums.read_bytes()
check(b"\r" not in raw and raw.endswith(b"\n") and len(raw.splitlines()) == 4, "four LF lines")
for asset in expected:
    assets.verify(bundle / asset, sums)

win = parts / "windows"
listing = win / "SHA256SUMS-windows.txt"
before = listing.read_bytes()
a, b = before.splitlines(keepends=True)
for label, wrong in [
    ("omission", a), ("duplicate", a + b + a), ("wrong case", before.replace(b"Setup", b"setup")),
    ("swapped digests", b[:64] + a[64:] + a[:64] + b[64:]), ("wrong hash", b"0" * 64 + before[64:]),
    ("CRLF", before.replace(b"\n", b"\r\n")), ("unexpected", a + b + a.replace(b"Setup", b"Bonus")),
]:
    listing.write_bytes(wrong)
    rejected(lambda: assets.merge(parts, tmp / "bad"), label)
listing.write_bytes(before)
extra = parts / "installer-unsigned"
extra.mkdir()
shutil.copy(win / "Libre-Terminal-Setup.exe", extra)
rejected(lambda: assets.merge(parts, tmp / "bad"), "unsigned duplicate")
exe = win / "Libre-Terminal-Setup.exe"
(extra / exe.name).unlink()
extra.rmdir()
exe.write_bytes(b"wrong bytes")
rejected(lambda: assets.merge(parts, tmp / "bad"), "changed asset")
exe.unlink()
rejected(lambda: assets.merge(parts, tmp / "bad"), "missing asset")
portable = bundle / "Libre-Terminal-Windows.zip"
renamed = tmp / "Libre-Terminal-Windows (1).zip"
shutil.copyfile(portable, renamed)
assets.verify(renamed, before)
assets.verify(bundle / "Libre-Terminal-Setup.exe", before)
mac = (parts / "macos/SHA256SUMS-macos.txt").read_bytes()
assets.verify(bundle / "Libre-Terminal-macOS.dmg", mac)
rejected(lambda: assets.verify(renamed, mac), "missing own entry", "Windows.zip")
rejected(lambda: assets.verify(renamed, before, complete=True), "incomplete combined manifest")
rejected(lambda: assets.verify(renamed, a + a), "duplicate historical entry")
rejected(lambda: assets.verify(renamed, b + a), "swapped historical lines")
rejected(lambda: assets.verify(renamed, before.replace(b"\n", b"\r\n")), "historical CRLF")
rejected(lambda: assets.verify(renamed, before[:-1]), "missing newline")
rejected(lambda: assets.verify(renamed, before.upper()), "wrong case")
rejected(lambda: assets.verify(renamed, before.replace(b"  ", b" ")), "wrong separator")
rejected(lambda: assets.verify(renamed, raw.replace(b"Setup", b"setup")), "wrong asset name")
rejected(lambda: assets.verify(renamed, b"".join(raw.splitlines(keepends=True)[1:])), "broken combined file")

with zipfile.ZipFile(portable, "w") as archive:
    archive.writestr("libre-terminal-main/README.md", "source")
rejected(lambda: assets.verify(portable, sums), "renamed source", "Source code")
rejected(lambda: assets.verify(tmp / "main.zip", sums), "source", "Libre-Terminal-Windows.zip")
sums.write_bytes(raw + raw.splitlines(keepends=True)[0])
rejected(lambda: assets.verify(bundle / "Libre-Terminal-Setup.exe", sums), "duplicate final line")

with mock.patch.object(assets.HTTPS, "open", side_effect=[
    io.BytesIO(b'{"tag_name":"v2.0.0"}'), io.BytesIO(raw)
]) as fetch:
    check(assets.release_sums("latest") == raw and fetch.call_count == 2, "one tag resolution and one checksum request")
    check(fetch.call_args.args[0].endswith("/download/v2.0.0/SHA256SUMS.txt"), "checksum pinned to resolved tag")

with mock.patch.object(assets.HTTPS, "open", side_effect=[io.BytesIO(mac), io.BytesIO(before),
                                                              io.BytesIO(b"x" * 4097), io.BytesIO(b"x" * 262145)]) as fetch:
    check(assets.release_sums("v1.6.9-macos.1") == mac, "historical prerelease")
    check(assets.release_sums("v1.9.0") == before, "historical two-line manifest")
    rejected(lambda: assets.release_sums("v1.9.0"), "oversized checksum response", "too large")
    rejected(lambda: assets.release_sums("latest"), "oversized metadata", "too large")
    rejected(lambda: assets.release_sums("v\u0662.0.0"), "non-ASCII tag")
    check(fetch.call_count == 4, "invalid tag rejected before network access")
rejected(lambda: assets.HTTPSOnly().redirect_request(None, None, 302, "", {}, "http://example.invalid/"), "downgrade")
workflow = (ROOT / ".github/workflows/installer.yml").read_text(encoding="utf8")
mac_build, _, smoke = workflow.partition("  macos-smoke:")
check(smoke and "sh install.sh" not in mac_build and "sh install.sh" in smoke and "needs: macos" in smoke,
      "only install from the already uploaded Mac artifact")
check("Contents/Resources/app" in smoke and "hdiutil attach" in smoke and "actions/checkout" not in smoke.split("  unix:")[0],
      "smoke tests exercise the mounted app payload")
check(re.search(r"signpath/github-action-submit-signing-request@[0-9a-f]{40}\b", workflow), "immutable signing action")
check(workflow.count("if: github.event_name == 'push' && startsWith(github.ref, 'refs/tags/v')") == 3,
      "signing steps are release-tag pushes only")
check(workflow.index("Get-AuthenticodeSignature") < workflow.index("partial windows") and "Status -ne 'Valid'" in workflow,
      "verify before hashing")
check("innosetup-6.5.4.exe" in workflow and "Get-FileHash" in workflow, "pinned compiler and digest")
check(r'\$HOME/Library' in (ROOT / "scripts/installer/build_macos_dmg.sh").read_text(encoding="utf8"), "literal runtime home")
merge_job = workflow.split("  merge-checksums:")[-1]
check("merge-multiple" not in workflow and merge_job.count("actions/download-artifact@v4") == 3,
      "only three named final artifacts are downloaded separately")
check("needs: [windows, macos, macos-smoke, unix]" in workflow and "sha256sum -c SHA256SUMS.txt" in workflow, "joined and independently verified")
check("installer-unsigned" not in workflow.split("  merge-checksums:")[-1], "never collect the signing input")
check("push:" in workflow and "branches:" not in workflow, "only tags trigger artifact builds on push")
done("test_release_assets")
