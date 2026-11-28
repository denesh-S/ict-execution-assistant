"""Discord bot notifier: posts setups to a channel with Place / Skip buttons.

Anyone in the channel sees the alerts. Only DISCORD_OWNER_ID can press the
buttons, so nobody else can trade on your account.
"""
from __future__ import annotations

import asyncio
import logging
from typing import Awaitable, Callable

import discord

log = logging.getLogger("ictea.discord")
OnPress = Callable[[str, int, object], Awaitable[None]]   # (button data, message id, notifier)


class _Button(discord.ui.Button):
    def __init__(self, notifier: "DiscordNotifier", label: str, data: str):
        style = discord.ButtonStyle.success if data.startswith("place:") else discord.ButtonStyle.secondary
        super().__init__(label=label, style=style, custom_id=data[:100])
        self.notifier = notifier
        self.data = data

    async def callback(self, interaction: discord.Interaction) -> None:
        await self.notifier.handle_press(interaction, self.data)


class DiscordNotifier:
    name = "discord"

    def __init__(self, token: str, channel_id: int, owner_id: int | None):
        self.token = token
        self.channel_id = int(channel_id)
        self.owner_id = int(owner_id) if owner_id else None
        self.client = discord.Client(intents=discord.Intents.none() | discord.Intents(guilds=True))
        self.channel: discord.abc.Messageable | None = None
        self._ready = asyncio.Event()
        self._on_press: OnPress | None = None

        @self.client.event
        async def on_ready():
            ch = self.client.get_channel(self.channel_id) or await self.client.fetch_channel(self.channel_id)
            self.channel = ch
            log.info("Discord connected as %s, posting to #%s", self.client.user, getattr(ch, "name", ch))
            self._ready.set()

    async def run(self, on_press: OnPress) -> None:
        self._on_press = on_press
        await self.client.start(self.token)

    async def _wait_ready(self) -> bool:
        try:
            await asyncio.wait_for(self._ready.wait(), 30)
            return True
        except asyncio.TimeoutError:
            log.warning("Discord not ready; message dropped")
            return False

    async def send(self, text: str, buttons: list[tuple[str, str]] | None = None) -> int | None:
        if not await self._wait_ready():
            return None
        view = None
        if buttons:
            view = discord.ui.View(timeout=None)
            for label, data in buttons:
                view.add_item(_Button(self, label, data))
        msg = await self.channel.send(content=text[:2000], view=view,
                                      allowed_mentions=discord.AllowedMentions.none())
        return msg.id

    async def edit(self, message_id: int, text: str) -> None:
        if not await self._wait_ready():
            return
        try:
            await self.channel.get_partial_message(message_id).edit(content=text[:2000], view=None)
        except discord.HTTPException as e:
            log.debug("edit failed: %s", e)

    async def handle_press(self, interaction, data: str) -> None:
        if not self.owner_id:
            await interaction.response.send_message(
                "Buttons are disabled until DISCORD_OWNER_ID is set in the bot's .env.", ephemeral=True)
            return
        if interaction.user.id != self.owner_id:
            await interaction.response.send_message(
                "Only the account owner can use these buttons. Alerts are for everyone.", ephemeral=True)
            return
        await interaction.response.defer()
        if self._on_press:
            await self._on_press(data, interaction.message.id, self)

    async def close(self) -> None:
        await self.client.close()
