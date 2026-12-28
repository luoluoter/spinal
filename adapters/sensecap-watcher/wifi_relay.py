"""Forward the Watcher TCP stream from its Wi-Fi hotspot to the body adapter."""
import argparse
import asyncio


async def pump(reader, writer):
    while data := await reader.read(8192):
        writer.write(data)
        await writer.drain()


async def relay(reader, writer, target, port):
    upstream = None
    try:
        source, upstream = await asyncio.wait_for(asyncio.open_connection(target, port), 4)
        transfers = {asyncio.create_task(pump(reader, upstream)),
                     asyncio.create_task(pump(source, writer))}
        _, pending = await asyncio.wait(transfers, return_when=asyncio.FIRST_COMPLETED)
        for task in pending:
            task.cancel()
        await asyncio.gather(*transfers, return_exceptions=True)
    except (OSError, TimeoutError):
        pass
    finally:
        for stream in (writer, upstream):
            if stream:
                stream.close()
                try:
                    await stream.wait_closed()
                except OSError:
                    pass


async def serve(bind, target, port):
    server = await asyncio.start_server(
        lambda r, w: relay(r, w, target, port), bind, port, limit=16384, backlog=4)
    async with server:
        await server.serve_forever()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("bind")
    parser.add_argument("target")
    parser.add_argument("--port", type=int, default=7788)
    args = parser.parse_args()
    asyncio.run(serve(args.bind, args.target, args.port))
