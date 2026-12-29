"""Build and verify the four public downloads. Python 3.12, standard library.

  python scripts/installer/release_assets.py verify FILE [--sums SHA256SUMS.txt]
  python scripts/installer/release_assets.py verify FILE --tag v2.0.0

Use the checksum file beside FILE by default. With --tag latest, resolve a
single release first and download its checksum file by the exact tag.
"""

import argparse
import hashlib
import io
import json
import re
import shutil
import sys
import tarfile
import urllib.request
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PORTABLE = "Libre-Terminal-Windows.zip"
PORTABLE_FILES = ("Install.cmd", "Start.cmd", "READ-ME-FIRST.txt", "BUILD-INFO.json")
GROUPS = {
    "windows": ("Libre-Terminal-Setup.exe", PORTABLE),
    "macos": ("Libre-Terminal-macOS.dmg",),
    "unix": ("Libre-Terminal-Unix.tar.gz",),
}
NAMES = sorted(name for group in GROUPS.values() for name in group)
SUMS = "SHA256SUMS.txt"
REPO = "samlazs/libre-terminal"


def digest(path):
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


def manifest(files):
    return "".join(f"{digest(path)}  {name}\n" for name, path in sorted(files.items())).encode("ascii")


def require_entries(folder, expected, directories=False):
    entries = list(folder.iterdir())
    if (set(p.name for p in entries) != set(expected)
            or any(p.is_symlink() or not (p.is_dir() if directories else p.is_file()) for p in entries)):
        raise ValueError(f"{folder}: expected exactly {sorted(expected)}, got {sorted(p.name for p in entries)}")


def check_download(path):
    name = re.sub(r" \([0-9]+\)(?=\.zip$)", "", path.name)
    if name not in NAMES:
        if path.suffix.lower() == ".zip":
            raise ValueError(f"Choose {PORTABLE} from release assets. GitHub Source code (zip) is not the portable app.")
        raise ValueError(f"Unknown release asset: {path.name}")
    if not path.is_file() or path.stat().st_size == 0:
        raise ValueError(f"Missing or empty {path.name}")
    if name == PORTABLE:
        with zipfile.ZipFile(path) as archive:
            if not all("Libre-Terminal/" + name in archive.namelist() for name in PORTABLE_FILES):
                raise ValueError(f"Missing portable files. Download {PORTABLE}, not GitHub Source code (zip).")

    return name


def entries(data, complete=False):
    result = {}
    for line in data.splitlines(keepends=True):
        match = re.fullmatch(rb"([0-9a-f]{64})  ([\w.-]+)\n", line)
        if not match:
            raise ValueError("Malformed SHA256SUMS.txt line")
        checksum, name = (v.decode("ascii") for v in match.groups())
        if name not in NAMES or name in result:
            raise ValueError(f"Duplicate or unknown checksum: {name}")
        result[name] = checksum
    # 1.x shipped Windows and Mac separately. Never accept a truncated new bundle.
    if list(result) != NAMES and (complete or tuple(result) not in (GROUPS["windows"], GROUPS["macos"])):
        raise ValueError("Incomplete or out-of-order SHA256SUMS.txt")
    return result


def verify(path, sums, *, complete=False):
    name = check_download(path)
    checksums = entries(sums.read_bytes() if isinstance(sums, Path) else sums, complete)
    if name not in checksums:
        raise ValueError(f"No checksum for {name} in this release")
    if digest(path) != checksums[name]:
        raise ValueError(f"SHA-256 mismatch for {name}")


def partial(platform, folder):
    names = GROUPS[platform]
    files = {name: folder / name for name in names}
    for path in files.values():
        check_download(path)
    target = folder / f"SHA256SUMS-{platform}.txt"
    target.write_bytes(manifest(files))
    print(target.read_text(encoding="ascii"), end="")


