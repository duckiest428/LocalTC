"""The app's server ends at once, also with a page still connected to its events."""

import asyncio

from localtc.ui.server import AppServer, EventStream


def test_a_page_still_open_does_not_hold_up_closing():
    async def run() -> None:
        server = AppServer({}, EventStream())
        await server.start()
        reader, writer = await asyncio.open_connection("127.0.0.1", server.port)
        writer.write(b"GET /api/events HTTP/1.1\r\nHost: x\r\n\r\n")
        await reader.readuntil(b"\r\n\r\n")
        await asyncio.wait_for(server.close(), 2.0)
        await asyncio.wait_for(reader.read(), 2.0)  # (the page sees it end)
        writer.close()

    asyncio.run(run())
