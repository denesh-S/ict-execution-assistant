# ICT-EA Companion

The chart indicator shows you the setup. The companion **watches for you**, sends an alert to **Telegram and/or Discord**, and places the bracket order with one tap.

It's built on the **MyFundedPerps market-data WebSocket** and the **REST API**.

## Why

MFFP's Pine engine accepts `alert()` but never sends anything, so you have to sit and watch the chart. The companion runs the same Sweep → MSS → FVG logic on live candles and messages you on Telegram and/or Discord when a setup is ready:

```
🟢 BTC LONG READY · NY AM
Sweep Asia L → MSS → FVG 67,380.00–67,450.00

Entry        67,415.00 (limit order)
Stop-loss    67,160.00  (-1R)
Take-profit  68,050.00  (PDH · +2.49R)
📐 Position sizing
Risk         0.50% of $100,000 = $500 if stopped out
Position     0.392 BTC ≈ $26,427 (26% of account)
Leverage     1x (max 10x) · margin $26,427
Reward       $1,245 at take-profit

[ ✅ Place order ]  [ ❌ Skip ]
```

Tap **Place @ 0.25% / 0.5% / 1% SL** to send a limit order sized to that risk, with the stop-loss and take-profit attached.

![Setup alert in Discord](../docs/images/discord-alert.png)

![The bot starting: connected to MFFP market data and Discord](../docs/images/bot-console.png)

## Built for prop accounts

- **Sizing from your real account:** it reads `balance`, `available_balance`, `daily_loss_room` and `max_drawdown_room` from the API when you tap.
- **Loss-room guard:** one trade never risks more than 50% (configurable) of the loss room you have left today. With no room left, it refuses to place the order.
- **Auto-cancel:** if the setup is invalidated before the entry fills (FVG closed through, target hit first, time expired), the resting order is cancelled for you.
- **Fresh check on tap:** a stale button can't place an order; the setup must still be live.

## MyFundedPerps APIs used

| API | Use |
|---|---|
| WebSocket `candles.history` | Warm-up history for levels, sessions and swings |
| WebSocket `candles` channel | Live closed candles |
| `GET /v1/markets` | Market id, provider, coin, size step, minimums, max leverage |
| `GET /v1/accounts`, `GET /v1/accounts/{id}` | Balance and risk room for sizing |
| `POST /v1/orders` | Limit order with `take_profit_price` / `stop_loss_price`, with an idempotency key |
| `DELETE /v1/orders/{id}` | Cancel the order when a setup is invalidated |

## Setup

**Full step-by-step guide for Windows: [SETUP.md](SETUP.md).** Quick version:

```bash
cd companion
pip install -r requirements.txt
cp .env.example .env        # then fill in your keys
```

- **`MFFP_DATA_KEY`**: a **live** key with Read Only access. MFFP refuses sandbox keys on the market-data stream.
- **`MFFP_TRADE_KEY`**: an `fp_test_` key to trade in the **sandbox**, or an `fp_live_` key with Read And Trade. Leave it empty for alerts only.
- **Telegram**: create a bot with @BotFather, send it any message, then put the bot token and your chat id in `.env`.
- **Discord**: see below. You can run Telegram, Discord or both. When you press **Place order** in one app, the alert updates in both.

### Discord bot setup (about 10 minutes)

1. **Create the bot**
   - Go to https://discord.com/developers/applications, click **New Application** and name it (for example *ICT-EA*).
   - Open the **Bot** tab and click **Reset Token**. Copy the token into `DISCORD_BOT_TOKEN`, and keep it secret.
   - Leave all the "Privileged Gateway Intents" off. The bot doesn't need them.
2. **Invite it to your server**
   - Open **OAuth2 → URL Generator** and tick the scope **`bot`**.
   - Tick these bot permissions: **View Channels**, **Send Messages**, **Read Message History**.
   - Open the generated URL, pick your server and click **Authorize**.
