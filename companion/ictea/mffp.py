"""Minimal async REST client for the MyFundedPerps API (v1)."""
from __future__ import annotations

import uuid
from typing import Any

import httpx

LIVE = "https://developers.myfundedperpetuals.com"
SANDBOX = "https://sandbox.myfundedperpetuals.com"


class MffpError(Exception):
    def __init__(self, status: int, code: str, message: str):
        super().__init__(f"{status} {code}: {message}")
        self.status, self.code, self.message = status, code, message


def base_url_for(key: str) -> str:
    return SANDBOX if key.startswith("fp_test_") else LIVE


class MffpRest:
    def __init__(self, key: str | None, timeout: float = 15.0):
        self.key = key
        self.base = base_url_for(key) if key else LIVE
        headers = {"Accept": "application/json", "User-Agent": "ict-execution-assistant"}
        if key:
            headers["Authorization"] = f"Bearer {key}"
        self._http = httpx.AsyncClient(base_url=self.base, headers=headers, timeout=timeout)

    @property
    def is_sandbox(self) -> bool:
        return self.base == SANDBOX

    async def close(self) -> None:
        await self._http.aclose()

    async def _req(self, method: str, path: str, **kw) -> Any:
        r = await self._http.request(method, f"/v1{path}", **kw)
        if r.status_code >= 400:
            try:
                err = r.json().get("error", {})
            except ValueError:
                err = {}
            raise MffpError(r.status_code, err.get("code", "http_error"), err.get("message", r.text[:200]))
        return r.json() if r.content else None

    # ── public ──
    async def markets(self) -> dict[str, dict]:
        """Default-venue markets keyed by display symbol (e.g. 'BTC')."""
        data = (await self._req("GET", "/markets"))["data"]
        return {m["symbol"]: m for m in data if m.get("default_venue", True)}

    async def all_venues(self) -> dict[tuple[str, str], dict]:
        """Every venue of every market, keyed by (symbol, provider)."""
        data = (await self._req("GET", "/markets", params={"venues": "all"}))["data"]
        return {(m["symbol"], m["provider"]): m for m in data}

    # ── account ──
    async def accounts(self) -> list[dict]:
        return (await self._req("GET", "/accounts"))["data"]

    async def account(self, account_id: str) -> dict:
        return (await self._req("GET", f"/accounts/{account_id}"))["data"]

    # ── orders ──
    async def place_limit_bracket(
        self, *, account_id: str, market_id: str, side: str, size: float, limit_price: float,
        take_profit: float, stop_loss: float, leverage: int, client_order_id: str,
        margin_mode: str = "cross",
    ) -> dict:
        body = {
            "client_order_id": client_order_id,
            "type": "limit",
            "account_id": account_id,
            "market_id": market_id,
            "side": side,
            "size": size,
            "limit_price": limit_price,
            "take_profit_price": take_profit,
            "stop_loss_price": stop_loss,
            "leverage": leverage,
            "margin_mode": margin_mode,
        }
        res = await self._req("POST", "/orders", json=body, headers={"Idempotency-Key": str(uuid.uuid4())})
        return res["data"]

    async def cancel_order(self, order_id: str) -> None:
        await self._req("DELETE", f"/orders/{order_id}")

    async def get_order(self, order_id: str) -> dict:
        return (await self._req("GET", f"/orders/{order_id}"))["data"]

    async def quote(self, market_id: str) -> dict:
        res = await self._req("GET", f"/markets/{market_id}/quote")
        return res.get("data", res) if isinstance(res, dict) else {}


def order_id_of(order: dict) -> str | None:
    return order.get("id") or order.get("order_id")


def round_price(price: float, tick: float) -> float:
    tick = max(tick, 1e-8)
    return round(round(price / tick) * tick, 8)
