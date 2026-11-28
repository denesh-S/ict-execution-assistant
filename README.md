# ICT Execution Assistant

A Pine Script (v5) indicator for the **MyFundedPerps** chart that automates the repetitive parts of trading an ICT setup. It marks the levels, watches for the setup, and hands you a ready trade plan. You only decide yes or no.

> Built for prop traders. The trading day starts at **00:00 New York**, the same moment MFFP resets the daily loss limit.

The repo has two parts:

- **`ict_execution_assistant.pine`**: the chart indicator.
- **[`companion/`](companion/)**: a Python app built on the **MyFundedPerps WebSocket and REST API**. It watches the market for you, sends setups to Telegram and places the bracket order with one tap. Sizing comes from your live balance and remaining daily-loss room.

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

1. Copy `ict_execution_assistant.pine`.
2. Open the **Scripts** page, paste it into the editor and save. Any errors show in the Problems panel.
3. Add it to a trade chart. It works on intraday timeframes up to **1h**. Recommended: **1m–15m** on crypto.

## Settings

- **Levels:** toggle each level, and remove swept levels instead of greying them out.
- **Session boxes:** switch the Asia, London and New York boxes on or off and edit their times (`HHMM-HHMM`).
- **Custom boxes:** two extra boxes with your own name, times and colour, and optional high/low levels.
- **Timezone:** times default to **New York** (the ICT standard). You can type them in another zone instead (London, UTC, India, …).
- **Daylight saving is automatic:** every zone follows its own daylight-saving rules, so New York 07:00 stays New York 07:00 all year. In a zone without daylight saving, such as India, the boxes move by one hour in local time when the US clocks change (March and November).
- **Killzones and silver-bullet windows:** editable in the same timezone.
- **Setup detection:** swing strength, displacement strength, minimum FVG size, and wait limits for each stage.
- **Trade plan:** account size, risk %, entry at the FVG midpoint (CE) or edge, stop buffer, minimum and maximum R:R (targets beyond the maximum are skipped) and fallback target.

## Limitations

- The chart indicator can't place orders or send alerts, because MFFP's Pine engine ignores alerts. The [companion](companion/) does both.
- Position size doesn't include fees.
- The stop isn't checked on the candle that fills the entry.
- This is a decision aid, not financial advice.

## License

MIT
