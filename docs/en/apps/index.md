# App examples

These examples show three ways to use Spinal: an agent calls a device once, a host app handles ongoing interactions, or an app runs directly on a board.

## Personal and official apps

Ask your agent to make a personal copy before editing. The MCP tool `app_project_list` distinguishes `personal:` from `official:` source projects. Use `app_library_list` for packages and `app_release_list` for configured signed catalogs.

From a full checkout or a clean source ZIP, run `python3 spinal-cord/runtime/app_projects.py new my-calendar --from ee05-calendar`. Use `path my-calendar` to locate it and `status my-calendar` to compare its starting point with the current official source. Updates leave your copy intact. Use an encrypted profile backup to keep personal source, metadata and private notes. The portable JSON export omits them. Two projects may still target the same device slot. Check before installing.

## Change a product and sync its price

[Build the price-tag scenario](./price-tag-scene). Identify a new product with a wireless camera and look up its price, then announce the change, refresh a Bluetooth price tag, and update a remote display.

## EE05 price tag · One MCP call

With the price-tag Skill loaded, ask the agent to “Change the iced Americano price to ¥15.90.” It renders a PNG, finds the registered EE05, and calls `ee05_display`.

<figure>
  <img class="case-image" src="../../apps/assets/price-reference.png" alt="Rendered EE05 price tag for an iced Americano priced at ¥15.90">
  <figcaption>This rendered price tag was used in physical display tests.</figcaption>
</figure>

**Requirements** A connected EE05 and a reachable gateway. **Check the result** Look for a fresh refresh receipt with status `complete`, then compare it with the price on the display. You can preview the image before connecting a screen. See [Build a host app](../contribute/host-app).

## Otter Post · Ongoing interaction on a host

With the Otter Post Skill loaded, ask the agent to “Start Otter Post.” Start in a browser. An LCD147 can show the scene, and a connected EE05 can receive task-completion or help-request summaries.

<ol class="doc-flow" aria-label="Otter Post message flow">
  <li><strong>1. Agent</strong><span>Submits a task event with pet_task</span></li>
  <li><strong>2. Otter Post</strong><span>The host tracks tasks and renders the scene</span></li>
  <li><strong>3. Browser and devices</strong><span>View the scene in a browser or on supported displays</span></li>
</ol>

**Requirements** Spinal and a browser. Physical interaction requires the corresponding devices. Touch-to-talk also needs transcription and chat backends. **Source** `apps/pet/`, with `apps/pet/start.py` as the launcher.

## Spectrum · Run on the board

Start Spectrum on an LCD147 and clap once. The board samples sound and draws the spectrum locally. The host handles installation and app switching.

<ol class="doc-flow" aria-label="Installing and running Spectrum">
  <li><strong>1. Host</strong><span>Sends a signed package for the target board</span></li>
  <li><strong>2. Firmware</strong><span>Verifies and loads the ELF</span></li>
  <li><strong>3. Spectrum</strong><span>Samples the microphone and draws the spectrum</span></li>
</ol>

**Requirements** LCD147 firmware with Spectrum support and a matching package. **Check the result** Confirm that the board reports `spectrum` as active, then watch the display react to sound. See [Build an on-device ELF](../contribute/elf).

For more examples and requirements, see `apps/README.md` in the repository.
