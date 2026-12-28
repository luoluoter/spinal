# EE05 delta firmware updates

Starting with `0.5.29`, EE05 can download a signed patch over Wi-Fi. A board running `0.5.28` needs a full update first. Check for updates and confirm the target in **Firmware update** on the board or in the Android app. The board chooses the download method.

<PathSketch :steps="[
  ['wave', 'Download', 'Patch or full image'],
  ['lock', 'Verify', 'Inactive slot'],
  ['chip', 'Trial boot', 'Confirm build']
]" />

## Measured download size {#实测收益与选型}

<div class="byteplot">
  Full image <b>1,262,096 B</b>
  <div><i style="width:100%"></i></div>
  detools patch <b>53,755 B</b>
  <div><i style="width:4.26%"></i></div>
</div>

A host experiment reconstructed the exact `0.5.28` image from `0.5.27` with **95.7% fewer bytes**. Savings depend on the image pair. Device timing and peak memory still need measurement.

## How the board selects a patch {#发布和设备边界}

<span id="签名描述与基线识别" aria-hidden="true"></span>

The signed `WOT2` manifest authorizes the full image. An optional signed `WDP1` record binds a patch to that manifest, a specific base image and a patch digest. With no matching record, EE05 downloads the full image.

## Installation and fallback {#设备执行顺序}

1. Verify the running image against the signed base length and digest.
2. Read the active slot and stream the reconstructed bytes into the inactive slot. Check both the patch and the output image against their signed lengths and digests.
3. If patching fails and the network and manifest still allow it, try the full image once for the same target. If the connection stays down, keep the current version and retry after reconnecting.
4. Boot the candidate. Confirm it after the startup and network checks pass, or roll back.

## How to tell whether it worked {#回执与验收}

<span id="手机进度显示" aria-hidden="true"></span>

Progress counts downloaded bytes for the selected transfer. Switching to a full download changes the total. Wait for the same board to confirm the running build after reboot. Power loss, full-image fallback and rollback are part of the [hardware checks](./delivery-plan#异常与恢复).

<span id="复现主机测量" aria-hidden="true"></span>
<span id="全量传输分项计时" aria-hidden="true"></span>

[Host reproduction steps](/reference/ee05-delta-ota#复现主机测量) · [Full download timing](/reference/ee05-delta-ota#全量传输分项计时) (Chinese)
