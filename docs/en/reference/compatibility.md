# Versions and compatibility

Start with the board model and the build it reports. These versions describe the source tree. For release availability and hardware checks, see [Release checks](./delivery-plan).

| Component | Source version | What to match |
| --- | --- | --- |
| Device protocol | 1.0.0 | C and Python protocol versions and the device handshake |
| Python SDK | 0.1.0 | Tested with Python 3.12. MCP needs extra dependencies |
| Android | 0.3.14+64 | Separate arm64 preview. Match package name, signing identity and increasing build number |
| macOS | 0.3.14+64 | macOS 12+, Apple silicon and Intel. Ad hoc signature, no notarization |
| Watcher | 0.3.0 | Standard and standalone voice builds have different capabilities |
| LCD147 | 0.2.1 | Board, app slot and build digest |
| EE05 | 0.5.36-rc1 | Four ELF slots and owner binding. Match the pilot build separately |
| XIAO Cam | 0.3.0 | Camera interface and partition layout |
| Sticky | 0.1.1 | Target board and peripheral configuration |
| XIAO Hand | 0.1.0 | Standalone prototype without an MCP driver |

## Which EE05 package should I use?

An EE05 app must match the running firmware and target slot. USB image selection orders versions as `0.5.35` → `0.5.36-rc1` → `0.5.36`. **Keep a pilot board on `0.5.36`** and choose a matching package. Use `examples/ee05_ink.py` to try the RC source baseline without a board.

Before writing firmware, check the device identity, signature, partition layout and USB recovery path. For [board apps](../contribute/elf), check the ABI, release number and publisher trust as well.

[Full Chinese reference](/reference/compatibility)
