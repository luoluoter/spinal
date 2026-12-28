# Security · 安全问题

Report vulnerabilities privately through the hosting project's **Security → Report a vulnerability** if enabled. Otherwise contact a maintainer through a private channel on the hosting platform. If neither is available, open an issue requesting a private contact with no vulnerability details.

Include the affected revision, component, impact and a minimal reproduction using synthetic data. Never attach a live profile, private key, board identity, media recording or access token. If a credential was disclosed, revoke or rotate it at its issuer.

The local MCP endpoint assumes a trusted OS account. Profile IDs prevent accidental mix-ups and do not provide authentication. Keep MCP on loopback or behind authenticated transport. Do not publish a local MCP port directly. Treat adapters, applications, release sources and firmware as separate trust decisions. Back up before testing recovery on hardware.

See [profile boundaries](spinal-cord/HIPPOCAMPUS.md) and [board applications](port/ELF-APPS.md). Include the exact component version in a report; the main branch is the integration target.
