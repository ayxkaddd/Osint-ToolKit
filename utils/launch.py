"""``python main.py``: the server with options of ours. ``uvicorn main:app`` starts the same app."""
import argparse
import os
from collections.abc import Sequence
from typing import Optional


def run(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(prog="python main.py", description="Start the OSINT toolkit.")
    parser.add_argument("--host", default="127.0.0.1", help="address to listen on (default: %(default)s, this computer only)")
    parser.add_argument("--port", type=int, default=8000, help="port to listen on (default: %(default)s)")
    parser.add_argument("--debug", action="store_true",
                        help="also write debug.log, to attach to a bug report (keys and searched people are taken out)")
    parser.add_argument("--info", action="store_true", help="print the versions a bug report needs, and exit")
    args = parser.parse_args(argv)

    from utils import debug_log
    if args.info:
        print(debug_log.info(), end="")
        return 0
    if args.debug:
        os.environ[debug_log.ENV_FLAG] = "true"

    import uvicorn
    uvicorn.run("main:app", host=args.host, port=args.port)
    return 0
