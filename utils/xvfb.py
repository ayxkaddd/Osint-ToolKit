"""A private, invisible X display for a headed browser a check needs (Trip.com's bot defence
turns a headless one down). Starts its own ``Xvfb`` on a free display number and stops it
afterwards - never the app's own display or a desktop the operator is using.
"""
import asyncio
import contextlib
import random
import shutil
from pathlib import Path


class XvfbUnavailable(Exception):
    """No Xvfb binary on this machine."""


@contextlib.asynccontextmanager
async def private_display():
    """Yields ``":<n>"`` for a running Xvfb only this call knows about; kills it on exit."""
    binary = shutil.which("Xvfb")
    if not binary:
        raise XvfbUnavailable("Xvfb isn't installed")
    for _ in range(10):
        number = random.randint(100, 9999)
        if not Path(f"/tmp/.X{number}-lock").exists():
            break
    else:
        raise XvfbUnavailable("no free display number found")
    display = f":{number}"
    process = await asyncio.create_subprocess_exec(
        binary, display, "-screen", "0", "1280x800x24", "-nolisten", "tcp",
        stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL)
    try:
        for _ in range(40):
            if Path(f"/tmp/.X{number}-lock").exists():
                break
            await asyncio.sleep(0.1)
        yield display
    finally:
        process.terminate()
        with contextlib.suppress(Exception):
            await asyncio.wait_for(process.wait(), timeout=5)
