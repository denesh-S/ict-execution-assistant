"""Usage:
    python -m ictea run        # live: stream, alert, one-tap orders
    python -m ictea scan       # replay recent history and list the setups found
    python -m ictea accounts   # list accounts for MFFP_TRADE_KEY
"""
from __future__ import annotations

import argparse
import asyncio
import logging
import sys

from . import config
from .app import App
from .stream import StreamFatal


def main() -> None:
    ap = argparse.ArgumentParser(prog="ictea", description="ICT Execution Assistant companion for MyFundedPerps")
    ap.add_argument("command", choices=["run", "scan", "accounts"])
    ap.add_argument("--env", help="path to .env file (default: ./.env)")
    ap.add_argument("-v", "--verbose", action="store_true")
    args = ap.parse_args()
    for stream in (sys.stdout, sys.stderr):      # emoji / box characters on any Windows console
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass
    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.INFO,
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s", datefmt="%H:%M:%S")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("discord.client").setLevel(logging.ERROR)   # hides "voice not supported" noise

    app = App(config.load(args.env))

    async def go():
        try:
            if args.command == "run":
                await app.run()
            elif args.command == "scan":
                await app.scan()
            else:
                await app.list_accounts()
        finally:
            await app.close()

    try:
        asyncio.run(go())
    except StreamFatal as e:
        raise SystemExit(f"Market data error: {e}")
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
