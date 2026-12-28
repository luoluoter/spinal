"""Refresh the GLM usage dashboard via the shared Spinal Cord MCP."""

import argparse
import asyncio
import base64
from datetime import datetime
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path

from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

from render import display_data, render
from usage import UsageError, snapshot


async def refresh(endpoint, organ_id, png):
    arguments = {"organ_id": organ_id, "image_base64": base64.b64encode(png).decode("ascii")}
    async with streamable_http_client(endpoint) as (read, write, _):
        async with ClientSession(read, write) as session:
            await session.initialize()
            response = await session.call_tool("ee05_display", arguments)
    if response.isError:
        raise UsageError(response.content[0].text)
    result = response.structuredContent or json.loads(response.content[0].text)
    if result.get("refresh") != "complete":
        raise UsageError(result.get("error") or "EE05 未确认整屏刷新完成。")
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mcp", default="http://127.0.0.1:8767/mcp")
    target = parser.add_mutually_exclusive_group(required=True)
    target.add_argument("--organ-id", help="EE05 instance from list_organs")
    target.add_argument("--preview", type=Path, help="Save a PNG without calling MCP")
    parser.add_argument("--font", help="Override the Chinese font")
    parser.add_argument("--state", type=Path, help="Skip unchanged frames on scheduled runs")
    args = parser.parse_args()

    try:
        sample = snapshot()
        data = display_data(sample)
        # Exclude the printed timestamp from the change check so it cannot trigger a refresh.
        timestamp = datetime.fromisoformat(sample["updated_at"])
        frame = render(data, None, args.font)
        fingerprint = sha256(f"{args.mcp} {args.organ_id}".encode() + frame.tobytes()).hexdigest()
        if args.organ_id and args.state and args.state.exists():
            if args.state.read_text().strip() == fingerprint:
                print("画面未变，跳过刷屏。")
                return

        png = BytesIO()
        render(data, timestamp, args.font).save(png, format="PNG", optimize=True)
        if args.preview:
            args.preview.write_bytes(png.getvalue())
            return

        result = asyncio.run(refresh(args.mcp, args.organ_id, png.getvalue()))
        print(json.dumps({key: result.get(key) for key in ("nerve", "ticket", "refresh")}), flush=True)
        if args.state:
            pending = args.state.with_suffix(".tmp")
            pending.write_text(fingerprint + "\n")
            pending.replace(args.state)
    except (OSError, UsageError) as error:
        parser.exit(1, f"{error}\n")


if __name__ == "__main__":
    main()
