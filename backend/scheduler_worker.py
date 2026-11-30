import asyncio
import signal

from scheduler import data_updater


async def run():
    stop = asyncio.Event()
    for name in (signal.SIGTERM, signal.SIGINT):
        signal.signal(name, lambda *_: stop.set())
    data_updater.start()
    try:
        await stop.wait()
    finally:
        data_updater.stop()


if __name__ == "__main__":
    asyncio.run(run())