3. **Get the IDs**
   - In Discord, go to **User Settings → Advanced** and turn on **Developer Mode**.
   - Right-click the alerts channel, choose **Copy Channel ID** and paste it into `DISCORD_CHANNEL_ID`.
   - Right-click your own name, choose **Copy User ID** and paste it into `DISCORD_OWNER_ID`.
4. Run `python -m ictea run`. A *"companion started"* message should appear in the channel.

**Sharing alerts with a community:** anyone in the channel can see the setups, but only `DISCORD_OWNER_ID` can press **Place order**. Everyone else gets a private "only the account owner…" notice. If no owner is set, the buttons are disabled for everyone.

## Commands

```bash
python -m ictea scan       # replay recent history and list every setup and its outcome
python -m ictea accounts   # list the accounts your trade key can see
python -m ictea run        # go live: alerts plus one-tap orders
python -m ictea backtest   # test the rules on months of history
```

## Backtest

```bash
python -m ictea backtest                                   # 60 days, SYMBOLS from .env
python -m ictea backtest --days 90 --symbols BTC,ETH,NAS100
python -m ictea backtest --compare                         # rule variations side by side
python -m ictea backtest --set stop_mode=fvg --set bias=trend --csv trades.csv
```

The backtest runs the same engine as the live bot over months of candles and scores each trade in R:
- **Target hit:** the plan's R:R.
- **Stop hit:** −1R. A candle that touches both the entry and the stop counts as a loss.
- **Time limit:** the open profit or loss when the limit is reached.

It reports win rate, total and average R, profit factor, max drawdown, worst losing streak and worst day, plus breakdowns by market, killzone and direction. Candles are cached in `companion/.cache/`, so only the first run downloads them.

Rules you can change with `--set`:

| Setting | Values | Meaning |
|---|---|---|
| `entry_mode` | `ce` / `edge` | Enter at the FVG midpoint or its edge |
| `stop_mode` | `sweep` / `fvg` | Stop beyond the sweep wick, or beyond the far side of the FVG |
| `bias` | `none` / `trend` / `pd` / `trend+pd` | Trade only with the long EMA trend, and/or only longs in discount and shorts in premium vs the midnight open |
| `sweep_levels` | `all` / `htf` | Any level, or only PDH/PDL/PWH/PWL sweeps |
| `min_rr`, `max_rr`, `fallback_rr` | numbers | Target selection |
| `setup_life`, `max_wait`, `fvg_wait` | candles | How long each stage may wait |
| `disp_mult`, `piv_len`, `min_fvg_atr`, `kz_only` | | Detection sensitivity |

**Fees:** results are after MyFundedPerps costs: commission on the entry and the exit, plus the hourly swap for as long as the trade is open. Set the rates with `FEE_PCT` and `SWAP_PCT_DAY` in `.env`:

| Asset class | `FEE_PCT` (per fill) | `SWAP_PCT_DAY` |
|---|---|---|
| Indices | 0.0025 | 0.015 |
| Crypto | 0.03 | 0.03 |

**Longer history:** some markets have more history on another venue. For example, Ostium has about 2 years of SP500 data, while the default venue has a few weeks. Use it for backtests with `--venue SP500=ostium`, or set `VENUES=SP500=ostium` in `.env`. `VENUES` also changes which venue the live bot trades, so for live use, prefer the default venue.

A rule is only worth switching on if it holds up over **many trades and several markets**. A big number from a handful of trades is usually luck.

`scan` is the quickest way to check the logic. It prints each setup with its entry, stop, target and result, then a summary.

## Tests

```bash
pip install pytest
python -m pytest
```

The tests cover the setup engine (a full long setup, entry modes, target selection, killzone filter, invalidation), sizing (loss-room cap, margin cap, minimums), and the app (bracket order body, no double-placing across Telegram and Discord, auto-cancel, stale buttons, and Discord's owner-only buttons).

## Notes

- The engine is a port of `ict_execution_assistant.pine`, so the chart and the alerts agree.
- It works on closed candles: an alert comes when the candle that completes the setup closes.
- This is a decision aid, not financial advice. You confirm every order.
