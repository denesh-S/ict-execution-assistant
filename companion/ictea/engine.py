"""Setup engine: a Python port of ict_execution_assistant.pine.

Feed it closed candles one at a time with ``Engine.update``. It returns the
events that happened on that candle (sweep, MSS, setup ready, fill, outcome,
invalidation). No network code lives here, so it is easy to test.

All session logic runs in New York time. The NY day starts at 00:00 NY, the
same moment MyFundedPerps resets the daily loss limit.
"""
from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field
from datetime import datetime
from zoneinfo import ZoneInfo

NY = ZoneInfo("America/New_York")

# Setup stages
IDLE, SWEPT, MSS, READY, IN_TRADE = 0, 1, 2, 3, 4


@dataclass
class Candle:
    t: int          # open time, Unix ms
    o: float
    h: float
    l: float
    c: float


@dataclass
class Level:
    name: str
    price: float
    kind: int       # 1 = buy-side liquidity (a high), -1 = sell-side (a low)
    born: int       # candle index it was created on
    live: bool = True


@dataclass
class Plan:
    setup_id: str
    symbol: str
    direction: int  # 1 long, -1 short
    entry: float
    stop: float
    target: float
    target_name: str
    rr: float
    fvg_top: float
    fvg_bot: float
    sweep_name: str
    killzone: str

    @property
    def side(self) -> str:
        return "buy" if self.direction == 1 else "sell"

    @property
    def label(self) -> str:
        return "LONG" if self.direction == 1 else "SHORT"


@dataclass
class Event:
    kind: str       # sweep | mss | ready | skipped | filled | target | stop | ended | invalid
    message: str
    plan: Plan | None = None


def _hhmm(s: str) -> int:
    return int(s[:2]) * 60 + int(s[2:4])


def window(spec: str) -> tuple[int, int]:
    """'0200-0500' -> (120, 300) minutes of the NY day."""
    a, b = spec.split("-")
    return _hhmm(a), _hhmm(b)


def in_window(minute: int, win: tuple[int, int]) -> bool:
    start, end = win
    if start < end:
        return start <= minute < end
    return minute >= start or minute < end   # wraps past midnight


@dataclass
class Settings:
    session_tz: str = "America/New_York"   # timezone the KILLZONE times are written in (ICT: New York)
    # Session boxes: real market hours, each in its own city's time (each follows its own DST)
    asia: str = "0900-1530"
    asia_tz: str = "Asia/Tokyo"
    london: str = "0800-1630"
    london_tz: str = "Europe/London"
    new_york: str = "0930-1600"
    ny_tz: str = "America/New_York"
    kz_london: str = "0200-0500"
    kz_ny_am: str = "0700-1000"
    kz_ny_pm: str = "1330-1600"
    kz_only: bool = True
    piv_len: int = 3
    disp_mult: float = 1.5
    min_fvg_atr: float = 0.10
    max_wait: int = 30
    fvg_wait: int = 10
    setup_life: int = 60
    entry_mode: str = "ce"          # "ce" (FVG midpoint) or "edge"
    sl_buf_atr: float = 0.10
    min_rr: float = 2.0
    max_rr: float = 5.0             # skip liquidity targets further than this
    fallback_rr: float = 2.0
    atr_len: int = 14
    body_len: int = 20
    stop_mode: str = "sweep"        # "sweep" (beyond the sweep wick) or "fvg" (beyond the far side of the FVG)
    bias: str = "none"              # "none" | "trend" (with EMA) | "pd" (discount/premium vs midnight open) | "trend+pd"
    bias_len: int = 600             # EMA length for the trend bias (600 × 5m ≈ 50h)
    sweep_levels: str = "all"       # "all" or "htf" (only PDH/PDL/PWH/PWL sweeps start setups)


HTF_LEVELS = {"PDH", "PDL", "PWH", "PWL"}


