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
    risk_options: list = field(default_factory=lambda: [0.25, 0.5, 1.0])   # one button per value
    room_guard: float = 0.5
    account_size: float = 100_000
    telegram_token: str = ""
    telegram_chat: str = ""
    discord_token: str = ""
    discord_channel: str = ""
    discord_owner: str = ""
    label: str = ""
    fee_pct: float = 0.0025         # commission per fill, % of notional (MFFP indices rate)
    swap_pct_day: float = 0.015     # holding cost per day, % of notional (MFFP indices rate)
    venues: dict = field(default_factory=dict)     # symbol -> provider override, e.g. {"SP500": "ostium"}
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


# .env name → Settings field. Every engine setting can be set in .env; names not listed
# here use the field name in upper case (e.g. STOP_MODE → stop_mode).
ENV_ALIASES = {"DISPLACEMENT": "disp_mult", "SWING_STRENGTH": "piv_len", "KZ_LONDON": "kz_london",
               "KZ_NY_AM": "kz_ny_am", "KZ_NY_PM": "kz_ny_pm", "ASIA_SESSION": "asia",
               "LONDON_SESSION": "london", "NY_SESSION": "new_york", "KZ_TZ": "session_tz"}
CHOICES = {"entry_mode": ("ce", "edge"), "stop_mode": ("sweep", "fvg"),
           "bias": ("none", "trend", "pd", "trend+pd"), "sweep_levels": ("all", "htf")}


def engine_settings() -> Settings:
    """Build engine Settings from environment variables, validating every value."""
    import dataclasses
    by_env = {f.name.upper(): f.name for f in dataclasses.fields(Settings)}
    by_env.update(ENV_ALIASES)
    base = Settings()
    values = {}
    for env_name, field_name in by_env.items():
        raw = os.environ.get(env_name)
        if raw is None or raw.strip() == "":
            continue
        raw = raw.strip()
        default = getattr(base, field_name)
        try:
            if isinstance(default, bool):
                if raw.lower() not in ("1", "0", "true", "false", "yes", "no", "on", "off"):
                    raise ValueError
                val = raw.lower() in ("1", "true", "yes", "on")
            elif isinstance(default, int):
                val = int(raw)
            elif isinstance(default, float):
                val = float(raw)
            else:
                val = raw.lower() if field_name in CHOICES else raw
        except ValueError:
            raise SystemExit(f"Bad value in .env: {env_name}={raw} (expected {type(default).__name__})")
        if field_name in CHOICES and val not in CHOICES[field_name]:
            raise SystemExit(f"Bad value in .env: {env_name}={raw}. Use one of: {', '.join(CHOICES[field_name])}")
        if field_name in ("asia", "london", "new_york", "kz_london", "kz_ny_am", "kz_ny_pm"):
            import re
            if not re.fullmatch(r"\d{4}-\d{4}", val):
                raise SystemExit(f"Bad value in .env: {env_name}={raw}. Use HHMM-HHMM, e.g. 0700-1000")
        if field_name in ("session_tz", "asia_tz", "london_tz", "ny_tz"):
            from zoneinfo import ZoneInfo
            try:
                ZoneInfo(val)
            except Exception:
                raise SystemExit(f"Bad value in .env: {env_name}={raw}. Use a timezone like America/New_York, "
                                 f"Europe/London, UTC or Asia/Kolkata")
        values[field_name] = val
    return dataclasses.replace(base, **values)


def parse_risk_options(spec: str) -> list:
    """'0.25, 0.5, 1' -> [0.25, 0.5, 1.0] (1 to 4 values, each between 0 and 5%)."""
    try:
        vals = [float(x) for x in spec.split(",") if x.strip()]
    except ValueError:
        raise SystemExit(f"Bad RISK_OPTIONS '{spec}'. Use numbers like 0.25,0.5,1")
    if not 1 <= len(vals) <= 4 or any(not 0 < v <= 5 for v in vals):
        raise SystemExit(f"Bad RISK_OPTIONS '{spec}'. Give 1 to 4 values between 0 and 5 (percent)")
    return vals


def parse_venues(spec: str) -> dict:
    """'SP500=ostium, NAS100=composite' -> {'SP500': 'ostium', 'NAS100': 'composite'}"""
    out = {}
    for part in spec.split(","):
        if "=" in part:
            k, v = part.split("=", 1)
            out[k.strip().upper()] = v.strip().lower()
        elif part.strip():
            raise SystemExit(f"Bad VENUES entry '{part.strip()}'. Use SYMBOL=provider, e.g. SP500=ostium")
    return out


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
        risk_options=parse_risk_options(e("RISK_OPTIONS", "0.25,0.5,1")),
        room_guard=_f("LOSS_ROOM_GUARD", 0.5),
        account_size=_f("ACCOUNT_SIZE", 100_000),
        telegram_token=e("TELEGRAM_BOT_TOKEN", ""),
        telegram_chat=e("TELEGRAM_CHAT_ID", ""),
        discord_token=e("DISCORD_BOT_TOKEN", ""),
        discord_channel=e("DISCORD_CHANNEL_ID", ""),
        discord_owner=e("DISCORD_OWNER_ID", ""),
        label=e("BOT_LABEL", ""),
        fee_pct=_f("FEE_PCT", 0.0025),
        swap_pct_day=_f("SWAP_PCT_DAY", 0.015),
        venues=parse_venues(e("VENUES", "")),
        notify_steps=_b("NOTIFY_STEPS", True),
        engine=engine_settings(),
    )
