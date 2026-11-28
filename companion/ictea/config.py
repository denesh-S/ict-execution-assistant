"""Settings loaded from environment variables or a .env file."""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

from .engine import Settings


def load_dotenv(path: Path) -> None:
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


def _b(name: str, default: bool) -> bool:
    v = os.environ.get(name)
    return default if v is None else v.strip().lower() in ("1", "true", "yes", "on")


def _f(name: str, default: float) -> float:
    v = os.environ.get(name)
    return default if not v else float(v)


@dataclass
class Config:
    data_key: str = ""
    trade_key: str = ""
    account_id: str = ""
    symbols: list[str] = field(default_factory=lambda: ["BTC", "ETH"])
    interval: str = "5m"
    history: int = 2500
    risk_pct: float = 0.5
    room_guard: float = 0.5
    account_size: float = 100_000
    telegram_token: str = ""
    telegram_chat: str = ""
    discord_token: str = ""
    discord_channel: str = ""
    discord_owner: str = ""
    label: str = ""
    notify_steps: bool = True
    engine: Settings = field(default_factory=Settings)

    @property
    def can_trade(self) -> bool:
        return bool(self.trade_key)

    @property
    def has_telegram(self) -> bool:
        return bool(self.telegram_token and self.telegram_chat)

    @property
    def has_discord(self) -> bool:
        return bool(self.discord_token and self.discord_channel)


def load(env_file: str | None = None) -> Config:
    load_dotenv(Path(env_file) if env_file else Path.cwd() / ".env")
    e = os.environ.get
    return Config(
        data_key=e("MFFP_DATA_KEY", ""),
        trade_key=e("MFFP_TRADE_KEY", ""),
        account_id=e("MFFP_ACCOUNT_ID", ""),
        symbols=[s.strip().upper() for s in e("SYMBOLS", "BTC,ETH").split(",") if s.strip()],
        interval=e("INTERVAL", "5m"),
        history=int(e("HISTORY_CANDLES", "2500")),
        risk_pct=_f("RISK_PCT", 0.5),
        room_guard=_f("LOSS_ROOM_GUARD", 0.5),
        account_size=_f("ACCOUNT_SIZE", 100_000),
        telegram_token=e("TELEGRAM_BOT_TOKEN", ""),
        telegram_chat=e("TELEGRAM_CHAT_ID", ""),
        discord_token=e("DISCORD_BOT_TOKEN", ""),
        discord_channel=e("DISCORD_CHANNEL_ID", ""),
        discord_owner=e("DISCORD_OWNER_ID", ""),
        label=e("BOT_LABEL", ""),
        notify_steps=_b("NOTIFY_STEPS", True),
        engine=Settings(
            kz_only=_b("KZ_ONLY", True),
            entry_mode=e("ENTRY_MODE", "ce"),
            min_rr=_f("MIN_RR", 2.0),
            max_rr=_f("MAX_RR", 5.0),
            fallback_rr=_f("FALLBACK_RR", 2.0),
            disp_mult=_f("DISPLACEMENT", 1.5),
            piv_len=int(e("SWING_STRENGTH", "3")),
        ),
    )
