"""Tiny Telegram Bot API client: send alerts with buttons, receive button presses."""
from __future__ import annotations

import asyncio
import logging
from typing import Awaitable, Callable

import httpx

log = logging.getLogger("ictea.telegram")
OnPress = Callable[[str, int, object], Awaitable[None]]   # (callback_data, message_id, notifier)


class Telegram:
    name = "telegram"

    def __init__(self, token: str, chat_id: str):
        self.chat_id = str(chat_id)
        self._http = httpx.AsyncClient(base_url=f"https://api.telegram.org/bot{token}/", timeout=40)
        self._offset = 0

    async def _call(self, method: str, **params) -> dict:
        r = await self._http.post(method, json=params)
        data = r.json()
        if not data.get("ok"):
            raise RuntimeError(f"Telegram {method} failed: {data.get('description')}")
        return data["result"]

    async def send(self, text: str, buttons: list[tuple[str, str]] | None = None) -> int:
        params = {"chat_id": self.chat_id, "text": text, "disable_web_page_preview": True}
        if buttons:
            params["reply_markup"] = {"inline_keyboard": [[{"text": t, "callback_data": d} for t, d in buttons]]}
        return (await self._call("sendMessage", **params))["message_id"]

    async def edit(self, message_id: int, text: str) -> None:
        try:
            await self._call("editMessageText", chat_id=self.chat_id, message_id=message_id, text=text)
        except RuntimeError as e:
            log.debug("edit failed: %s", e)

    async def run(self, on_press: OnPress) -> None:
        while True:
            try:
                updates = await self._call("getUpdates", offset=self._offset, timeout=30,
                                           allowed_updates=["callback_query"])
            except (httpx.HTTPError, RuntimeError) as e:
                log.warning("Telegram poll error: %s", e)
                await asyncio.sleep(5)
                continue
            for u in updates:
                self._offset = u["update_id"] + 1
                cq = u.get("callback_query")
                if not cq:
                    continue
                msg = cq.get("message") or {}
                if str(msg.get("chat", {}).get("id")) != self.chat_id:
                    continue        # ignore presses from other chats
                try:
                    await self._call("answerCallbackQuery", callback_query_id=cq["id"])
                except RuntimeError:
                    pass
                await on_press(cq.get("data", ""), msg.get("message_id"), self)

    async def close(self) -> None:
        await self._http.aclose()
