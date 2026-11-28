"""Backtest the setup engine on historical candles.

Runs the exact same Engine the live bot uses, candle by candle, and scores
every trade in R (1R = the distance from entry to stop):
  target hit  → +R:R of the plan
  stop hit    → -1R   (a candle that tags both entry and stop counts as a loss)
  time limit  → the open profit/loss at that candle's close
Setups that never fill (missed / expired / invalidated / skipped) score 0.

Costs: every trade pays the commission twice (open + close) and the hourly
swap for each started hour it is held, converted to R and subtracted.
MyFundedPerps rates: indices/FX 0.0025% per fill, stocks/commodities 0.005%,
crypto 0.03%; swap per day: indices/stocks/commodities 0.015%, crypto 0.03%.
"""
from __future__ import annotations

import csv
import math
import dataclasses
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import datetime

from .engine import NY, Candle, Engine, Settings

PRESETS: list[tuple[str, dict]] = [
    ("current rules", {}),
    ("entry at FVG edge", {"entry_mode": "edge"}),
    ("stop beyond FVG", {"stop_mode": "fvg"}),
    ("edge entry + FVG stop", {"entry_mode": "edge", "stop_mode": "fvg"}),
    ("trend bias", {"bias": "trend"}),
    ("discount/premium bias", {"bias": "pd"}),
    ("trend + FVG stop", {"bias": "trend", "stop_mode": "fvg"}),
    ("HTF sweeps only (PDH/PDL/PWH/PWL)", {"sweep_levels": "htf"}),
    ("targets 1R–3R", {"min_rr": 1.0, "max_rr": 3.0, "fallback_rr": 1.5}),
]


@dataclass
class Trade:
    symbol: str
    direction: int
    setup_t: int
    fill_t: int
    exit_t: int
    entry: float
    stop: float
    target: float
    target_name: str
    sweep: str
    killzone: str
    result: str          # target | stop | time
    r: float             # net of fees
    fee_r: float = 0.0   # fees paid, in R


@dataclass
class Result:
    settings: Settings
    trades: list[Trade] = field(default_factory=list)
    setups: int = 0
    not_filled: Counter = field(default_factory=Counter)
    skipped: Counter = field(default_factory=Counter)
    candles: dict[str, int] = field(default_factory=dict)
    fee_pct: float = 0.0
    swap_pct_day: float = 0.0

    @property
    def fees_r(self) -> float:
        return sum(t.fee_r for t in self.trades)

    # ── stats ──
    @property
    def filled(self) -> int:
        return len(self.trades)

    @property
    def wins(self) -> int:
        return sum(t.r > 0 for t in self.trades)

    @property
    def win_rate(self) -> float:
        return self.wins / self.filled if self.filled else 0.0

    @property
    def total_r(self) -> float:
        return sum(t.r for t in self.trades)

    @property
    def avg_r(self) -> float:
        return self.total_r / self.filled if self.filled else 0.0

    @property
    def profit_factor(self) -> float:
        gain = sum(t.r for t in self.trades if t.r > 0)
        loss = -sum(t.r for t in self.trades if t.r < 0)
        return gain / loss if loss else float("inf") if gain else 0.0

    @property
    def max_drawdown_r(self) -> float:
        eq = peak = dd = 0.0
        for t in sorted(self.trades, key=lambda t: t.exit_t):
            eq += t.r
            peak = max(peak, eq)
            dd = max(dd, peak - eq)
        return dd

    @property
    def worst_streak(self) -> int:
        cur = worst = 0
        for t in sorted(self.trades, key=lambda t: t.exit_t):
            cur = cur + 1 if t.r < 0 else 0
            worst = max(worst, cur)
        return worst

    @property
    def worst_day_r(self) -> float:
        days: dict = defaultdict(float)
        for t in self.trades:
            days[datetime.fromtimestamp(t.exit_t / 1000, NY).date()] += t.r
        return min(days.values(), default=0.0)

    def by(self, key) -> dict[str, list[Trade]]:
        out: dict[str, list[Trade]] = defaultdict(list)
        for t in self.trades:
            out[key(t)].append(t)
        return dict(out)


