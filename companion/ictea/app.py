"""The companion app: stream candles → detect setups → alert → one-tap bracket order."""
from __future__ import annotations

import asyncio
import logging
import time
from datetime import datetime

from .config import Config
from .engine import NY, READY, Candle, Engine, Event, Plan
from .mffp import MffpError, MffpRest, order_id_of, round_price
from .risk import SizedOrder, SizingError, size_order
from .stream import MarketData
from .telegram import Telegram

log = logging.getLogger("ictea")


# Friendly names → the symbol MFFP's API uses
ALIASES = {
    "NAS100": "XYZ100", "NASDAQ": "XYZ100", "NQ": "XYZ100", "US100": "XYZ100", "NDX": "XYZ100",
    "SPX": "SP500", "SNP": "SP500", "SP": "SP500", "ES": "SP500", "US500": "SP500",
}


def fmt(p: float) -> str:
    d = 2 if p >= 100 else 4 if p >= 1 else 6
    return f"{p:,.{d}f}"


def ny(ms: int) -> str:
    return datetime.fromtimestamp(ms / 1000, tz=NY).strftime("%a %d %b %H:%M NY")


class App:
    def __init__(self, cfg: Config):
        self.cfg = cfg
        self.public = MffpRest(None)
        self.trade = MffpRest(cfg.trade_key) if cfg.can_trade else None
        self.notifiers: list = []
        if cfg.has_telegram:
            self.notifiers.append(Telegram(cfg.telegram_token, cfg.telegram_chat))
        if bool(cfg.discord_token) != bool(cfg.discord_channel):
            log.warning("Discord is half-configured: need BOTH DISCORD_BOT_TOKEN and DISCORD_CHANNEL_ID "
                        "(token %s, channel %s)", "set" if cfg.discord_token else "MISSING",
                        "set" if cfg.discord_channel else "MISSING")
        if bool(cfg.telegram_token) != bool(cfg.telegram_chat):
            log.warning("Telegram is half-configured: need BOTH TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID")
        if cfg.has_discord and not cfg.discord_owner:
            log.warning("DISCORD_OWNER_ID is not set: Discord buttons will be disabled")
        if cfg.has_discord:
            from .discord_bot import DiscordNotifier      # optional dependency
            self.notifiers.append(DiscordNotifier(cfg.discord_token, cfg.discord_channel, cfg.discord_owner))
        self.markets: dict[str, dict] = {}
        self.engines: dict[tuple[str, str], Engine] = {}
        self.market_of: dict[str, dict] = {}      # display symbol -> market
        self.pending: dict[str, dict] = {}        # setup_id -> {"key", "msgs": {notifier name: message id}}
        self.orders: dict[str, str] = {}          # setup_id -> order_id
        self._placing: set[str] = set()
        self.account_id = cfg.account_id

    # ───────────── setup ─────────────
    async def prepare(self) -> list[tuple[str, str]]:
        self.markets = await self.public.markets()
        venues = await self.public.all_venues() if self.cfg.venues else {}
        subs = []
        for sym in self.cfg.symbols:
            m = self.markets.get(sym) or self.markets.get(ALIASES.get(sym, ""))
            if not m:
                raise SystemExit(f"Unknown symbol {sym}. Known: {', '.join(sorted(self.markets))}")
            want = self.cfg.venues.get(sym) or self.cfg.venues.get(m["symbol"])
            if want and want != m["provider"]:
                alt = venues.get((m["symbol"], want))
                if not alt:
                    have = sorted(p for (s, p) in venues if s == m["symbol"])
                    raise SystemExit(f"{sym} has no '{want}' venue. Available: {', '.join(have)}")
                log.info("%s: using %s venue (%s) instead of the default %s", sym, want, alt["market_id"], m["provider"])
                m = alt
            key = (m["provider"], m["coin"])
            self.engines[key] = Engine(sym, self.cfg.engine)
            self.market_of[sym] = m
            subs.append(key)
        if self.trade and not self.account_id:
            accts = [a for a in await self.trade.accounts() if a.get("status") == "active"]
            if not accts:
                raise SystemExit("No active accounts found for MFFP_TRADE_KEY.")
            self.account_id = accts[0]["id"]
            log.info("Using account %s (%s). Set MFFP_ACCOUNT_ID to choose another.",
                     accts[0].get("display_name") or accts[0].get("name"), self.account_id)
        return subs

    # ───────────── notifications ─────────────
    async def notify(self, text: str, buttons=None) -> dict[str, int]:
        """Send to the console and every notifier. Returns {notifier name: message id}."""
        print(f"\n{text}\n", flush=True)
        msgs = {}
        for n in self.notifiers:
            try:
                mid = await n.send(text, buttons)
                if mid is not None:
                    msgs[n.name] = mid
            except Exception as e:          # never let a chat app break the stream
                log.warning("%s send failed: %s", n.name, e)
        return msgs

    async def edit_all(self, msgs: dict[str, int], text: str) -> None:
        for n in self.notifiers:
            if n.name in msgs:
                try:
                    await n.edit(msgs[n.name], text)
                except Exception as e:
                    log.warning("%s edit failed: %s", n.name, e)

    # ───────────── sizing ─────────────
    async def _account(self) -> dict | None:
        """Live account numbers, or None in alerts-only mode."""
        return await self.trade.account(self.account_id) if self.trade else None

    async def size(self, plan: Plan, risk_pct: float | None = None) -> SizedOrder:
        rp = self.cfg.risk_pct if risk_pct is None else risk_pct
        return self._size_with(plan, rp, await self._account())

    def _size_with(self, plan: Plan, risk_pct: float, acct: dict | None) -> SizedOrder:
        m = self.market_of[plan.symbol]
        common = dict(entry=plan.entry, stop=plan.stop, risk_pct=risk_pct, room_guard=self.cfg.room_guard,
                      size_step=m["size_step"], min_size=m["min_size"], min_notional=m["min_notional"],
                      max_leverage=m["max_leverage"])
        if acct is None:
            return size_order(balance=self.cfg.account_size, available=self.cfg.account_size, daily_loss_room=None,
                              max_drawdown_room=None, **common)
        risk = acct.get("risk") or {}
        return size_order(balance=acct["balance"], available=risk.get("available_balance"),
                          daily_loss_room=risk.get("daily_loss_room"),
                          max_drawdown_room=risk.get("max_drawdown_room"), **common)

    def plan_text(self, plan: Plan, sized: SizedOrder | None, err: str | None,
                  options: list | None = None) -> str:
        icon = "🟢" if plan.direction == 1 else "🔴"
        tag = f"[{self.cfg.label}] " if self.cfg.label else ""
        lines = [
            f"{icon} {tag}{plan.symbol} {plan.label} READY · {plan.killzone or 'outside killzone'}",
            f"Sweep {plan.sweep_name} → MSS → FVG {fmt(plan.fvg_bot)}–{fmt(plan.fvg_top)}",
            "",
            f"Entry        {fmt(plan.entry)} (limit order)",
            f"Stop-loss    {fmt(plan.stop)}  (-1R)",
            f"Take-profit  {fmt(plan.target)}  ({plan.target_name} · +{plan.rr:.2f}R)",
        ]
        if sized:
            lines += [
                "",
                "📐 Position sizing",
                f"Risk         {sized.risk_pct:.2f}% of ${sized.balance:,.0f} = ${sized.risk_usd:,.0f} if stopped out",
                f"Position     {sized.size:g} {plan.symbol} ≈ ${sized.notional:,.0f} "
                f"({sized.position_pct:.0f}% of account)",
                f"Leverage     {sized.leverage}x (max {sized.max_leverage:g}x) · margin ${sized.margin:,.0f}",
                f"Reward       ${sized.risk_usd * plan.rr:,.0f} at take-profit",
            ]
            lines += [f"⚠ {n}" for n in sized.notes]
        if options:
            lines += ["", "🎚 Risk buttons"]
            for r, o in options:
                lines.append(f"{r:g}%  →  {o.size:g} {plan.symbol} ≈ ${o.notional:,.0f} · {o.leverage}x · "
                             f"risk ${o.risk_usd:,.0f} · reward ${o.risk_usd * plan.rr:,.0f}")
        if err:
            lines.append(f"⛔ {err}")
        if self.trade and self.trade.is_sandbox:
            lines.append("[sandbox account]")
        return "\n".join(lines)

    # ───────────── events ─────────────
    async def on_event(self, key, ev: Event) -> None:
        p = ev.plan
        if ev.kind in ("sweep", "mss"):
            if self.cfg.notify_steps:
                await self.notify(("💧 " if ev.kind == "sweep" else "⚡ ") + ev.message)
        elif ev.kind == "ready":
            sized, err, options = None, None, []
            try:
                acct = await self._account()
                sized = self._size_with(p, self.cfg.risk_pct, acct)
                for r in self.cfg.risk_options:
                    try:
                        options.append((r, self._size_with(p, r, acct)))
                    except SizingError:
                        pass                    # e.g. below the market minimum at this risk
            except (SizingError, MffpError) as e:
                err = str(e)
            buttons = None
            if self.trade and self.notifiers and options:
                buttons = [(f"✅ Place @ {r:g}% SL", f"place:{p.setup_id}:{r:g}") for r, _ in options]
                buttons.append(("❌ Skip", f"skip:{p.setup_id}"))
            msg = await self.notify(self.plan_text(p, sized, err, options), buttons)
            self.pending[p.setup_id] = {"key": key, "msgs": msg}
        elif ev.kind == "filled":
            await self.notify(f"🎯 {ev.message}")
        elif ev.kind == "invalid":
            pend = self.pending.pop(p.setup_id, None) if p else None
            if p and p.setup_id in self.orders:
                oid = self.orders.pop(p.setup_id)
                try:
                    await self.trade.cancel_order(oid)
                    await self.notify(f"🧹 {ev.message}\nResting order {oid} cancelled.")
                except MffpError as e:
                    await self.notify(f"⚠ {ev.message}\nCould not cancel order {oid}: {e}")
            else:
                await self.notify(f"⌛ {ev.message}")
                if pend:
                    await self.edit_all(pend["msgs"], f"{self.plan_text(p, None, None)}\n\n⌛ Expired: {ev.message}")
        elif ev.kind in ("target", "stop", "ended"):
            if p:
                self.pending.pop(p.setup_id, None)
                self.orders.pop(p.setup_id, None)
            await self.notify(("✅ " if ev.kind == "target" else "❌ " if ev.kind == "stop" else "⏹ ") + ev.message)

    # ───────────── button presses ─────────────
    async def on_press(self, data: str, message_id: int, source=None) -> None:
        action, _, rest = data.partition(":")
        if action in ("testplace", "testskip"):
            await self._on_test_press(action, message_id, source, rest)
            return
        setup_id, _, risk_txt = rest.partition(":")
        pend = self.pending.get(setup_id)
        msgs = pend["msgs"] if pend else ({source.name: message_id} if source else {})

        async def reply(text: str) -> None:
            if msgs:
                await self.edit_all(msgs, text)
            elif source:
                await source.edit(message_id, text)

        if action == "skip":
            self.pending.pop(setup_id, None)
            await reply("❌ Skipped")
            return
        if action != "place" or not pend:
            if source:
                await source.edit(message_id, "This setup is no longer active.")
            return
        if setup_id in self.orders or setup_id in self._placing:
            return                              # already placed (e.g. pressed on both apps)
        eng = self.engines[pend["key"]]
        plan = eng.plan
        if eng.st != READY or not plan or plan.setup_id != setup_id:
            self.pending.pop(setup_id, None)
            await reply("⌛ Setup no longer valid; no order placed.")
            return
        m = self.market_of[plan.symbol]
        self._placing.add(setup_id)
        try:
            risk = float(risk_txt) if risk_txt else self.cfg.risk_pct
            allowed = set(self.cfg.risk_options) | {self.cfg.risk_pct}
            if not any(abs(risk - a) < 1e-9 for a in allowed):
                raise SizingError(f"Risk {risk:g}% is not one of the allowed options")
            sized = await self.size(plan, risk)  # fresh account numbers at click time
            tick = m.get("tick_size", 1e-8)
            order = await self.trade.place_limit_bracket(
                account_id=self.account_id, market_id=m["market_id"], side=plan.side, size=sized.size,
                limit_price=round_price(plan.entry, tick), take_profit=round_price(plan.target, tick),
                stop_loss=round_price(plan.stop, tick), leverage=sized.leverage,
                client_order_id=f"ictea-{plan.symbol}-{int(time.time())}",
            )
        except (SizingError, MffpError) as e:
            await reply(f"{self.plan_text(plan, None, str(e))}\n\n⛔ Order NOT placed.")
            return
        finally:
            self._placing.discard(setup_id)
        oid = order_id_of(order) or "?"
        self.orders[setup_id] = oid
        await reply(f"{self.plan_text(plan, sized, None)}\n\n✅ Limit order placed at {risk:g}% risk ({oid}) "
                    f"with stop-loss {fmt(plan.stop)} and take-profit {fmt(plan.target)} attached.")

    # ───────────── run ─────────────
    async def run(self) -> None:
        subs = await self.prepare()
        md = MarketData(self.cfg.data_key)

        async def on_history(provider, coin, candles: list[Candle]):
            eng = self.engines[(provider, coin)]
            for c in candles:
                eng.update(c)               # warm-up: no alerts
            log.info("%s ready: %d levels, state=%s", eng.symbol, sum(l.live for l in eng.levels), eng.last_msg)

        async def on_candle(provider, coin, c: Candle):
            key = (provider, coin)
            eng = self.engines.get(key)
            if not eng:
                return
            for ev in eng.update(c):
                await self.on_event(key, ev)

        mode = "alerts + one-tap orders" if (self.trade and self.notifiers) else "alerts only"
        apps = ", ".join(n.name for n in self.notifiers) or "console only"
        tasks = [asyncio.create_task(n.run(self.on_press)) for n in self.notifiers]
        name = f"ICT-EA ({self.cfg.label})" if self.cfg.label else "ICT-EA companion"
        await self.notify(f"{name} started · {', '.join(self.cfg.symbols)} · {self.cfg.interval} · "
                          f"{mode} · {apps}")
        tasks.append(asyncio.create_task(md.run(subs, self.cfg.interval, self.cfg.history, on_history, on_candle)))
        try:
            await asyncio.gather(*tasks)
        finally:
            for t in tasks:
                t.cancel()

    async def scan(self) -> None:
        """Replay recent history and print every setup the engine finds (no alerts, no orders)."""
        subs = await self.prepare()
        md = MarketData(self.cfg.data_key)
        data = await md.fetch_history(subs, self.cfg.interval, self.cfg.history)
        total = {"target": 0, "stop": 0, "ended": 0, "invalid": 0, "ready": 0}
        for key, candles in data.items():
            eng = self.engines[key]
            print(f"\n══ {eng.symbol} · {len(candles)} × {self.cfg.interval} candles "
                  f"({ny(candles[0].t)} → {ny(candles[-1].t)}) ══" if candles else f"\n══ {eng.symbol}: no data ══")
            for c in candles:
                for ev in eng.update(c):
                    if ev.kind in total:
                        total[ev.kind] += 1
                    if ev.kind == "ready":
                        p = ev.plan
                        print(f"{ny(c.t)}  {p.label:<5} READY  sweep {p.sweep_name:<9} entry {fmt(p.entry)}  "
                              f"SL {fmt(p.stop)}  TP {fmt(p.target)} ({p.target_name}, {p.rr:.1f}R)")
                    elif ev.kind in ("filled", "target", "stop", "ended", "invalid"):
                        print(f"{ny(c.t)}        {ev.message}")
        wins, losses = total["target"], total["stop"]
        print(f"\nSetups: {total['ready']} · filled→target {wins} · stop {losses} · "
              f"time-out {total['ended']} · never filled/invalid {total['invalid']}")

    async def backtest(self, days: int, overrides: dict, do_compare: bool, csv_path: str | None,
                       show_trades: bool) -> None:
        from pathlib import Path
        from . import backtest as bt
        from .stream import INTERVAL_MS
        subs = await self.prepare()
        step = INTERVAL_MS.get(self.cfg.interval)
        if not step:
            raise SystemExit(f"Backtest supports intervals {', '.join(INTERVAL_MS)}")
        n = days * 86_400_000 // step
        cache = Path(__file__).resolve().parent.parent / ".cache"
        print(f"Loading {days} days of {self.cfg.interval} candles for {', '.join(self.cfg.symbols)} "
              f"(first run downloads, later runs use the cache)...", flush=True)
        data = await MarketData(self.cfg.data_key).fetch_history(subs, self.cfg.interval, n, cache_dir=cache)
        candles = {self.engines[k].symbol: v for k, v in data.items()}
        settings = bt.apply_overrides(self.cfg.engine, overrides)
        if do_compare:
            print()
            print(bt.compare(candles, settings, self.cfg.fee_pct, self.cfg.swap_pct_day))
            return
        res = bt.run(candles, settings, self.cfg.fee_pct, self.cfg.swap_pct_day)
        print()
        import dataclasses
        from .engine import Settings
        default = Settings()
        custom = {f.name: getattr(settings, f.name) for f in dataclasses.fields(Settings)
                  if getattr(settings, f.name) != getattr(default, f.name)}
        print(f"Rules: {'default' if not custom else ', '.join(f'{k}={v}' for k, v in custom.items())}")
        print()
        print(bt.report(res, self.cfg.risk_pct, show_trades))
        if csv_path:
            bt.write_csv(res, csv_path)
            print()
            print(f"Trades saved to {csv_path}")

    # ───────────── test alert ─────────────
    TEST_TEXT = "\n".join([
        "🧪 TEST ALERT (not a real setup, no order will be sent)",
        "🟢 [{label}] SP500 LONG READY · NY AM",
        "Sweep Asia L → MSS → FVG 6,840.00–6,846.00",
        "",
        "Entry        6,846.00 (limit order)",
        "Stop-loss    6,831.00  (-1R)",
        "Take-profit  6,885.00  (PDH · +2.60R)",
        "",
        "📐 Position sizing",
        "Risk         0.50% of $100,000 = $500 if stopped out",
        "Position     33.333 SP500 ≈ $228,198 (228% of account)",
        "Leverage     3x (max 12x) · margin $76,066",
        "Reward       $1,300 at take-profit",
        "",
        "🎚 Risk buttons",
        "0.25%  →  16.666 SP500 ≈ $114,095 · 2x · risk $250 · reward $650",
        "0.5%  →  33.333 SP500 ≈ $228,198 · 3x · risk $500 · reward $1,300",
        "1%  →  66.666 SP500 ≈ $456,396 · 5x · risk $1,000 · reward $2,600",
        "",
        "Place @ X% SL = you lose X% of the account if the stop-loss is hit. SL and TP are attached.",
        "Press a button to check it works.",
    ])

    async def _on_test_press(self, action: str, message_id: int, source, risk_txt: str = "") -> None:
        self._test_done.set()
        who = source.name if source else "?"
        if action == "testskip":
            text = f"🧪 TEST: ❌ Skip button works ({who}). Nothing was sent."
        else:
            mode = ("a real setup WOULD place a bracket order on your "
                    + ("SANDBOX" if self.trade and self.trade.is_sandbox else "LIVE") + " account")
            if not self.trade:
                mode = "but MFFP_TRADE_KEY is empty, so real alerts show no buttons yet"
            text = (f"🧪 TEST: ✅ {risk_txt}% risk button works ({who}). No order was sent. "
                    f"Note: {mode}.")
        await source.edit(message_id, text)
        print(text, flush=True)

    async def test_alert(self, wait: int = 180) -> None:
        if not self.notifiers:
            raise SystemExit("No Discord or Telegram configured in this .env, nothing to test.")
        self._test_done = asyncio.Event()
        tasks = [asyncio.create_task(n.run(self.on_press)) for n in self.notifiers]
        try:
            msgs = await self.notify(self.TEST_TEXT.format(label=self.cfg.label or "ICT-EA"),
                                     [(f"✅ Place @ {r:g}% SL", f"testplace:{r:g}") for r in self.cfg.risk_options]
                                     + [("❌ Skip", "testskip:x")])
            if not msgs:
                raise SystemExit("The test alert could not be sent. Check the warnings above.")
            print(f"Test alert sent to: {', '.join(msgs)}. Press a button within {wait}s "
                  f"(Discord: only DISCORD_OWNER_ID can press).", flush=True)
            try:
                await asyncio.wait_for(self._test_done.wait(), wait)
                await asyncio.sleep(2)          # let the edit go out
            except asyncio.TimeoutError:
                print("No button pressed in time.")
        finally:
            for t in tasks:
                t.cancel()

    async def test_order(self) -> None:
        """Sandbox only: place a tiny limit order far from the market (cannot fill) with
        SL/TP attached, confirm MFFP accepted it, then cancel it."""
        import math
        if not self.trade:
            raise SystemExit("Set MFFP_TRADE_KEY to your sandbox key (fp_test_...) first.")
        if not self.trade.is_sandbox:
            raise SystemExit("test-order only runs with a SANDBOX key (fp_test_...). Refusing to touch a live account.")
        await self.prepare()
        sym = self.cfg.symbols[0]
        m = self.market_of[sym]
        q = await self.trade.quote(m["market_id"])          # quotes need an API key
        mid = float(q.get("mid") or (float(q["bid"]) + float(q["ask"])) / 2)
        tick = m.get("tick_size", 1e-8)
        limit = round_price(mid * 0.80, tick)                  # 20% below the market: will not fill
        stop = round_price(limit * 0.99, tick)
        target = round_price(limit * 1.02, tick)
        step = m["size_step"]
        size = max(m["min_size"], (m["min_notional"] * 1.5) / limit)
        size = round(math.ceil(size / step) * step, 8)
        print(f"Sandbox account {self.account_id} · {sym} ({m['market_id']}) mid {fmt(mid)}")
        print(f"Placing TEST limit BUY {size:g} @ {fmt(limit)}  SL {fmt(stop)}  TP {fmt(target)}  (20% below market, cannot fill)")
        try:
            order = await self.trade.place_limit_bracket(
                account_id=self.account_id, market_id=m["market_id"], side="buy", size=size,
                limit_price=limit, take_profit=target, stop_loss=stop, leverage=1,
                client_order_id=f"ictea-test-{int(time.time())}")
        except MffpError as e:
            raise SystemExit(f"❌ MFFP rejected the test order: {e}")
        oid = order_id_of(order)
        print(f"✅ Order accepted: id {oid} · status {order.get('status')}")
        sl = order.get("attached_stop_loss_price") or order.get("stop_loss_price")
        tp = order.get("attached_take_profit_price") or order.get("take_profit_price")
        print(f"   attached stop-loss: {sl}   attached take-profit: {tp}")
        if sl is None or tp is None:
            print("   (field names differ from the docs; full order:", {k: order[k] for k in sorted(order)}, ")")
        print("   → check MFFP sandbox › Open Orders now; cancelling in 20 seconds...")
        await asyncio.sleep(20)
        try:
            await self.trade.cancel_order(oid)
            print(f"🧹 Cancelled test order {oid}. Order path verified end to end.")
        except MffpError as e:
            print(f"⚠ Could not cancel {oid}: {e}. Cancel it by hand in MFFP › Open Orders.")

    async def list_accounts(self) -> None:
        if not self.trade:
            raise SystemExit("Set MFFP_TRADE_KEY first.")
        for a in await self.trade.accounts():
            r = a.get("risk") or {}
            print(f"{a['id']}  {a.get('display_name') or a.get('name')}  {a.get('stage')}/{a.get('status')}  "
                  f"balance ${a.get('balance', 0):,.2f}  daily room {r.get('daily_loss_room')}")

    async def close(self) -> None:
        await self.public.close()
        if self.trade:
            await self.trade.close()
        for n in self.notifiers:
            try:
                await n.close()
            except Exception:
                pass
