"""Exercise the published command the same way a stdio harness launches it."""
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client


class EE05StdioCompatibilityTest(unittest.IsolatedAsyncioTestCase):
    async def test_legacy_tools_and_disconnected_device(self):
        sdk = Path(__file__).resolve().parents[2] / "sdk" / "py"
        with tempfile.TemporaryDirectory() as directory:
            target = str(Path(directory) / "missing-device")
            command = StdioServerParameters(
                command=sys.executable,
                args=["-m", "body.ee05_mcp", "--target", target],
                env={**os.environ, "PYTHONPATH": str(sdk)},
            )
            async with stdio_client(command) as (reader, writer):
                async with ClientSession(reader, writer) as session:
                    await session.initialize()
                    tools = {tool.name: tool for tool in (await session.list_tools()).tools}
                    self.assertTrue({"ee05_status", "ee05_display", "ee05_button_events"} <= tools.keys())
                    self.assertEqual(tools["ee05_display"].inputSchema["required"], ["image_path"])
                    for name in ("ee05_status", "ee05_button_events"):
                        reply = await session.call_tool(name, {})
                        self.assertFalse(reply.isError)
                        data = json.loads(reply.content[0].text)
                        self.assertFalse(data["online"])
                        if name == "ee05_button_events":
                            self.assertEqual((data["events"], data["dropped"]), ([], 0))