def trade_fee_r(entry: float, stop: float, fill_t: int, exit_t: int, fee_pct: float, swap_pct_day: float) -> float:
    """Commission (open + close) plus hourly swap for each started hour, in R."""
    risk = abs(entry - stop)
    if risk <= 0:
        return 0.0
    hours = max(0, math.ceil((exit_t - fill_t) / 3_600_000))
    cost_per_unit = entry * (2 * fee_pct / 100 + swap_pct_day / 100 / 24 * hours)
    return cost_per_unit / risk


def run(candles: dict[str, list[Candle]], settings: Settings, fee_pct: float = 0.0,
        swap_pct_day: float = 0.0) -> Result:
    res = Result(settings=settings, fee_pct=fee_pct, swap_pct_day=swap_pct_day)
    for sym, cs in candles.items():
        res.candles[sym] = len(cs)
        eng = Engine(sym, settings)
        fill_t = None
        for c in cs:
            for ev in eng.update(c):
                p = ev.plan
                if ev.kind == "ready":
                    res.setups += 1
                elif ev.kind == "skipped":
                    res.skipped[ev.message.split("skipped: ", 1)[-1]] += 1
                elif ev.kind == "filled":
                    fill_t = c.t
                elif ev.kind == "invalid":
                    reason = ev.message.split("setup off: ", 1)[-1]
                    res.not_filled[reason.split(":")[0]] += 1
                elif ev.kind in ("target", "stop", "ended") and p:
                    risk = abs(p.entry - p.stop)
                    if ev.kind == "target":
                        r, how = p.rr, "target"
                    elif ev.kind == "stop":
                        r, how = -1.0, "stop"
                    else:
                        r, how = (c.c - p.entry) * p.direction / risk, "time"
                    setup_t = int(p.setup_id.rsplit("-", 1)[1])
                    ft = fill_t or c.t
                    fee = trade_fee_r(p.entry, p.stop, ft, c.t, fee_pct, swap_pct_day)
                    res.trades.append(Trade(sym, p.direction, setup_t, ft, c.t, p.entry, p.stop,
                                            p.target, p.target_name, p.sweep_name, p.killzone, how, r - fee, fee))
                    fill_t = None
    return res


def apply_overrides(base: Settings, overrides: dict) -> Settings:
    fields = {f.name: f for f in dataclasses.fields(Settings)}
    clean = {}
    for k, v in overrides.items():
        if k not in fields:
            raise SystemExit(f"Unknown setting '{k}'. Valid: {', '.join(sorted(fields))}")
        default = getattr(base, k)
        if isinstance(v, str):
            if isinstance(default, bool):
                v = v.lower() in ("1", "true", "yes", "on")
            elif isinstance(default, int):
                v = int(v)
            elif isinstance(default, float):
                v = float(v)
        clean[k] = v
    return dataclasses.replace(base, **clean)


# ───────────────────────── reporting ─────────────────────────
def _ny(ms: int) -> str:
    return datetime.fromtimestamp(ms / 1000, NY).strftime("%d %b %H:%M")


def _row(name: str, trades: list[Trade]) -> str:
    n = len(trades)
    w = sum(t.r > 0 for t in trades)
    tot = sum(t.r for t in trades)
    return f"  {name:<14} {n:>4} trades  win {100 * w / n if n else 0:>4.0f}%  total {tot:>+7.1f}R  avg {tot / n if n else 0:>+5.2f}R"


