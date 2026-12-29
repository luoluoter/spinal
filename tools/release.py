"""Assemble a public release on macOS. CI builds the clients, the local operator signs."""
import argparse
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
MOBILE = ROOT / "clients/mobile"
sys.path.insert(0, str(MOBILE / "tool"))
from app_update_manifest import certificates, package, release_info, sha256

APK = "Spinal-Android-arm64.apk"
DMG = "Spinal-macOS-universal.dmg"
SOURCE = "Spinal-source.zip"
VIDEO = "Spinal-60s.mp4"
PREVIEW_ID = "org.body.body_mobile.preview"


def require(ok, message):
    if not ok:
        raise ValueError(message)


def output(*args):
    return subprocess.check_output(args, cwd=ROOT, text=True).strip()


def run(*args):
    subprocess.run(args, cwd=ROOT, check=True)


def api(repo, path):
    return json.loads(output("gh", "api", f"repos/{repo}/{path}"))


def channel(site):
    url = urlsplit(site)
    require(url.scheme == "https" and url.hostname and url.username is None and not url.query
            and not url.fragment, "Expected an HTTPS Pages base URL")
    return site.rstrip("/") + "/downloads/"


def verify_run(run_info, workflow, revision):
    require(run_info["path"] == ".github/workflows/" + workflow and
            run_info["head_sha"] == revision and run_info["conclusion"] == "success"
            and run_info["head_branch"] == "main" and run_info["event"] in ("workflow_dispatch", "push"),
            f"Expected successful {workflow} for the selected public main commit")


def extract_artifact(archive, digest, filename, dest):
    require("sha256:" + sha256(archive) == digest, "Artifact digest differs from GitHub")
    with ZipFile(archive) as files:
        require(files.namelist() == [filename], f"Unexpected artifact contents for {filename}")
        with files.open(filename) as source, dest.open("xb") as sink:
            shutil.copyfileobj(source, sink)


def fetch_archive(repo, artifact, archive):
    endpoint = f"repos/{repo}/actions/artifacts/{artifact['id']}/zip"
    with archive.open("xb") as dest:
        try:
            subprocess.run(["gh", "api", endpoint], check=True, stdout=dest)
        except subprocess.CalledProcessError:
            # A failed redirect or interrupted CDN transfer can leave a partial ZIP.
            dest.seek(0)
            dest.truncate()
            subprocess.run(["gh", "api", endpoint], check=True, stdout=dest)


def clients(repo, run_id, revision, work):
    info = api(repo, f"actions/runs/{run_id}")
    verify_run(info, "clients.yml", revision)
    artifacts = api(repo, f"actions/runs/{run_id}/artifacts")["artifacts"]
    for platform, filename in (("android", "Spinal-unsigned.apk"), ("macos", "Spinal.dmg")):
        matches = [a for a in artifacts if not a["expired"] and a["name"] == f"{platform}-{revision}"]
        require(len(matches) == 1, f"Missing or ambiguous {platform} artifact")
        artifact, = matches
        archive = work / (platform + ".zip")
        fetch_archive(repo, artifact, archive)
        extract_artifact(archive, artifact["digest"], filename, work / filename)
        archive.unlink()


def sign_preview(apk, unsigned, tools, base, baseline):
    app, code, name = package(tools, unsigned)
    require(app == PREVIEW_ID, "Unexpected application ID")
    version = re.search(r"^version: (\S+)", (MOBILE / "pubspec.yaml").read_text(), re.M)[1]
    require(f"{name}+{code}" == version, "Preview does not match pubspec.yaml")
    manifest = output(tools / "aapt", "dump", "xmltree", unsigned, "AndroidManifest.xml")
    require(f'"{base}android.json"' in manifest, "Rebuild the unsigned preview with Pages updates enabled")
    require(subprocess.run([tools / "apksigner", "verify", unsigned], stderr=subprocess.DEVNULL).returncode != 0,
            "The CI preview must be unsigned")
    run(sys.executable, MOBILE / "tool/pi/check_apk.py", unsigned)
    run(tools / "apksigner", "sign", "--ks", os.environ["SPINAL_PREVIEW_KEYSTORE"],
        "--ks-pass", "file:" + os.environ["SPINAL_PREVIEW_PASSWORD_FILE"],
        "--ks-key-alias", "spinal-preview", "--v4-signing-enabled", "false", "--out", apk, unsigned)
    run(tools / "zipalign", "-c", "4", apk)
    metadata, _ = release_info(tools, apk, base + f"Spinal-{code}.apk", baseline)
    metadata["signerSha256"], = certificates(tools, apk)
    return metadata


def checksums(folder, names):
    return "".join(f"{sha256(folder / name)}  {name}\n" for name in sorted(names))