class Engine:
    def __init__(self, symbol: str, settings: Settings | None = None):
        self.symbol = symbol
        self.s = s = settings or Settings()
        self.sess_tz = ZoneInfo(s.session_tz)
        self.session_zones = [("Asia", ZoneInfo(s.asia_tz), window(s.asia), "a", "_prev_in_asia"),
                              ("London", ZoneInfo(s.london_tz), window(s.london), "l", "_prev_in_london"),
                              ("NY", ZoneInfo(s.ny_tz), window(s.new_york), "n", "_prev_in_ny")]
        self.w_asia = window(s.asia)
        self.w_london = window(s.london)
        self.w_ny = window(s.new_york)
        self.kzs = [("London", window(s.kz_london)),
                    ("NY AM", window(s.kz_ny_am)),
                    ("NY PM", window(s.kz_ny_pm))]

        self.idx = -1
        self.last_t: int | None = None

        # indicator buffers
        self._win = deque(maxlen=2 * s.piv_len + 1)    # (high, low, idx)
        self._last3 = deque(maxlen=3)                   # candles for FVG checks
        self._bodies = deque(maxlen=s.body_len)
        self._tr_seed: list[float] = []
        self.atr: float | None = None
        self.ema: float | None = None
        self.midnight_open: float | None = None
        self._prev_close: float | None = None

        # day / week
        self._prev_date = None
        self._prev_mdow: int | None = None
        self.d_hi = self.d_lo = self.pdh = self.pdl = None
        self.w_hi = self.w_lo = self.pwh = self.pwl = None
        self.days_seen = 0
        self.weeks_seen = 0
        self.pwh_taken = self.pwl_taken = False

        # sessions
        self._prev_in_asia = False
        self._prev_in_london = False
        self._prev_in_ny = False
        self.a_hi = self.a_lo = self.l_hi = self.l_lo = self.n_hi = self.n_lo = None

        self.levels: list[Level] = []
        self.last_sh: float | None = None
        self.last_sl: float | None = None

        # setup state
        self.st = IDLE
        self.dir = 0
        self.sw_name = ""
        self.sw_bar = 0
        self.sw_ext = 0.0
        self.mss_lvl = 0.0
        self.st_bar = 0
        self.disp_seen = False
        self.fvg_top: float | None = None
        self.fvg_bot: float | None = None
        self.plan: Plan | None = None
        self.last_msg = "Waiting for sweep"
        self.kz_name = ""
        self.sw_kz = ""

    # ───────────────────────── helpers ─────────────────────────
    def _reset(self, msg: str) -> None:
        self.st = IDLE
        self.last_msg = msg

    def _update_indicators(self, c: Candle) -> None:
        tr = c.h - c.l if self._prev_close is None else max(
            c.h - c.l, abs(c.h - self._prev_close), abs(c.l - self._prev_close))
        n = self.s.atr_len
        if self.atr is None:
            self._tr_seed.append(tr)
            if len(self._tr_seed) == n:
                self.atr = sum(self._tr_seed) / n
        else:
            self.atr = (self.atr * (n - 1) + tr) / n
        self._prev_close = c.c
        k = 2 / (self.s.bias_len + 1)
        self.ema = c.c if self.ema is None else self.ema + k * (c.c - self.ema)
        self._bodies.append(abs(c.c - c.o))
        self._last3.append(c)

        # confirmed swing points (center of the window)
        self._win.append((c.h, c.l, self.idx))
        p = self.s.piv_len
        if len(self._win) == 2 * p + 1:
            highs = [w[0] for w in self._win]
            lows = [w[1] for w in self._win]
            ch, cl = highs[p], lows[p]
            if ch > max(highs[:p]) and ch >= max(highs[p + 1:]):
                self.last_sh = ch
            if cl < min(lows[:p]) and cl <= min(lows[p + 1:]):
                self.last_sl = cl

    @property
    def avg_body(self) -> float | None:
        if len(self._bodies) < self.s.body_len:
            return None
        return sum(self._bodies) / len(self._bodies)

    def _gaps(self) -> tuple[tuple[float, float] | None, tuple[float, float] | None]:
        """(bull_fvg, bear_fvg) formed by the last three candles, as (top, bottom)."""
        if len(self._last3) < 3 or self.atr is None:
            return None, None
        c0, _, c2 = self._last3[0], self._last3[1], self._last3[2]
        min_size = self.s.min_fvg_atr * self.atr
        bull = (c2.l, c0.h) if c2.l > c0.h and c2.l - c0.h >= min_size else None
        bear = (c0.l, c2.h) if c2.h < c0.l and c0.l - c2.h >= min_size else None
        return bull, bear

    # ───────────────────────── main step ─────────────────────────
    def update(self, c: Candle) -> list[Event]:
        """Process one CLOSED candle. Returns events that happened on it."""
        if self.last_t is not None and c.t <= self.last_t:
            return []
        self.last_t = c.t
        self.idx += 1
        i = self.idx
        s = self.s
        events: list[Event] = []
        prev_st = self.st
        stopped_on_fill = False

        dt = datetime.fromtimestamp(c.t / 1000, tz=NY)          # trading day: New York midnight
        st = dt.astimezone(self.sess_tz)
        minute = st.hour * 60 + st.minute                         # session clock (DST-aware)
        date = dt.date()
        mdow = dt.weekday()     # Mon=0 … Sun=6
        new_day = self._prev_date is not None and date != self._prev_date
        new_week = new_day and self._prev_mdow is not None and mdow < self._prev_mdow
        self._prev_date, self._prev_mdow = date, mdow

        self.kz_name = next((n for n, w in self.kzs if in_window(minute, w)), "")
        in_kz = self.kz_name != ""

        self._update_indicators(c)

        # day / week ranges
        if new_week:
            self.pwh, self.pwl = self.w_hi, self.w_lo
            self.w_hi, self.w_lo = c.h, c.l
            self.weeks_seen += 1
            self.pwh_taken = self.pwl_taken = False
        else:
            self.w_hi = c.h if self.w_hi is None else max(self.w_hi, c.h)
            self.w_lo = c.l if self.w_lo is None else min(self.w_lo, c.l)
        if new_day:
            self.pdh, self.pdl = self.d_hi, self.d_lo
            self.d_hi, self.d_lo = c.h, c.l
            self.days_seen += 1
        else:
            self.d_hi = c.h if self.d_hi is None else max(self.d_hi, c.h)
            self.d_lo = c.l if self.d_lo is None else min(self.d_lo, c.l)

        # 1) sweep check on existing levels
        for lv in self.levels:
            if not lv.live or i <= lv.born:
                continue
            if (lv.kind == 1 and c.h > lv.price) or (lv.kind == -1 and c.l < lv.price):
                lv.live = False
                if lv.name == "PWH":
                    self.pwh_taken = True
                if lv.name == "PWL":
                    self.pwl_taken = True
                nd = 1 if lv.kind == -1 else -1
                tgt = self.last_sh if nd == 1 else self.last_sl
                ok_tgt = tgt is not None and (tgt > c.c if nd == 1 else tgt < c.c)
                # an opposite sweep may not hijack a setup in progress (e.g. the MSS leg taking London H)
                free = self.st == IDLE or (nd == self.dir and self.st != IN_TRADE)
                ok_lvl = s.sweep_levels != "htf" or lv.name in HTF_LEVELS
                if (not s.kz_only or in_kz) and ok_tgt and free and ok_lvl:
                    self.dir = nd
                    self.sw_name = lv.name
                    self.sw_kz = self.kz_name
                    self.sw_bar = i
                    self.sw_ext = c.l if nd == 1 else c.h
                    self.mss_lvl = tgt
                    self.st = SWEPT
                    self.st_bar = i
                    self.disp_seen = False
                    self.fvg_top = self.fvg_bot = None
                    self.last_msg = f"Swept {lv.name}"
                    events.append(Event("sweep", f"{self.symbol}: {lv.name} swept "
                                        f"({'sell' if nd == 1 else 'buy'}-side liquidity) in {self.kz_name or 'no killzone'}"
                                        f" → watching for {'LONG' if nd == 1 else 'SHORT'} MSS beyond {tgt:g}"))

        # 2) new NY day: fresh levels
        if new_day:
            self.midnight_open = c.o
            self.levels = []
            if self.weeks_seen >= 2:
                if not self.pwh_taken:
                    self.levels.append(Level("PWH", self.pwh, 1, i))
                if not self.pwl_taken:
                    self.levels.append(Level("PWL", self.pwl, -1, i))
            if self.days_seen >= 2:
                self.levels.append(Level("PDH", self.pdh, 1, i))
                self.levels.append(Level("PDL", self.pdl, -1, i))

        # 3) sessions
        for name, zone, win, attr, prev_attr in self.session_zones:
            local = dt.astimezone(zone)
            inside = in_window(local.hour * 60 + local.minute, win)
            was = getattr(self, prev_attr)
            hi_attr, lo_attr = f"{attr}_hi", f"{attr}_lo"
            if inside and not was:
                setattr(self, hi_attr, c.h)
                setattr(self, lo_attr, c.l)
            elif inside:
                setattr(self, hi_attr, max(getattr(self, hi_attr), c.h))
                setattr(self, lo_attr, min(getattr(self, lo_attr), c.l))
            if not inside and was and getattr(self, hi_attr) is not None:
                self.levels.append(Level(f"{name} H", getattr(self, hi_attr), 1, i))
                self.levels.append(Level(f"{name} L", getattr(self, lo_attr), -1, i))
            setattr(self, prev_attr, inside)

        # 4) setup engine
        bull, bear = self._gaps()
        body = abs(c.c - c.o)
        avg_body = self.avg_body

        if new_day and self.st in (SWEPT, MSS, READY):     # an open trade keeps running past midnight
            self._reset("New day: waiting for sweep")

        if self.st == SWEPT and i > self.sw_bar:
            self.sw_ext = min(self.sw_ext, c.l) if self.dir == 1 else max(self.sw_ext, c.h)
            directional = c.c > c.o if self.dir == 1 else c.c < c.o
            if directional and avg_body is not None and body >= s.disp_mult * avg_body:
                self.disp_seen = True
            gap = bull if self.dir == 1 else bear
            if gap and i - 2 >= self.sw_bar:
                self.fvg_top, self.fvg_bot = gap
            broke = c.c > self.mss_lvl if self.dir == 1 else c.c < self.mss_lvl
            if broke and self.disp_seen:
                self.st = MSS if self.fvg_top is None else READY
                self.st_bar = i
                self.last_msg = "MSS confirmed"
                events.append(Event("mss", f"{self.symbol}: MSS confirmed at {self.mss_lvl:g} with displacement"))
            elif broke:
                self._reset("Cancelled: break had no displacement")
            elif i - self.sw_bar > s.max_wait:
                self._reset(f"Expired: no MSS after {self.sw_name} sweep")

        if self.st == MSS and i > self.st_bar:
            gap = bull if self.dir == 1 else bear
            if (c.c < self.sw_ext) if self.dir == 1 else (c.c > self.sw_ext):
                self._reset("Invalidated: sweep extreme broken")
            elif gap:
                self.fvg_top, self.fvg_bot = gap
                self.st = READY
                self.st_bar = i
            elif i - self.st_bar > s.fvg_wait:
                self._reset("Expired: no FVG after MSS")

        if self.st == READY and i > self.st_bar and self.plan:
            p = self.plan
            if (c.c < self.fvg_bot) if self.dir == 1 else (c.c > self.fvg_top):
                self._reset("Invalidated: FVG closed through")
            elif (c.h >= p.target) if self.dir == 1 else (c.l <= p.target):
                self._reset("Missed: target hit before entry")
            elif (c.l <= p.entry) if self.dir == 1 else (c.h >= p.entry):
                self.st = IN_TRADE
                self.st_bar = i
                self.last_msg = "Entry filled"
                if (c.l <= p.stop) if self.dir == 1 else (c.h >= p.stop):
                    # filled and stopped on the same candle: count it as a loss (we can't know the order)
                    events.append(Event("filled", f"{self.symbol}: price reached entry {p.entry:g}", p))
                    stopped_on_fill = True
                    self._reset("Stop hit (-1R)")
                    events.append(Event("stop", f"{self.symbol}: {p.label} stop hit (-1R)", p))
            elif i - self.st_bar > s.setup_life:
                self._reset("Expired: price never returned to entry")

        if self.st == IN_TRADE and i > self.st_bar and self.plan:
            p = self.plan
            if (c.l <= p.stop) if self.dir == 1 else (c.h >= p.stop):
                self._reset("Stop hit (-1R)")
                events.append(Event("stop", f"{self.symbol}: {p.label} stop hit (-1R)", p))
            elif (c.h >= p.target) if self.dir == 1 else (c.l <= p.target):
                self._reset(f"Target hit (+{p.rr:.1f}R) at {p.target_name}")
                events.append(Event("target", f"{self.symbol}: {p.label} target hit at {p.target_name} (+{p.rr:.1f}R)", p))
            elif i - self.st_bar > s.setup_life:
                self._reset("Setup ended (time)")
                events.append(Event("ended", f"{self.symbol}: {p.label} setup ended (time limit)", p))

        # 5) a setup just became ready → build the plan
        if self.st == READY and self.st_bar == i:
            plan, why = self._build_plan(c)
            if plan:
                self.plan = plan
                events.append(Event("ready", f"{self.symbol}: {plan.label} setup ready", plan))
            else:
                self._reset(f"Skipped: {why}")
                events.append(Event("skipped", f"{self.symbol}: setup skipped: {why}"))

        # transitions out of READY / into IN_TRADE
        if prev_st == READY and self.st == IN_TRADE:
            events.append(Event("filled", f"{self.symbol}: price reached entry {self.plan.entry:g}", self.plan))
        elif prev_st == READY and self.st not in (READY, IN_TRADE) and not stopped_on_fill:
            reason = self.last_msg if self.st == IDLE else "replaced by a new sweep"
            events.append(Event("invalid", f"{self.symbol}: setup off: {reason}", self.plan))

        return events

    def _build_plan(self, c: Candle) -> tuple[Plan | None, str]:
        s = self.s
        if self.fvg_top is None or self.atr is None:
            return None, "no FVG"
        top, bot = self.fvg_top, self.fvg_bot
        if s.entry_mode == "edge":
            entry = top if self.dir == 1 else bot
        else:
            entry = (top + bot) / 2
        if s.stop_mode == "fvg":
            anchor = bot if self.dir == 1 else top
        else:
            anchor = self.sw_ext
        stop = anchor - s.sl_buf_atr * self.atr if self.dir == 1 else anchor + s.sl_buf_atr * self.atr
        risk = abs(entry - stop)
        if risk <= 0:
            return None, "zero risk"
        if "trend" in s.bias and self.ema is not None and (entry > self.ema) != (self.dir == 1):
            return None, "against the trend bias"
        if "pd" in s.bias and self.midnight_open is not None and (entry < self.midnight_open) != (self.dir == 1):
            return None, "long in premium / short in discount (vs midnight open)"
        target, target_name = None, ""
        for lv in self.levels:
            if not lv.live or lv.kind != self.dir:
                continue
            rr = (lv.price - entry if self.dir == 1 else entry - lv.price) / risk
            if s.min_rr <= rr <= s.max_rr and (target is None or (lv.price < target if self.dir == 1 else lv.price > target)):
                target, target_name = lv.price, lv.name
        if target is None:
            fb = min(s.fallback_rr, s.max_rr)
            target = entry + fb * risk * self.dir
            target_name = f"{fb:g}R (no level)"
        return Plan(
            setup_id=f"{self.symbol}-{c.t}",
            symbol=self.symbol,
            direction=self.dir,
            entry=entry,
            stop=stop,
            target=target,
            target_name=target_name,
            rr=abs(target - entry) / risk,
            fvg_top=top,
            fvg_bot=bot,
            sweep_name=self.sw_name,
            killzone=self.sw_kz,            # killzone the sweep happened in
        ), ""
