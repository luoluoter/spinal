# Connect devices across networks

Start with [Quick Start](../guide/quickstart) for a local device. If the hardware is elsewhere, select a connection below to see where the gateway runs.

<PathSketch selectable :steps="[
  ['usb', 'Wired host', 'LAN + USB', 'Plug the device into a computer on the LAN. That computer holds the USB session and Spinal reaches it over the network.'],
  ['wave', 'Two interfaces', 'LAN + Wi-Fi', 'Use Ethernet for the LAN and a separate wireless interface for the device network. Forward only the services you need.'],
  ['cloud', 'Public relay', 'HTTPS', 'An authorized client can query an awake Watcher, check for an update or request a specific version through the relay.']
]" />

**Publishing firmware only?** Host signed manifests and packages on a static HTTPS site. Users check for updates on the device. Remote commands and live receipts require an active connection.

Keep host aliases, credentials and deployment settings in your private profile. See [Connect hardware](./hardware) and [Architecture](../reference/architecture).

## Transfer a device or revoke access {#transfer}

Before handing over hardware, check each permission separately.

| Action | Effect |
| --- | --- |
| Disable the connection locally | This computer stops using the relay. Other clients can still use their tokens. |
| Revoke the operator token | Clients sharing that token lose access. The relay cancels queued commands. Dispatched commands may still run. |
| Clear app ownership | Apps authorized by the previous owner lose permission. Official apps, saved networks, local content and cloud credentials remain. |

Device reporting and USB signing use separate credentials. Review those, rotate deployment credentials and remove personal data before transfer. Check the recovery path before resetting an EE05.

[Full deployment and revocation guide in Chinese](/contribute/advanced)
