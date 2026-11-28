# ICT Execution Assistant

**MFFP share code: `MFP-6KH3-ZE83`** · Pine indicator + API companion bot · MIT licensed

A Pine Script (v5) indicator for the **MyFundedPerps** chart that automates the repetitive parts of trading an ICT setup. It marks the levels, watches for the setup, and hands you a ready trade plan. You only decide yes or no.

> Built for prop traders. The trading day starts at **00:00 New York**, the same moment MFFP resets the daily loss limit.

![The indicator on the MFFP chart: session boxes, levels, a swept Asia low, LONG entry / SL / TP and the checklist panel](docs/images/indicator-chart.png)

![A setup alert in Discord with stop-loss, take-profit and position sizing](docs/images/discord-alert.png)

The repo has three parts:

- **`ict_execution_assistant.pine`**: the chart indicator.
- **[`companion/`](companion/)**: a Python app built on the **MyFundedPerps WebSocket and REST API**. It watches the market for you, sends setups to Telegram and places the bracket order with one tap. Sizing comes from your live balance and remaining daily-loss room.
- **[`perp_to_futures.pine`](#perp--futures-size)**: a small extra indicator that converts your perp order size into futures contracts.

## What it removes from your routine

| Manual step | Indicator |
|---|---|
| Mark PDH/PDL, PWH/PWL, midnight open, 08:30 open | Drawn automatically every day |
| Draw Asia, London and New York session ranges | Session boxes plus high/low levels |
| Shade killzones and silver-bullet windows, check the clock | Background shading in New York time |
| Watch for a liquidity sweep | Swept levels are crossed out (✕) and labelled |
| Spot the MSS with displacement | Detected and marked with an MSS line |
| Find the FVG | FVG box drawn on the setup |
| Pick entry, stop and target | Entry at the FVG, stop beyond the sweep, target at the next untaken level |
| Calculate R:R and size | Shown in the panel from your account size and risk % |

## Panel

```
ICT-EA        LONG
Killzone      ✅ NY AM
Sweep         ✅ Asia L
MSS + disp.   ✅ 67,610
FVG           ✅ 67,380 – 67,450
Entry         67,415 (CE)
Stop          67,160  (beyond sweep)
Target        68,050  (PDH)
R:R           2.49R
Size          0.3922  ≈ $26,440  (risk $500)
Status        LONG READY: limit at 67,415
```

## How a setup is detected

1. **Sweep:** a key level is taken, by default only inside a killzone. A low taken starts a long candidate; a high taken starts a short candidate.
2. **MSS with displacement:** price closes beyond the last swing high or low, with at least one strong candle in the move.
3. **FVG:** a fair value gap forms in that move.
4. **Plan:** entry, stop, target, R:R and size are fixed. The panel then follows the setup through *ready → in trade → target hit / stop hit*, or tells you why it was dropped (expired, no displacement, FVG closed through, missed).

## Install on MyFundedPerps

**Quickest: add it with the share code**

1. On the MFFP trade page, click **</> Scripts** in the chart toolbar (beside Alerts).
2. Paste the share code **`MFP-6KH3-ZE83`** into the share code field and click **Add**.
3. Turn on **On Trade** to show it on your charts.

You can also find it as **"ICT Execution Assistant"** in the Scripts **Public Library**, or open the [share link](https://myfundedperpetuals.com/scripts/shared/yAGJp_bf3UOBOzr0HsWx-vy1iToSu-QU3SsAlhMjikU).

**Or from this repo:** copy `ict_execution_assistant.pine`, then in **</> Scripts** click **Import**, paste it and save.

It works on intraday timeframes up to **1h**; **1m–15m** is recommended. Set **Account size** and **Risk %** in the indicator settings.

## Settings

- **Levels:** toggle each level, and remove swept levels instead of greying them out.
- **Session boxes:** real market hours, each in its own city's time: **Asia** 09:00–15:30 Tokyo, **London** 08:00–16:30 London, **New York** 09:30–16:00 New York. Each box has its own switch, times and timezone.
- **Daylight saving is automatic:** each city follows its own rules (Japan has none; the UK and US change on different dates). In India time that's Asia 05:30, London 13:30 in winter (12:30 in summer), New York 20:00 in winter (19:00 in summer).
- **Custom boxes:** two extra boxes with your own name, times, timezone and colour, and optional high/low levels.
- **Killzones and silver-bullet windows:** ICT times in New York time (London 02:00–05:00, NY AM 07:00–10:00, NY PM 13:30–16:00); editable.
- **Setup detection:** swing strength, displacement strength, minimum FVG size, and wait limits for each stage.
- **Trade plan:** account size, risk %, entry at the FVG midpoint (CE) or edge, stop buffer, minimum and maximum R:R (targets beyond the maximum are skipped) and fallback target.

## Limitations

- The chart indicator can't place orders or send alerts, because MFFP's Pine engine ignores alerts. The [companion](companion/) does both.
- Position size doesn't include fees.
- The stop isn't checked on the candle that fills the entry.
- This is a decision aid, not financial advice.

## Perp → Futures Size

**MFFP share code: `MFP-H28G-0141`** · file: [`perp_to_futures.pine`](perp_to_futures.pine)

For traders coming from futures. On perps you size in dollars, not contracts, so it's hard to tell whether you're trading 1 micro or 5. Type your order size (the number in MFFP's **Size (USD)** box, with leverage) into the indicator's settings and the panel shows:

| Row | Meaning |
|---|---|
| **Order size** | the size you typed |
| **Contract size** | what that equals in micros and minis |
| **Per point** | how much you make or lose for each 1-point move |

Example: $72,914 on SP500 at 7,282 → **2 MES (0.2 ES)**, **±$10.01 per point**.

Contracts: ES / MES, NQ / MNQ, YM / MYM, RTY / M2K, GC / MGC, CL / MCL, BTC / MBT, ETH / MET. Pick the one that matches the chart (ES for SP500, NQ for NAS100).

Pine scripts can't read the MFFP order panel, so the size has to be typed into the settings; it doesn't update live from the slider.

## License

MIT
