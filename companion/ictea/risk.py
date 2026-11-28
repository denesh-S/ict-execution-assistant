"""Position sizing that respects the prop account's remaining loss room."""
from __future__ import annotations

import math
from dataclasses import dataclass, field


@dataclass
class SizedOrder:
    size: float
    leverage: int
    risk_usd: float
    notional: float
    notes: list[str] = field(default_factory=list)
    balance: float = 0.0
    max_leverage: float = 1.0

    @property
    def risk_pct(self) -> float:
        """Loss at the stop, as % of the account."""
        return self.risk_usd / self.balance * 100 if self.balance else 0.0

    @property
    def position_pct(self) -> float:
        """Position value as % of the account (100% = 1x exposure)."""
        return self.notional / self.balance * 100 if self.balance else 0.0

    @property
    def margin(self) -> float:
        """Margin the position ties up at the chosen leverage."""
        return self.notional / self.leverage if self.leverage else self.notional


class SizingError(Exception):
    pass


def _floor_step(x: float, step: float) -> float:
    n = math.floor(x / step + 1e-9)
    decimals = max(0, -int(math.floor(math.log10(step)))) if step < 1 else 0
    return round(n * step, decimals)


def size_order(
    *,
    entry: float,
    stop: float,
    balance: float,
    risk_pct: float,
    available: float | None,
    daily_loss_room: float | None,
    max_drawdown_room: float | None,
    room_guard: float,
    size_step: float,
    min_size: float,
    min_notional: float,
    max_leverage: float,
) -> SizedOrder:
    """Size a trade so that hitting the stop loses at most risk_pct of balance,
    and never more than ``room_guard`` × the smaller of the remaining daily-loss
    and max-drawdown room."""
    notes: list[str] = []
    dist = abs(entry - stop)
    if dist <= 0:
        raise SizingError("Entry and stop are equal")

    risk_usd = balance * risk_pct / 100
    rooms = [r for r in (daily_loss_room, max_drawdown_room) if r is not None]
    if rooms:
        room = min(rooms)
        if room <= 0:
            raise SizingError("No loss room left on this account")
        cap = room * room_guard
        if risk_usd > cap:
            notes.append(f"Risk cut from ${risk_usd:,.0f} to ${cap:,.0f} "
                         f"({room_guard:.0%} of ${room:,.0f} loss room left)")
            risk_usd = cap

    size = _floor_step(risk_usd / dist, size_step)
    if available is not None and available > 0:
        max_size = _floor_step(available * max_leverage / entry, size_step)
        if size > max_size:
            notes.append(f"Size cut to {max_size:g} by available margin at {max_leverage:g}x")
            size = max_size

    if size < min_size:
        raise SizingError(f"Size {size:g} is below the market minimum {min_size:g}")
    notional = size * entry
    if notional < min_notional:
        raise SizingError(f"Notional ${notional:,.2f} is below the minimum ${min_notional:,.2f}")

    if available is not None and available > 0:
        leverage = max(1, math.ceil(notional / available))
    else:
        leverage = 1
    leverage = int(min(leverage, max_leverage))
    return SizedOrder(size=size, leverage=leverage, risk_usd=size * dist, notional=notional, notes=notes,
                      balance=balance, max_leverage=max_leverage)
