import asyncio

from ictea.app import App
from ictea.config import Config
from ictea.engine import Engine, Event, READY

from test_engine import long_scenario

BTC_MARKET = {"symbol": "BTC", "coin": "BTCUSDT", "provider": "binance", "market_id": "binance|BTCUSDT",
              "size_step": 0.001, "min_size": 0.001, "min_notional": 10, "max_leverage": 10, "tick_size": 1e-8}


class FakeRest:
    is_sandbox = True

    def __init__(self):
        self.placed, self.cancelled = [], []

    async def account(self, _id):
        return {"balance": 100_000, "risk": {"available_balance": 100_000, "daily_loss_room": 3_000,
                                             "max_drawdown_room": 6_000}}

    async def place_limit_bracket(self, **kw):
        self.placed.append(kw)
        return {"id": "ord_1"}

    async def cancel_order(self, oid):
        self.cancelled.append(oid)


class FakeTg:
    def __init__(self):
        self.sent, self.edits = [], []

    async def send(self, text, buttons=None):
        self.sent.append((text, buttons))
        return len(self.sent)

    async def edit(self, mid, text):
        self.edits.append((mid, text))


def make_app():
    app = App(Config(trade_key="", telegram_token="", telegram_chat=""))
    app.trade, app.tg = FakeRest(), FakeTg()
    app.account_id = "acc_1"
    key = ("binance", "BTCUSDT")
    app.engines[key] = Engine("BTC")
    app.market_of["BTC"] = BTC_MARKET
    return app, key


def feed_until_ready(app, key):
    eng = app.engines[key]
    candles = long_scenario()
    for i, c in enumerate(candles):
        for ev in eng.update(c):
            asyncio.run(app.on_event(key, ev))
        if eng.st == READY:
            return candles[i + 1:]
    raise AssertionError("never became ready")


def test_ready_alert_has_buttons_and_place_sends_bracket():
    app, key = make_app()
    feed_until_ready(app, key)
    text, buttons = app.tg.sent[-1]
    assert "LONG READY" in text and "Size" in text
    data = buttons[0][1]
    assert data.startswith("place:")

    asyncio.run(app.on_press(data, 99))
    o = app.trade.placed[0]
    plan = app.engines[key].plan
    assert o["side"] == "buy" and o["market_id"] == "binance|BTCUSDT"
    assert o["limit_price"] == round(plan.entry, 8)
    assert o["stop_loss"] < o["limit_price"] < o["take_profit"]
    assert o["size"] > 0
    assert "Limit order placed" in app.tg.edits[-1][1]

    # pressing again must not double-place
    asyncio.run(app.on_press(data, 99))
    assert len(app.trade.placed) == 1


def test_invalid_setup_cancels_resting_order():
    app, key = make_app()
    feed_until_ready(app, key)
    data = app.tg.sent[-1][1][0][1]
    asyncio.run(app.on_press(data, 99))
    plan = app.engines[key].plan
    asyncio.run(app.on_event(key, Event("invalid", "BTC: setup off: test", plan)))
    assert app.trade.cancelled == ["ord_1"]


def test_skip_and_stale_press():
    app, key = make_app()
    feed_until_ready(app, key)
    data = app.tg.sent[-1][1][0][1]
    asyncio.run(app.on_press(data.replace("place", "skip"), 5))
    asyncio.run(app.on_press(data, 5))
    assert app.trade.placed == []
    assert "no longer active" in app.tg.edits[-1][1]
