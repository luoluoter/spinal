#!/usr/bin/env python3
"""Write an Android update manifest after verifying an APK can cover its baseline."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
from urllib.parse import urljoin, urlsplit


def package(build_tools, apk):
    output = subprocess.check_output([build_tools / "aapt", "dump", "badging", apk], text=True)
    return re.search(r"^package: name='([^']+)' versionCode='(\d+)' versionName='([^']+)'",
                     output, re.MULTILINE).groups()


def certificates(build_tools, apk):
    output = subprocess.check_output(
        [build_tools / "apksigner", "verify", "--print-certs", apk], text=True
    )
    return set(re.findall(r"^Signer #\d+ certificate SHA-256 digest: ([0-9a-f]{64})$",
                          output, re.MULTILINE))


def sha256(path):
    with path.open("rb") as stream:
        sha = hashlib.sha256()
        for chunk in iter(lambda: stream.read(65536), b""):
            sha.update(chunk)
    return sha.hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--build-tools", required=True, type=Path)
    parser.add_argument("--baseline", required=True, type=Path)
    parser.add_argument("--apk", required=True, type=Path)
    parser.add_argument("--url", required=True)
    parser.add_argument("--delta-dir", type=Path, help="Emit a patch from the previous version if it saves at least 20%")
    args = parser.parse_args()
    url = urlsplit(args.url)
    if url.scheme != "https" or not url.hostname or url.username is not None or url.fragment:
        parser.error("The APK URL must be HTTPS without embedded credentials or a fragment.")
    old_app, old_code, _ = package(args.build_tools, args.baseline)
    app, code, name = package(args.build_tools, args.apk)
    if old_app != app or int(code) <= int(old_code):
        parser.error("The candidate must keep the application ID and increase versionCode.")
    expected = certificates(args.build_tools, args.baseline)
    if not expected or expected != certificates(args.build_tools, args.apk):
        parser.error("The candidate APK does not match the baseline signing certificate.")
    size = args.apk.stat().st_size
    if not 1 <= size <= 256 * 1024 * 1024 or not 1 <= len(name) <= 48:
        parser.error("The candidate is outside the supported size or version-name limits.")
    release = {"applicationId": app, "version": name, "versionCode": int(code),
               "apk": args.url, "size": size, "sha256": sha256(args.apk)}
    if args.delta_dir and int(old_code) + 1 == int(code) and args.baseline.stat().st_size <= 256 * 1024 * 1024:
        from apk_delta import create_delta

        name = f"body-{old_code}-{code}.bdp"
        args.delta_dir.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=args.delta_dir) as patch:
            create_delta(args.baseline, args.apk, patch)
            patch.flush()
            path = Path(patch.name)
            patch_size = path.stat().st_size
            if patch_size * 5 <= size * 4:
                with (args.delta_dir / name).open("xb") as target:
                    with path.open("rb") as source:
                        shutil.copyfileobj(source, target)
                release["delta"] = {"format": "bdp1", "fromVersionCode": int(old_code),
                                    "baseSha256": sha256(args.baseline), "url": urljoin(args.url, name),
                                    "size": patch_size, "sha256": sha256(path)}
    print(json.dumps(release, indent=2))



if __name__ == "__main__":
    main()
