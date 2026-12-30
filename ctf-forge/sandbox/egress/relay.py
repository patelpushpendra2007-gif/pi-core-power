"""TCP relay for exactly one host and a fixed list of its ports.

usage: relay.py <target-ip> <port> [<port> ...]

The target IP is resolved and validated once by the backend, then pinned here,
so a DNS change later cannot redirect the sandbox somewhere else.
"""
import asyncio
import ipaddress
import sys

IDLE_SECONDS = 600


async def pump(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
    try:
        while data := await asyncio.wait_for(reader.read(65536), IDLE_SECONDS):
            writer.write(data)
            await writer.drain()
        if writer.can_write_eof():
            writer.write_eof()  # keep half-closed connections working
    except (OSError, asyncio.TimeoutError):
        writer.close()


async def serve(target_ip: str, port: int, slots: asyncio.Semaphore) -> asyncio.Server:
    async def handle(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        async with slots:
            try:
                up_r, up_w = await asyncio.wait_for(asyncio.open_connection(target_ip, port), 10)
            except (OSError, asyncio.TimeoutError) as exc:
                print(f"connect failed: {exc}", flush=True)
                writer.close()
                return
            await asyncio.gather(pump(reader, up_w), pump(up_r, writer))
            for w in (writer, up_w):
                w.close()

    return await asyncio.start_server(handle, "0.0.0.0", port)


async def main(target_ip: str, ports: list[int]) -> None:
    ipaddress.ip_address(target_ip)  # refuse names: nothing is resolved here
    slots = asyncio.Semaphore(64)
    servers = [await serve(target_ip, port, slots) for port in ports]
    print(f"relay ready -> {target_ip} {ports}", flush=True)
    await asyncio.gather(*(s.serve_forever() for s in servers))


if __name__ == "__main__":
    asyncio.run(main(sys.argv[1], [int(p) for p in sys.argv[2:]]))
