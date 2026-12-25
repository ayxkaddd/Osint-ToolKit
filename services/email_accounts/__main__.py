"""python -m services.email_accounts ... (see the package's docstring)."""
import asyncio
import sys

from .tools import _cli

if __name__ == "__main__":
    asyncio.run(_cli(sys.argv[1:]))
