"""Usage:
    python -m ictea run        # live: stream, alert, one-tap orders
    python -m ictea scan       # replay recent history and list the setups found
    python -m ictea accounts   # list accounts for MFFP_TRADE_KEY
    python -m ictea backtest   # test the rules on months of history (see --help)
    python -m ictea test-alert # send a TEST alert with buttons to Discord/Telegram (never trades)
    python -m ictea test-order # SANDBOX only: place + cancel a tiny bracket order that cannot fill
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
    ap.add_argument("command", choices=["run", "scan", "accounts", "backtest", "test-alert", "test-order"])
    ap.add_argument("--env", help="path to .env file (default: ./.env)")
    ap.add_argument("-v", "--verbose", action="store_true")
    bt = ap.add_argument_group("backtest options")
    bt.add_argument("--days", type=int, default=60, help="days of history (default 60)")
    bt.add_argument("--symbols", help="override SYMBOLS, e.g. BTC,ETH,NAS100")
    bt.add_argument("--set", action="append", default=[], metavar="KEY=VALUE",
                    help="change a rule, e.g. --set stop_mode=fvg --set bias=trend (repeatable)")
    bt.add_argument("--compare", action="store_true", help="compare a set of rule variations side by side")
    bt.add_argument("--csv", help="save every trade to this CSV file")
    bt.add_argument("--venue", action="append", default=[], metavar="SYMBOL=PROVIDER",
                    help="use another venue's data, e.g. --venue SP500=ostium (repeatable)")
    bt.add_argument("--no-trades", action="store_true", help="hide the per-trade list")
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

    cfg = config.load(args.env)
    if args.symbols:
        cfg.symbols = [x.strip().upper() for x in args.symbols.split(",") if x.strip()]
    for v in args.venue:
        cfg.venues.update(config.parse_venues(v))
    overrides = {}
    for kv in args.set:
        if "=" not in kv:
            raise SystemExit(f"--set needs KEY=VALUE, got '{kv}'")
        k, v = kv.split("=", 1)
        overrides[k.strip()] = v.strip()
    app = App(cfg)

    async def go():
        try:
            if args.command == "run":
                await app.run()
            elif args.command == "scan":
                await app.scan()
            elif args.command == "test-order":
                await app.test_order()
            elif args.command == "test-alert":
                await app.test_alert()
            elif args.command == "backtest":
                await app.backtest(args.days, overrides, args.compare, args.csv, not args.no_trades)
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
