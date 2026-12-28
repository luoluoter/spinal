#!/usr/bin/env python3
# /// script
# requires-python = ">=3.9"
# dependencies = ["ds-store==1.3.3", "mac-alias==2.2.2"]
# ///
"""Create a local drag-to-install DMG without signing or controlling Finder.

uv run --script tool/macos/package.py build/macos/Build/Products/Release/Spinal.app Spinal.dmg
Running with plain python3 also works, with the default Finder layout when
ds-store and mac-alias are unavailable.
"""

import argparse
import os
import plistlib
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path


def run(*args):
    subprocess.run(args, check=True)


def set_layout(work, volume, bundle):
    try:
        from ds_store import DSStore
        from mac_alias import Alias
    except ImportError:
        print("Using the default Finder layout. For the custom layout, run with uv run --script.")
        return

    background = volume / ".background.tiff"
    run("/usr/bin/swift", Path(__file__).with_name("artwork.swift"), "background", work)
    run("/usr/bin/tiffutil", "-cathidpicheck", work / "installer.png", work / "installer@2x.png",
        "-out", background)
    alias = Alias.for_file(str(background))
    # Keep the private build path out of the distributed Finder metadata.
    alias.volume.posix_path = b"/Volumes/Spinal"
    with DSStore.open(str(volume / ".DS_Store"), "w+") as store:
        store["."]["vSrn"] = ("long", 1)
        store["."]["icvl"] = (b"type", b"icnv")
        store["."]["bwsp"] = {
            "WindowBounds": "{{140, 130}, {640, 400}}",
            "ShowStatusBar": False, "ShowTabView": False, "ShowPathbar": False,
            "ShowToolbar": False, "ShowSidebar": False, "ContainerShowSidebar": False,
            "PreviewPaneVisibility": False, "SidebarWidth": 0,
        }
        store["."]["icvp"] = {
            "viewOptionsVersion": 1, "backgroundType": 2, "backgroundImageAlias": alias.to_bytes(),
            "iconSize": 92.0, "textSize": 13.0, "labelOnBottom": True,
            "showIconPreview": True, "showItemInfo": False, "arrangeBy": "none",
            "gridSpacing": 100.0, "gridOffsetX": 0.0, "gridOffsetY": 0.0,
            "scrollPositionX": 0.0, "scrollPositionY": 0.0,
        }
        store[bundle]["Iloc"] = (160, 224)
        store["Applications"]["Iloc"] = (480, 224)


def detach(volume):
    # Spotlight can keep a new volume busy briefly. Only detach our private mount.
    for attempt in range(3):
        try:
            run("/usr/bin/hdiutil", "detach", volume)
            return
        except subprocess.CalledProcessError:
            if attempt == 2:
                raise
            time.sleep(1)


def package(app, target):
    # A Dart-only incremental build can leave the old App.framework digest
    # in the outer signature. Never ship that bundle or re-sign it silently.
    run("/usr/bin/codesign", "--verify", "--deep", "--strict", "--all-architectures", app)
    size = sum(path.lstat().st_size for path in app.rglob("*"))
    work = Path(tempfile.mkdtemp(dir=target.parent, prefix=".spinal-"))
    volume = work / "volume"
    writable, result = work / "stage.dmg", work / "result.dmg"
    try:
        run("/usr/bin/hdiutil", "create", "-size", f"{64 + (size * 3 // 2) // (1024 * 1024)}m",
            "-fs", "HFS+", "-volname", "Spinal", writable)
        run("/usr/bin/hdiutil", "attach", "-nobrowse", "-noautoopen", "-mountpoint", volume, writable)
        try:
            run("/usr/bin/ditto", "--noqtn", app, volume / app.name)
            run("/usr/bin/codesign", "--verify", "--deep", "--strict", "--all-architectures",
                volume / app.name)
            (volume / "Applications").symlink_to("/Applications")
            icon = app / "Contents/Resources/AppIcon.icns"
            if icon.is_file() and Path("/usr/bin/SetFile").exists():
                shutil.copyfile(icon, volume / ".VolumeIcon.icns")
                run("/usr/bin/SetFile", "-a", "C", volume)
            set_layout(work, volume, app.name)
        finally:
            detach(volume)

        run("/usr/bin/hdiutil", "convert", writable, "-format", "UDZO", "-imagekey", "zlib-level=9",
            "-o", result)
        run("/usr/bin/hdiutil", "verify", result)
        os.link(result, target)  # Same filesystem. Never replace an existing artifact.
    finally:
        if not volume.is_mount():
            shutil.rmtree(work)
        else:
            print(f"Mount still active. Retained working directory {work}", file=sys.stderr)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("app", type=Path)
    parser.add_argument("dmg", type=Path)
    args = parser.parse_args()
    if sys.platform != "darwin":
        parser.error("Build this disk image on macOS.")
    app = args.app.resolve()
    target = args.dmg.absolute()
    if app.suffix != ".app" or not (app / "Contents/Info.plist").is_file():
        parser.error("Expected a built .app bundle.")
    with (app / "Contents/Info.plist").open("rb") as plist:
        name = plistlib.load(plist).get("CFBundleExecutable")
    if not name or not (app / "Contents/MacOS" / name).is_file():
        parser.error("App executable missing.")
    if target.suffix != ".dmg" or app in target.resolve().parents or os.path.lexists(target):
        parser.error("Choose a new .dmg file outside the application bundle.")
    target.parent.mkdir(parents=True, exist_ok=True)
    package(app, target.resolve())
    print(target)


if __name__ == "__main__":
    main()