def stage_pages(folder, site, target):
    """Publish only the named, checked files. Avoid redirects in the Android update channel."""
    expected = (folder / "SHA256SUMS").read_text().splitlines()
    for name in (APK, "android.json", VIDEO):
        require(f"{sha256(folder / name)}  {name}" in expected, f"Release checksum mismatch for {name}")
    meta = json.loads((folder / "android.json").read_text())
    code = meta["versionCode"]
    require(type(code) is int and code > 0 and meta["applicationId"] == PREVIEW_ID and
            meta["size"] == (folder / APK).stat().st_size and meta["sha256"] == sha256(folder / APK) and
            meta["apk"] == channel(site) + f"Spinal-{code}.apk", "Release and site configuration differ")
    target.mkdir()
    shutil.copyfile(folder / APK, target / f"Spinal-{code}.apk")
    for name in ("android.json", VIDEO):
        shutil.copyfile(folder / name, target / name)


def assemble(args):
    repo = args.repo
    revision = api(repo, "commits/main")
    sha = revision["sha"]
    require(output("git", "rev-parse", "HEAD^{tree}") == revision["commit"]["tree"]["sha"]
            and not output("git", "status", "--porcelain", "--untracked-files=no"),
            "Local tracked sources must match the public tree. Never publish the local Git history.")
    ci = api(repo, f"actions/workflows/ci.yml/runs?branch=main&head_sha={sha}&event=push&per_page=1")
    require(bool(ci["workflow_runs"]), "Missing CI results")
    verify_run(ci["workflow_runs"][0], "ci.yml", sha)
    base = channel(api(repo, "pages")["html_url"])
    require(ROOT not in args.out.resolve().parents and not args.out.exists(), "Use a new output outside the repository")
    require(args.video.is_file() and args.video.stat().st_size, "Missing tour video")
    if args.publish:
        require(args.publish.is_file() and args.publish.read_text().strip(), "Missing release notes")
    require(re.fullmatch(r"v\d+\.\d+\.\d+", args.tag), "Expected a stable release tag")
    require(f"## Spinal {args.tag[1:]} " in (ROOT / "CHANGELOG.md").read_text(), "Missing release notes")
    privacy = [sys.executable, ROOT / "spinal-cord/check_deployment_privacy.py", args.hippocampus]
    with TemporaryDirectory(dir=args.out.parent) as temp:
        work = Path(temp)
        dist = work / "release"
        dist.mkdir()
        run(*privacy, "--export", dist / SOURCE)
        clients(repo, args.run, sha, work)
        run("hdiutil", "verify", work / "Spinal.dmg")
        (work / "Spinal.dmg").rename(dist / DMG)
        previous = output("gh", "release", "list", "-R", repo, "--exclude-drafts", "--exclude-pre-releases",
                          "--limit", "100", "--json", "tagName,isLatest", "--jq", ".[] | select(.isLatest) | .tagName")
        baseline = None
        if previous:
            run("gh", "release", "download", previous, "-R", repo, "--pattern", APK, "--dir", work)
            baseline = work / APK
        metadata = sign_preview(dist / APK, work / "Spinal-unsigned.apk", args.build_tools, base, baseline)
        run(*privacy, "--apk", dist / APK)
        (dist / "android.json").write_text(json.dumps(metadata, indent=2) + "\n")
        shutil.copyfile(args.video, dist / VIDEO)
        provenance = {"tag": args.tag, "commit": sha, "tree": revision["commit"]["tree"]["sha"],
                      "ci": ci["workflow_runs"][0]["id"], "clients": args.run}
        (dist / "release.json").write_text(json.dumps(provenance, indent=2) + "\n")
        names = [APK, DMG, SOURCE, VIDEO, "android.json", "release.json"]
        (dist / "SHA256SUMS").write_text(checksums(dist, names))
        stage_pages(dist, base.removesuffix("downloads/"), work / "downloads")
        dist.rename(args.out)
    print((args.out / "SHA256SUMS").read_text())
    if args.publish:
        run("gh", "release", "create", args.tag, "-R", repo, "--target", sha, "--latest",
            "--title", f"Spinal {args.tag} · Give your AI a body.", "--notes-file", args.publish,
            *(args.out / name for name in [*names, "SHA256SUMS"]))
        # The Pages environment may allow deployments only from main, not release tags.
        run("gh", "workflow", "run", "pages.yml", "--ref", "main", "-R", repo)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(required=True)
    local = commands.add_parser("assemble")
    local.add_argument("--repo", required=True)
    local.add_argument("--run", required=True, type=int, help="Successful clients.yml run ID")
    local.add_argument("--tag", required=True)
    for field in ("build-tools", "hippocampus", "video", "out"):
        local.add_argument("--" + field, required=True, type=Path)
    local.add_argument("--publish", type=Path, metavar="NOTES", help="Also publish with these reviewed release notes")
    local.set_defaults(action=assemble)
    site = commands.add_parser("pages")
    site.add_argument("--site", required=True)
    site.add_argument("--input", type=Path, required=True)
    site.add_argument("--output", type=Path, required=True)
    site.set_defaults(action=lambda a: stage_pages(a.input, a.site, a.output))
    args = parser.parse_args()
    args.action(args)


if __name__ == "__main__":
    main()
