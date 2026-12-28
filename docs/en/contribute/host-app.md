# Build a host app

Host apps can coordinate devices, provide a browser interface, or use host compute. Define the capabilities the app needs, how it detects completion, and how it returns device resources on exit.

## Save a completed workflow as an app {#save-a-workflow}

When a user asks to save a workflow, the agent can store its inputs, device roles, actions, and verification steps as an app. For a workflow that shows a product price on a shelf tag, pass the following arguments to `workflow_app_save`.

```json
{
  "app_id": "shelf-display",
  "expected_revision": 0,
  "workflow": {
    "name": "Show the shelf price",
    "purpose": "Display the confirmed price on the shelf tag",
    "inputs": {"product": "Product name", "price": "Unit price in yuan"},
    "slots": {"screen": {"kind": "ee05"}},
    "steps": [
      {"action": "Update the screen with the confirmed product and price", "verify": "Check the refresh ticket and completion status"}
    ]
  }
}
```

<ol class="doc-flow" aria-label="Host workflow app lifecycle">
  <li><strong>Save</strong><span>Keep the app ID and revision.</span></li>
  <li><strong>Prepare</strong><span>Find available devices and confirm the binding for this run.</span></li>
  <li><strong>Run and verify</strong><span>Check device receipts after each step. Read the run status after an interruption.</span></li>
  <li><strong>Edit or archive</strong><span>Use the current revision from the app list.</span></li>
</ol>

For the first run, use `workflow_app_prepare` with empty `bindings` to find candidates. After the user confirms a screen, run preparation again with `{"screen":"actual-organ-id"}`. To track interruptions and retries, create a run with `workflow_run_start`, call the device tools at each step, and record verified outcomes with `workflow_run_report`. Saving the workflow by itself sends no device actions.

Use `workflow_app_list` to read definitions and revisions. To edit, send the full updated definition and the current revision. To archive, send the current definition and revision with `archived: true`. For code that runs on the board, see [on-device ELF development](./elf).

## Example: the e-paper price tag

1. Find the online e-paper display by its registered identity.
2. Render the product name and price into an image.
3. Send the image to the target with `ee05_display` and verify that the refresh completed.

You can preview the renderer from the repository root with Python and Pillow.

```sh
python3 apps/price-tag/render.py 'Iced Americano' 15.90 /tmp/body-price-tag.png
```

Open the PNG to verify its text and layout. Then load `skills/price-tag/SKILL.md` in your agent and select an actual EE05. Save the refresh receipt and compare it to the physical screen.

## Verify before contributing

Keep workflow code and reproducible examples in the app directory. Use the shared MCP to discover and call devices, and read the current tool schemas before invoking them. Test how the app reports unavailable devices and resources already in use. For continuous interaction, reuse the device owner’s stream and document what happens when it disconnects and how the app releases its resources.
