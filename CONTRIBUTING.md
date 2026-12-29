# Contributing to Spinal · 参与开发

Start with [Agent instructions](AGENTS.md) or the [code map](docs/contribute/codebase.md). English and Chinese submissions are welcome.

| Goal | Entry | Evidence |
| --- | --- | --- |
| Connect a device or service | [Adapter contract](spinal-cord/CAPABILITY-CONTRACT.md) | Describe, invoke and show the response when unavailable |
| Add an app | [App index](apps/README.md) | Target, compatible build, first output and cleanup |
| Extend a board | [Firmware guide](port/README.md) | Build log, identity, recovery path and hardware test status |
| Change a public API | [Protocol](core/PROTOCOL.md) | Old client compatibility or a migration note |

## Local checks

Run from a clean checkout with Python 3.12, CMake and a C compiler. Use a virtual environment.

```sh
python3 -m pip install -e '.[service,mcp,provision]'
make verify
```

The default checks use simulated data. Run hardware tests only on an identified test device. Document the version, expected output and observed result separately. Use fictional hostnames, test addresses and dummy credentials in fixtures. Keep personal profiles outside the tree.

Keep guides and Skills aligned with current behavior. Replace obsolete steps in place, keep reproducible benchmarks with their conditions, and leave session notes and live topology in the private profile. Use Git history for superseded drafts.

Send one focused pull request with the user-visible change, tests, compatibility impact and any remaining manual checks. Run the matching jobs in [CI](.github/workflows/ci.yml). Update the bilingual entry points when onboarding changes. Preserve third-party licenses and add attribution for new assets.

Read [community guidelines](CODE_OF_CONDUCT.md) and [security reporting](SECURITY.md) before filing an issue.

## App ownership

Keep personal projects under the active profile's `app-projects/` directory. Use `python3 spinal-cord/runtime/app_projects.py new my-app` to start one. Register reviewed public projects in [apps/projects.json](apps/projects.json) and update the [app guide](docs/apps/ownership.md). The export and runtime release checks reject undeclared app directories and private project metadata. Signing and distributing a board app is a separate release step.

## Preparing a public snapshot

1. Review the proposed tree, [third-party notices](THIRD_PARTY_NOTICES.md) and release permissions. Use a clean index matching the reviewed commit. Keep private deployment data and release credentials outside the repository.
2. Run `make verify`. Run `python3 spinal-cord/check_deployment_privacy.py --generic --check-install` to test the installer on a temporary ZIP without Git history. This exercises the same export path as a local release. For a source-only ZIP, run `python3 spinal-cord/check_deployment_privacy.py "$SPINAL_PROFILE_DIR/hippocampus" --export ../Spinal-Source.zip` with the actual private profile directory set. This scans the Git index, including bundled archives and the unprovisioned EE05 SDK, and prints the ZIP’s SHA-256 digest. Use a private deployment directory for this export. Keep the digest next to the ZIP. Review the result for information the automated rules cannot detect.
3. Extract the ZIP into an empty folder. From the original checkout, run `python3 spinal-cord/check_deployment_privacy.py "$SPINAL_PROFILE_DIR/hippocampus" --verify-copy ../Spinal-Source` with the extracted folder’s path to compare every file against the checked index. Open that folder in your editor. Test `START.html` offline, then run `python3 spinal-cord/install.py --check` online. For a first public import, use the reviewed snapshot without private remotes, commit history, build outputs or local configuration.
4. After the public repository is available, enable GitHub Actions as the Pages source. Run **Publish documentation** manually from `main`. Check the demo and the installation prompt in both languages against the public repository URL.

## Publishing the preview clients

1. With Pages enabled, run `gh workflow run clients.yml --ref main -f updates=true` in the public repository. Record its run ID. The Android preview embeds this site's HTTPS update manifest. The unsigned CI artifact cannot install on a phone. Keep the preview signing identity separate from the pilot app and board firmware.
2. On the release Mac, keep the PKCS12 keystore (alias `spinal-preview`) and its password file outside the repository. Set `SPINAL_PREVIEW_KEYSTORE` and `SPINAL_PREVIEW_PASSWORD_FILE` to their paths. Keep a secure backup for future updates. Set `BUILD_TOOLS` to the Android SDK build-tools directory, and `SPINAL_PROFILE_DIR` to the private profile checked for leaks.
3. Prepare an original silent 60-second MP4 demo, a changelog entry and release notes. Run the following from the clean tree with GitHub CLI authenticated. Use a new output directory outside the repository.

```sh
python3 tools/release.py assemble --repo "$PUBLIC_REPO" --run "$RUN_ID" --tag "$TAG" \
  --build-tools "$BUILD_TOOLS" --hippocampus "$SPINAL_PROFILE_DIR/hippocampus" \
  --video "$TOUR" --out "$OUTPUT"
```

4. Review the files and run `shasum -a 256 -c SHA256SUMS` in the output folder. Assembly checks the public commit, CI, artifact digests, preview identity, baseline signature and increasing Android version code. The first release establishes the baseline. For a reviewed release, pass `--publish "$NOTES"` during assembly, or publish the seven files with GitHub CLI, targeting the public commit recorded in `release.json`.
5. The `--publish` option starts **Publish documentation** on `main` after release. For a manual release, use `gh workflow run pages.yml --ref main` in the public repository. The workflow verifies checksums and serves only the tour, update manifest and versioned APK under `downloads/`. Check the public links without signing in. The APK and its manifest must resolve on the same HTTPS origin without redirects. Record phone installation and hardware tests separately.
