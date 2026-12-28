# Developer guide

Start with one capability or app you can verify by itself.

| What do you want to build? | Start here | Verify before contributing |
| --- | --- | --- |
| Connect new hardware or an existing service | [Connect hardware and services](./hardware) | The instance can be discovered, a real call works, and failures return a clear status. |
| Combine existing devices | [Build a host app](./host-app) | The app starts, completes a task, and releases resources on exit. |
| Run an interaction directly on a device | [Build an on-device ELF](./elf) | The app is compatible, installs independently, starts, and stops. |

Record the hardware, connection, and versions you verified. Use placeholders in examples for deployment-specific addresses, credentials, and device IDs.
