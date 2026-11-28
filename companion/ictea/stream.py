"""MyFundedPerps market-data WebSocket: candle history + live candles."""
from __future__ import annotations

import asyncio
import itertools
import json
import logging
import time
from typing import Awaitable, Callable

from websockets.asyncio.client import connect
from websockets.exceptions import ConnectionClosed

from .engine import Candle

URL = "wss://api-stream.myfundedperpetuals.com/v1/market-data"
FATAL_CLOSE = {4001: "invalid_api_key", 4002: "api_key_required", 4003: "compression_required",
               4029: "too_many_connections"}
INTERVAL_MS = {"1m": 60_000, "3m": 180_000, "5m": 300_000, "15m": 900_000, "30m": 1_800_000,
               "1h": 3_600_000}

log = logging.getLogger("ictea.stream")

OnHistory = Callable[[str, str, list[Candle]], Awaitable[None]]
OnCandle = Callable[[str, str, Candle], Awaitable[None]]


class StreamFatal(Exception):
    pass


def parse_candle(ev: dict) -> tuple[str, str, Candle, bool] | None:
    d = ev.get("candle") if isinstance(ev.get("candle"), dict) else ev.get("data") if isinstance(ev.get("data"), dict) else ev
    try:
        c = Candle(int(d["openTime"]), float(d["open"]), float(d["high"]), float(d["low"]), float(d["close"]))
    except (KeyError, TypeError, ValueError):
        return None
    final = d.get("isFinal")
    if final is None:
        close_t = d.get("closeTime")
        final = close_t is not None and int(close_t) < time.time() * 1000
    return d.get("provider", ev.get("provider", "")), d.get("symbol", ev.get("symbol", "")), c, bool(final)


