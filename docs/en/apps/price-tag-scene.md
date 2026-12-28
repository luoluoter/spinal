# Change a product and let AI update the price tag

Switch drinks to compare the two screens. Prices come from your price list.

<script setup>
import PriceScene from '../../.vitepress/theme/PriceScene.vue'
import SignalDemo from '../../.vitepress/theme/SignalDemo.vue'
</script>

<PriceScene english />

<span id="_1-install-spinal" aria-hidden="true"></span>

## 1. Install Spinal {#install-spinal}

Send this to Codex or another AI tool with MCP support.

```text spinal-install-prompt
Install Spinal MCP from the current checkout of this repository, connect it to my AI agent, then find my connected devices and help me set up and bind the ones that are not ready yet.
```

<span id="_2-connect-the-devices-and-ask-the-ai-to-set-them-up" aria-hidden="true"></span>

## 2. Connect the devices and ask the AI to set them up {#connect-devices}

<SignalDemo english />

| Device | How to connect it |
| --- | --- |
| Camera and speaker | Start with your Mac’s built-in devices. To try the wireless camera in the demo, put a supported camera and the Spinal computer on a network where they can reach each other. |
| EE05 e-paper price tag | Power it on near a Bluetooth-capable Linux gateway. Keep a USB data cable handy so the AI can identify the device during first-time setup. |
| Remote display | Connect an LCD147 to the remote computer with a USB data cable. Use Ethernet to put that computer on a network that can reach Spinal. |

If the gateway or remote computer has yet to be registered, tell the AI which computers they are. Then send this prompt.

```text
Scan the devices I just connected. Identify my camera, speaker, EE05 price tag, and the LCD147 on the remote computer. If anything needs setup, tell me which device it is and what it needs, then set it up once I confirm the target. Check whether switching the tag to Bluetooth would affect a network connection in use. After I confirm, verify that the devices can take a photo, play an announcement, and update the displays.
```

To inspect the devices yourself, ask the AI to open Spinal’s **Nerve Links** page. Click **Scan links**, then click a device to see its status. If the setup list offers Restore binding, select an identified local USB device and confirm to reconnect it under its saved device ID. First-time firmware setup, gateway registration, and Bluetooth pairing are handled with the AI’s help. First-time pairing or camera access may require a confirmation on your system.

<span id="_3-swap-the-product-and-run-the-workflow" aria-hidden="true"></span>

## 3. Swap the product and run the workflow {#run-price-tag-workflow}

Start with a tag showing Latte. Put the iced Americano where the camera can see it, then send the AI your price list and request together.

```text
Load the price-tag Skill from the repository and run one product swap. The previous product was Latte. Price list: Latte ¥18.00, Iced Americano ¥15.90. Take a new photo with the camera we verified, identify the product, and look up its price. After confirming the swap, generate previews for both displays, then announce the new item and price on the speaker, update the EE05 over Bluetooth, wait for the tag refresh to complete, then update the remote LCD147. If you cannot identify the product, find a price, or reach a device, tell me where you stopped.
```

Check that both displays show **Iced Americano ¥15.90**. If the price tag has yet to confirm a refresh, ask the AI to read its status before retrying. Each request runs one check. Send the same prompt after the next product swap.

## Try with the devices you have {#try-with-available-devices}

With just a Mac, you can test capture, price lookup, and speech. Tell the AI, “Use Spinal’s Mac price-tag template to take a new photo, look up the item in this price list, and announce it on the Mac speaker. We can test the displays after I connect them.” Once each device is connected, ask the AI to check it.

| Step | What to look or listen for |
| --- | --- |
| Capture and lookup | The AI shows a new photo and identifies the matching item and price from your list. |
| Announcement | You hear the item and price on the speaker. |
| Price tag and remote display | Both displays show the same price. If the AI can only read device receipts, ask for each screen’s status and verify the image in person. |

[See the other app examples →](./)