def merge(parts, bundle):
    # Reject unexpected names (including a second, unsigned installer) before any flattening.
    require_entries(parts, GROUPS, directories=True)
    files = {}
    for platform, names in GROUPS.items():
        folder = parts / platform
        sums = folder / f"SHA256SUMS-{platform}.txt"
        require_entries(folder, [*names, sums.name])
        group = {name: folder / name for name in names}
        if files.keys() & group.keys() or sums.read_bytes() != manifest(group):
            raise ValueError(f"Duplicate asset or invalid {sums.name}")
        files.update(group)
    bundle.mkdir(parents=True, exist_ok=False)
    for name, path in files.items():
        shutil.copyfile(path, bundle / name)
    sums = bundle / SUMS
    sums.write_bytes(manifest(files))
    require_entries(bundle, [*NAMES, SUMS])
    for name in NAMES:
        verify(bundle / name, sums, complete=True)


def build_unix(folder):
    sys.path.insert(0, str(ROOT / "scripts"))
    import project_check as pc

    rels = [rel for rel in pc.publishable_files(ROOT)
            if rel.suffix not in (".cmd", ".ps1") and rel.name not in (".gitignore", ".gitattributes", "ruff.toml")
            and not rel.as_posix().startswith(("scripts/tests/", "scripts/installer/", "docs/", ".github/"))]
    info = pc.build_info(ROOT, rels)
    if info["uncommitted_files"] != []:
        raise ValueError("Build the Unix archive from a clean checkout")
    folder.mkdir(parents=True, exist_ok=True)
    with tarfile.open(folder / GROUPS["unix"][0], "w:gz") as archive:
        for rel in rels:
            src = ROOT / rel
            if src.is_symlink():
                raise ValueError(f"Unexpected symlink: {rel}")
            item = archive.gettarinfo(str(src), arcname="Libre-Terminal/" + rel.as_posix())
            item.uid = item.gid = 0
            item.uname = item.gname = ""
            item.mode = 0o755 if rel.suffix == ".sh" else 0o644
            with src.open("rb") as file:
                archive.addfile(item, file)
        data = json.dumps(info).encode("utf8")
        item = tarfile.TarInfo("Libre-Terminal/" + pc.RELEASE_BUILD_FILE)
        item.size = len(data)
        archive.addfile(item, io.BytesIO(data))
    partial("unix", folder)


class HTTPSOnly(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not newurl.lower().startswith("https://"):
            raise ValueError("Release lookup refused a non-HTTPS redirect")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


HTTPS = urllib.request.build_opener(HTTPSOnly())


def fetch(url, limit):
    with HTTPS.open(url, timeout=20) as response:
        data = response.read(limit + 1)
    if len(data) > limit:
        raise ValueError("Release response too large")
    return data


def release_sums(tag):
    if tag == "latest":
        data = fetch(f"https://api.github.com/repos/{REPO}/releases/latest", 256 * 1024)
        tag = json.loads(data)["tag_name"]
    if not isinstance(tag, str) or not re.fullmatch(r"v[0-9]+(?:\.[0-9]+){1,3}(?:-[a-zA-Z0-9][a-zA-Z0-9.-]*)?", tag):
        raise ValueError("Expected an exact release tag like v2.0.0")
    url = f"https://github.com/{REPO}/releases/download/{tag}/{SUMS}"
    print(f"Checking against {url}")
    data = fetch(url, 4096)
    entries(data, complete=not tag.startswith("v1."))
    return data


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="action", required=True)
    part = commands.add_parser("partial")
    part.add_argument("platform", choices=GROUPS)
    part.add_argument("folder", type=Path)
    join = commands.add_parser("merge")
    join.add_argument("parts", type=Path)
    join.add_argument("bundle", type=Path)
    commands.add_parser("unix").add_argument("folder", type=Path)
    check = commands.add_parser("verify")
    check.add_argument("file", type=Path)
    source = check.add_mutually_exclusive_group()
    source.add_argument("--sums", type=Path)
    source.add_argument("--tag")
    args = parser.parse_args()
    try:
        if args.action == "partial":
            partial(args.platform, args.folder)
        elif args.action == "merge":
            merge(args.parts, args.bundle)
        elif args.action == "unix":
            build_unix(args.folder)
        else:
            check_download(args.file)
            verify(args.file, release_sums(args.tag) if args.tag else args.sums or args.file.with_name(SUMS))
            print(f"Verified SHA-256 for {args.file.name}")
    except (OSError, KeyError, ValueError, zipfile.BadZipFile) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
