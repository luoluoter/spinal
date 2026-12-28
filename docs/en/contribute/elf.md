# Build an on-device ELF

Use an on-device ELF when interaction needs to run close to the hardware or independently of the host. The firmware provides drivers, resource management, and an ELF loader. The app uses the ABI for its target board.

## Start with a working example

Start with `apps/watcher-message/` to send periodic messages from a Watcher. For a display example, `apps/spectrum/board/` draws a live spectrum on an LCD147. See `port/ELF-APPS.md` for compatibility and publishing steps.

<ol class="doc-flow" aria-label="On-device app lifecycle">
  <li><strong>1. Build and sign</strong><span>Match the board, firmware ABI, and publisher trusted by the device</span></li>
  <li><strong>2. Install</strong><span>The board verifies the staged package, signature, digest, and compatibility</span></li>
  <li><strong>3. Activate</strong><span>Firmware mounts the ELF and allocates its declared resources</span></li>
  <li><strong>4. Stop and release</strong><span>Confirm that the next app can use the resources</span></li>
</ol>

Use `board_app` or the supported UI flow to check compatibility, install, and activate. Use `board_app_report(organ_id)` to read live state after installing. Check the expected output after activation, such as a heartbeat message or a display that reacts to sound. If a control request times out, read the boot ID, app generation, and current state before deciding whether to retry.

Verify publisher trust on the **target board** using the public key fingerprint and authorization generation. Keep the private key in the release environment. A game logic change typically only needs a new ELF. Changes to capture drivers, the loader, or recovery entry points require firmware changes. See [the Spectrum example](../apps/).

## Distribute through the App Library {#distribute-through-the-app-library}

1. Use `app_publish.py publish` to create a signed `<item-id>.spinalapp` from the ELF. Set the target board, firmware compatibility value, and increasing release number.
2. Run `app_publish.py index` with the same signing key to create `index.json`. Host it alongside the signed packages in an HTTPS directory. Give the deployer the public key fingerprint through a separate channel so they can verify it before adding the source and fingerprint to the local `app-release-sources.json`.
3. Browse versions in the App Library or ask the agent to verify and list the catalog with `app_release_list`. After you select a release, `app_library_fetch` takes the selected release number. If the version changes, refresh the catalog and choose again.
4. Run `app_library_check` for the specific target organ. Once the user confirms the device and check result, pass the returned confirmation to `app_library_install`, then check board status and the first frame.