class MarketData:
    def __init__(self, key: str):
        if not key or not key.startswith("fp_live_"):
            raise StreamFatal("The market-data stream needs a LIVE key (fp_live_..., read-only is fine). "
                              "Sandbox fp_test_ keys are refused by MyFundedPerps.")
        self.key = key
        self._ids = itertools.count(1)
        self._pending: dict[int, asyncio.Future] = {}

    async def _request(self, ws, method: str, payload: dict | None = None, timeout: float = 30) -> object:
        rid = next(self._ids)
        fut = asyncio.get_running_loop().create_future()
        self._pending[rid] = fut
        msg = {"op": "req", "id": rid, "method": method}
        if payload is not None:
            msg["payload"] = payload
        await ws.send(json.dumps(msg))
        try:
            return await asyncio.wait_for(fut, timeout)
        finally:
            self._pending.pop(rid, None)

    async def _history(self, ws, provider: str, coin: str, interval: str, want: int,
                       end: int | None = None, stop_at: int | None = None) -> list[Candle]:
        """Page backwards from `end` (default: now) until `want` candles, or until reaching `stop_at` (ms)."""
        out: dict[int, Candle] = {}
        while len(out) < want:
            payload = {"provider": provider, "symbol": coin, "interval": interval, "limit": min(1000, want - len(out))}
            if end is not None:
                payload["endTime"] = end
            res = await self._request(ws, "candles.history", payload)
            batch = [p for p in (parse_candle(e) for e in (res or [])) if p and p[3]]
            new = [p[2] for p in batch if p[2].t not in out]
            if not new:
                break
            for c in new:
                out[c.t] = c
            end = min(c.t for c in new) - 1
            if stop_at is not None and end < stop_at:
                break
        return sorted(out.values(), key=lambda c: c.t)

    async def fetch_history(self, subs: list[tuple[str, str]], interval: str, history: int,
                            cache_dir=None) -> dict:
        """One-off: open a connection, download history for each (provider, coin), close.
        With cache_dir, candles are stored on disk and only missing ones are downloaded."""
        headers = {"Authorization": f"Bearer {self.key}"}
        out = {}
        if cache_dir is not None:
            return await self._fetch_cached(subs, interval, history, cache_dir, headers)
        async with connect(URL, additional_headers=headers, ping_interval=20, max_size=None) as ws:
            async def noop(*_):
                return None
            reader = asyncio.create_task(self._reader(ws, noop))
            try:
                for provider, coin in subs:
                    out[(provider, coin)] = await self._history(ws, provider, coin, interval, history)
            finally:
                reader.cancel()
        return out

    async def run(self, subs: list[tuple[str, str]], interval: str, history: int,
                  on_history: OnHistory, on_candle: OnCandle) -> None:
        """subs: list of (provider, coin). Reconnects forever unless a fatal error occurs."""
        backoff = 1
        while True:
            try:
                await self._session(subs, interval, history, on_history, on_candle)
                backoff = 1
            except StreamFatal:
                raise
            except ConnectionClosed as e:
                code = e.rcvd.code if e.rcvd else None
                if code in FATAL_CLOSE:
                    raise StreamFatal(f"Stream closed: {FATAL_CLOSE[code]} ({code})") from e
                log.warning("Stream closed (%s), reconnecting in %ss", code, backoff)
            except (OSError, asyncio.TimeoutError) as e:
                log.warning("Stream error: %s, reconnecting in %ss", e, backoff)
            await asyncio.sleep(backoff)
            backoff = min(backoff * 2, 60)

    async def _session(self, subs, interval, history, on_history, on_candle) -> None:
        headers = {"Authorization": f"Bearer {self.key}"}
        async with connect(URL, additional_headers=headers, ping_interval=20, max_size=None) as ws:
            auth = ws.response.headers.get("X-Developer-Feed-Auth") if ws.response else None
            log.info("Connected to market data (feed auth: %s)", auth)
            reader = asyncio.create_task(self._reader(ws, on_candle))
            try:
                for provider, coin in subs:
                    candles = await self._history(ws, provider, coin, interval, history)
                    log.info("Loaded %d %s candles for %s/%s", len(candles), interval, provider, coin)
                    await on_history(provider, coin, candles)
                by_provider: dict[str, list[str]] = {}
                for provider, coin in subs:
                    by_provider.setdefault(provider, []).append(coin)
                for provider, coins in by_provider.items():
                    await ws.send(json.dumps({"op": "sub", "id": next(self._ids), "channel": "candles",
                                              "payload": {"symbols": coins, "providers": [provider],
                                                          "intervals": [interval], "historyLimit": 10}}))
                while True:
                    await asyncio.sleep(25)
                    await self._request(ws, "ping", timeout=20)
                    if reader.done():
                        reader.result()
            finally:
                reader.cancel()

    async def _reader(self, ws, on_candle: OnCandle) -> None:
        async for raw in ws:
            msg = json.loads(raw)
            op = msg.get("op")
            if op in ("res", "err"):
                fut = self._pending.get(msg.get("id"))
                if fut and not fut.done():
                    if op == "res":
                        fut.set_result(msg.get("result"))
                    else:
                        fut.set_exception(RuntimeError(f"Request failed: {msg.get('error')}"))
            elif op == "events":
                for ev in msg.get("events", []):
                    p = parse_candle(ev)
                    if p and p[3]:
                        await on_candle(p[0], p[1], p[2])
            elif op == "sub_err":
                raise StreamFatal(f"Subscription refused: {msg.get('error')}")
            elif op == "draining":
                log.info("Server draining, reconnecting")
                await ws.close()
                return
            elif op == "sub_ok":
                log.info("Subscribed (%s)", msg.get("sub"))

    async def _fetch_cached(self, subs, interval, history, cache_dir, headers) -> dict:
        from pathlib import Path
        step = INTERVAL_MS.get(interval, 300_000)
        cache_dir = Path(cache_dir)
        cache_dir.mkdir(parents=True, exist_ok=True)
        now = int(time.time() * 1000)
        start = now - history * step
        out = {}
        async with connect(URL, additional_headers=headers, ping_interval=20, max_size=None) as ws:
            async def noop(*_):
                return None
            reader = asyncio.create_task(self._reader(ws, noop))
            try:
                for provider, coin in subs:
                  try:
                    f = cache_dir / f"{provider}_{coin.replace(':', '-')}_{interval}.json"
                    have: dict[int, Candle] = {}
                    if f.exists():
                        for r in json.loads(f.read_text()):
                            have[r[0]] = Candle(*r)
                    if have:
                        newest, oldest = max(have), min(have)
                        # newer candles: page back from now until we meet the cache
                        for c in await self._history(ws, provider, coin, interval, 10**7, stop_at=newest):
                            have[c.t] = c
                        # older candles, if the requested range starts before the cache
                        if start < oldest:
                            for c in await self._history(ws, provider, coin, interval,
                                                         (oldest - start) // step + 1, end=oldest - 1):
                                have[c.t] = c
                    else:
                        for c in await self._history(ws, provider, coin, interval, history):
                            have[c.t] = c
                    f.write_text(json.dumps([[c.t, c.o, c.h, c.l, c.c] for c in sorted(have.values(), key=lambda c: c.t)]))
                    out[(provider, coin)] = sorted((c for c in have.values() if c.t >= start), key=lambda c: c.t)
                    log.info("%s/%s: %d candles (cache %s)", provider, coin, len(out[(provider, coin)]), f.name)
                  except (RuntimeError, asyncio.TimeoutError, KeyError, ValueError) as e:
                    log.warning("%s/%s: no history (%s), skipped", provider, coin, e)
                    out[(provider, coin)] = []
            finally:
                reader.cancel()
        return out
