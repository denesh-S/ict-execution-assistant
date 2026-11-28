import pytest
import asyncio

from ictea.app import App
from ictea.config import Config
from ictea.engine import Engine, Event, READY

from test_engine import Settings, long_scenario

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
    name = "telegram"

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
    app.discord = FakeTg()
    app.discord.name = "discord"
    app.notifiers = [app.tg, app.discord]
    app.account_id = "acc_1"
    key = ("binance", "BTCUSDT")
    app.engines[key] = Engine("BTC", Settings())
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
    assert "LONG READY" in text and "Position sizing" in text
    assert "Risk         0.50% of $100,000 = $500" in text        # 0.5% risk on the fake $100k account
    assert "Leverage" in text and "max 10x" in text and "margin $" in text
    assert [b[0] for b in buttons] == ["✅ Place @ 0.25% SL", "✅ Place @ 0.5% SL", "✅ Place @ 1% SL", "❌ Skip"]
    assert "Risk buttons" in text and "1%  →" in text
    data = buttons[1][1]                      # the 0.5% button
    assert data.startswith("place:") and data.endswith(":0.5")

    asyncio.run(app.on_press(data, 1, app.tg))
    o = app.trade.placed[0]
    plan = app.engines[key].plan
    assert o["side"] == "buy" and o["market_id"] == "binance|BTCUSDT"
    assert o["limit_price"] == round(plan.entry, 8)
    assert o["stop_loss"] < o["limit_price"] < o["take_profit"]
    assert o["size"] > 0
    assert "Limit order placed" in app.tg.edits[-1][1]

    # pressing again must not double-place
    asyncio.run(app.on_press(data, 1, app.tg))
    assert len(app.trade.placed) == 1


def test_invalid_setup_cancels_resting_order():
    app, key = make_app()
    feed_until_ready(app, key)
    data = app.tg.sent[-1][1][0][1]
    asyncio.run(app.on_press(data, 1, app.tg))
    plan = app.engines[key].plan
    asyncio.run(app.on_event(key, Event("invalid", "BTC: setup off: test", plan)))
    assert app.trade.cancelled == ["ord_1"]


def test_skip_and_stale_press():
    app, key = make_app()
    feed_until_ready(app, key)
    data = app.tg.sent[-1][1][0][1]
    asyncio.run(app.on_press(data.replace("place", "skip"), 1, app.tg))
    asyncio.run(app.on_press(data, 1, app.tg))
    assert app.trade.placed == []
    assert "no longer active" in app.tg.edits[-1][1]


def test_alert_goes_to_both_apps_and_order_updates_both():
    app, key = make_app()
    feed_until_ready(app, key)
    assert "LONG READY" in app.tg.sent[-1][0] and "LONG READY" in app.discord.sent[-1][0]
    data = app.discord.sent[-1][1][0][1]
    asyncio.run(app.on_press(data, 1, app.discord))      # press on Discord
    assert len(app.trade.placed) == 1
    assert "Limit order placed" in app.tg.edits[-1][1]
    assert "Limit order placed" in app.discord.edits[-1][1]
    asyncio.run(app.on_press(data, 1, app.tg))           # pressing on Telegram after must not re-place
    assert len(app.trade.placed) == 1


class FakeUser:
    def __init__(self, uid):
        self.id = uid


class FakeResponse:
    def __init__(self):
        self.ephemeral, self.deferred = [], False

    async def send_message(self, text, ephemeral=False):
        self.ephemeral.append(text)

    async def defer(self):
        self.deferred = True


class FakeInteraction:
    def __init__(self, uid):
        self.user = FakeUser(uid)
        self.response = FakeResponse()
        self.message = type("M", (), {"id": 7})()


def test_discord_only_owner_can_press():
    from ictea.discord_bot import DiscordNotifier
    n = DiscordNotifier("token", 123, owner_id=42)
    pressed = []

    async def on_press(data, mid, src):
        pressed.append((data, mid))
    n._on_press = on_press

    stranger = FakeInteraction(99)
    asyncio.run(n.handle_press(stranger, "place:BTC-1"))
    assert pressed == [] and "Only the account owner" in stranger.response.ephemeral[0]

    owner = FakeInteraction(42)
    asyncio.run(n.handle_press(owner, "place:BTC-1"))
    assert pressed == [("place:BTC-1", 7)] and owner.response.deferred


def test_discord_buttons_disabled_without_owner():
    from ictea.discord_bot import DiscordNotifier
    n = DiscordNotifier("token", 123, owner_id=None)
    pressed = []

    async def on_press(*a):
        pressed.append(a)
    n._on_press = on_press
    who = FakeInteraction(42)
    asyncio.run(n.handle_press(who, "place:BTC-1"))
    assert pressed == [] and "DISCORD_OWNER_ID" in who.response.ephemeral[0]


def test_test_buttons_never_place_orders():
    app, key = make_app()
    app._test_done = asyncio.Event()
    asyncio.run(app.on_press("testplace:x", 1, app.discord))
    asyncio.run(app.on_press("testskip:x", 2, app.tg))
    assert app.trade.placed == []
    assert "No order was sent" in app.discord.edits[-1][1]
    assert "Skip button works" in app.tg.edits[-1][1]



def test_risk_button_sets_the_size():
    sizes = {}
    for idx, risk in ((0, 0.25), (2, 1.0)):
        app, key = make_app()
        feed_until_ready(app, key)
        data = app.tg.sent[-1][1][idx][1]
        asyncio.run(app.on_press(data, 1, app.tg))
        sizes[risk] = app.trade.placed[0]["size"]
        assert f"at {risk:g}% risk" in app.tg.edits[-1][1]
    assert sizes[1.0] == pytest.approx(4 * sizes[0.25], rel=0.01)


def test_forged_risk_value_is_refused():
    app, key = make_app()
    feed_until_ready(app, key)
    setup_id = app.tg.sent[-1][1][0][1].split(":")[1]
    asyncio.run(app.on_press(f"place:{setup_id}:5", 1, app.tg))   # 5% isn't an offered option
    assert app.trade.placed == []
    assert "not one of the allowed options" in app.tg.edits[-1][1]


def test_test_order_refuses_live_keys():
    from ictea.app import App as _App
    from ictea.config import Config as _Config
    live = _App(_Config(trade_key="fp_live_abc"))
    with pytest.raises(SystemExit) as e:
        asyncio.run(live.test_order())
    assert "SANDBOX" in str(e.value)
    none = _App(_Config(trade_key=""))
    with pytest.raises(SystemExit):
        asyncio.run(none.test_order())