def report(res: Result, risk_pct: float, show_trades: bool = True) -> str:
    L = []
    span = ", ".join(f"{s} {n}" for s, n in res.candles.items())
    L.append(f"Candles: {span}")
    L.append("")
    if show_trades and res.trades:
        L.append("Trades:")
        for t in sorted(res.trades, key=lambda t: t.fill_t):
            side = "LONG " if t.direction == 1 else "SHORT"
            L.append(f"  {_ny(t.fill_t)} NY  {t.symbol:<7} {side} sweep {t.sweep:<9} {t.killzone or '-':<6} "
                     f"→ {t.result:<6} {t.r:>+6.2f}R")
        L.append("")
    pf = res.profit_factor
    L += [
        "Summary",
        f"  Setups ready      {res.setups}",
        f"  Filled trades     {res.filled}   (target {sum(t.result == 'target' for t in res.trades)}, "
        f"stop {sum(t.result == 'stop' for t in res.trades)}, time limit {sum(t.result == 'time' for t in res.trades)})",
        f"  Never filled      {sum(res.not_filled.values())}   {dict(res.not_filled) if res.not_filled else ''}",
    ]
    if res.skipped:
        L.append(f"  Skipped by filter {sum(res.skipped.values())}   {dict(res.skipped)}")
    L += [
        f"  Win rate          {res.win_rate:.0%}",
        f"  Total             {res.total_r:+.1f}R   (avg {res.avg_r:+.2f}R per trade, after fees)",
        f"  Fees              {res.fees_r:.1f}R   (avg {res.fees_r / res.filled if res.filled else 0:.3f}R per trade · "
        f"{res.fee_pct:g}% per fill, {res.swap_pct_day:g}% swap per day)",
        f"  Profit factor     {'∞' if pf == float('inf') else f'{pf:.2f}'}",
        f"  Max drawdown      {res.max_drawdown_r:.1f}R   · worst losing streak {res.worst_streak} · worst day {res.worst_day_r:+.1f}R",
        "",
        f"At {risk_pct:g}% risk per trade:  return {res.total_r * risk_pct:+.1f}%  ·  max drawdown "
        f"{res.max_drawdown_r * risk_pct:.1f}%  ·  worst day {res.worst_day_r * risk_pct:+.1f}%",
    ]
    if res.worst_day_r * risk_pct <= -3:
        L.append("  ⚠ worst day would breach a 3% daily loss limit")
    if res.trades:
        L.append("")
        L.append("By market:")
        L += [_row(k, v) for k, v in sorted(res.by(lambda t: t.symbol).items())]
        L.append("By killzone:")
        L += [_row(k, v) for k, v in sorted(res.by(lambda t: t.killzone or "-").items())]
        L.append("By direction:")
        L += [_row(k, v) for k, v in sorted(res.by(lambda t: "LONG" if t.direction == 1 else "SHORT").items())]
    if res.filled < 100:
        L.append("")
        L.append(f"Note: {res.filled} trades is a small sample; treat these numbers as a rough guide, not proof.")
    return "\n".join(L)


def compare(candles: dict[str, list[Candle]], base: Settings, fee_pct: float = 0.0,
            swap_pct_day: float = 0.0) -> str:
    L = [f"{'Rules':<36} {'setups':>6} {'filled':>6} {'win%':>5} {'avg R':>6} {'total R':>8} {'PF':>5} {'maxDD':>6}",
         "─" * 84]
    for name, ov in PRESETS:
        r = run(candles, apply_overrides(base, ov), fee_pct, swap_pct_day)
        pf = r.profit_factor
        L.append(f"{name:<36} {r.setups:>6} {r.filled:>6} {r.win_rate:>5.0%} {r.avg_r:>+6.2f} {r.total_r:>+8.1f} "
                 f"{'∞' if pf == float('inf') else f'{pf:.2f}':>5} {r.max_drawdown_r:>5.1f}R")
    L.append("")
    L.append(f"Results are after fees ({fee_pct:g}% per fill, {swap_pct_day:g}% swap per day).")
    L.append("Each row changes only the listed rule (on top of your .env / --set settings).")
    L.append("Prefer rules that win on MANY trades and several markets; a big number on few trades is usually luck.")
    return "\n".join(L)


def write_csv(res: Result, path: str) -> None:
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["symbol", "direction", "setup_ny", "fill_ny", "exit_ny", "entry", "stop", "target",
                    "target_name", "sweep", "killzone", "result", "r_net", "fee_r"])
        for t in sorted(res.trades, key=lambda t: t.fill_t):
            w.writerow([t.symbol, "long" if t.direction == 1 else "short", _ny(t.setup_t), _ny(t.fill_t),
                        _ny(t.exit_t), t.entry, t.stop, t.target, t.target_name, t.sweep, t.killzone,
                        t.result, round(t.r, 3), round(t.fee_r, 4)])
