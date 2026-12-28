"""Verify the Android debug build's signed LCD147 packages with the MCP library."""
import copy
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

tool = Path(__file__).resolve().parent
mobile = tool.parents[1]
sys.path.insert(0, str(mobile.parents[1] / "spinal-cord/runtime"))
from app_library import AppLibrary

classes = mobile / "build/app/tmp/kotlin-classes/debug"
cache = Path(os.environ.get("GRADLE_USER_HOME", Path.home() / ".gradle"))
jars = sorted(cache.glob("caches/modules-2/files-2.1/org.jetbrains.kotlin/kotlin-stdlib/*/*/kotlin-stdlib-2*.jar"))
if not jars or not (classes / "org/body/body_mobile/PanelPackage.class").is_file():
    sys.exit("Build the debug APK first")

with tempfile.TemporaryDirectory() as directory:
    root = Path(directory)
    sample = root / "sample.elf"
    subprocess.run(["dart", str(tool / "sample.dart"), str(sample)], cwd=mobile, check=True)
    java = Path(os.environ["JAVA_HOME"]) / "bin/java" if "JAVA_HOME" in os.environ else "java"
    bundle = json.loads(subprocess.check_output(
        [java, "-cp", os.pathsep.join(map(str, (classes, jars[-1]))), tool / "PanelProbe.java", sample]))
    library = AppLibrary(root / "library")
    library.import_bundle(bundle)
    if library.export_bundle(bundle["id"]) != bundle:
        sys.exit("Package round trip changed its contents")
    for field, value in [("app", "spectrum"), ("firmware", "b" * 64), ("release", 43)]:
        altered = copy.deepcopy(bundle)
        altered["metadata"][field] = value
        try:
            AppLibrary(root / field).import_bundle(altered)
        except ValueError:
            continue
        sys.exit(f"Accepted changed {field}")
    print("LCD147 package verified. Rejected slot, firmware and release changes.")
