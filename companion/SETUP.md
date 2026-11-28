# ICT-EA Companion: step-by-step setup (Windows)

This guide gets you from zero to **live setup alerts in Discord and/or Telegram**, using only a **live Read Only** MyFundedPerps API key. No challenge purchase is needed.

One-tap order placement is switched on later, once you have a sandbox (`fp_test_`) key. See **Step 10**.

---

## Step 0: What you need

| Item | Notes |
|---|---|
| Windows PC | It must stay on while the bot runs |
| Python 3.11 or newer | Check with `python --version` in PowerShell |
| MyFundedPerps account | To create the API key |
| Discord and/or Telegram | Where the alerts are sent. You need at least one |

If Python is missing, install it from https://www.python.org/downloads/ and tick **"Add python.exe to PATH"** during setup.

---

## Step 1: Open PowerShell in the companion folder

1. Press **Win + R**, type `powershell` and press **Enter**.
2. Go to the folder:
   ```powershell
   cd E:\trade\mffp\companion
   ```
   If you're setting up on another PC, download the code first:
   ```powershell
   git clone https://github.com/denesh-S/ict-execution-assistant.git
   cd ict-execution-assistant\companion
   ```

---

## Step 2: Install the packages

```powershell
python -m pip install -r requirements.txt
```

You should see `Successfully installed ...` at the end, or `Requirement already satisfied` for packages you already have.

---

## Step 3: Create your settings file (`.env`)

```powershell
copy .env.example .env
notepad .env
```

Notepad opens the file. Keep it open; you'll fill it in over the next steps.

> `.env` holds your secret keys. It's in `.gitignore`, so it's never uploaded to GitHub. Don't share it.

---

## Step 4: Create the MyFundedPerps API key

1. Log in at https://myfundedperpetuals.com.
2. Open **Settings → API keys** (https://myfundedperpetuals.com/settings?section=api-keys).
3. Create a new key:
   - **Name:** `ict-ea data`
   - **Access:** **Read Only**
4. Copy the key (it starts with `fp_live_`). It may be shown only once.
5. In Notepad, set:
   ```
   MFFP_DATA_KEY=fp_live_paste_your_key_here
   MFFP_TRADE_KEY=
   ```
   Leave `MFFP_TRADE_KEY` **empty** for now.

> A Read Only key can't place or cancel trades. The bot uses it only to stream prices.

---

## Step 5: Set up the Discord bot (skip if you only want Telegram)

### 5a. Create the bot
1. Go to https://discord.com/developers/applications and log in.
2. Click **New Application**, name it `ICT-EA` and click **Create**.
3. In the left menu, click **Bot**.
4. Click **Reset Token**, then **Yes, do it!**, then **Copy**.
5. In Notepad, set `DISCORD_BOT_TOKEN=paste_token_here`.
6. On the same Bot page, leave all three **Privileged Gateway Intents** turned **off**.

### 5b. Invite the bot to your server
1. In the left menu, click **OAuth2 → URL Generator**.
2. Under **Scopes**, tick **bot**.
3. Under **Bot Permissions**, tick:
   - **View Channels**
   - **Send Messages**
   - **Read Message History**
4. Copy the **Generated URL** at the bottom and open it in your browser.
5. Pick your server and click **Authorize**. The bot now appears in the server's member list, shown as offline until you run it.

If you don't have a server yet: in Discord, click **+** in the server list, then **Create My Own**. Add a channel such as `#ict-alerts`.

### 5c. Copy the channel and user IDs
1. In Discord, open **User Settings** (the ⚙ next to your name), then **Advanced**, and turn on **Developer Mode**.
2. Right-click the alerts channel (for example `#ict-alerts`), choose **Copy Channel ID**, and paste it into `DISCORD_CHANNEL_ID=`.
3. Right-click **your own name** (in the member list or on any message you sent), choose **Copy User ID**, and paste it into `DISCORD_OWNER_ID=`.

> Only the user in `DISCORD_OWNER_ID` can press **Place order**. Other members see the alerts but can't trade on your account.

---

## Step 6: Set up the Telegram bot (skip if you only want Discord)

1. In Telegram, search for **@BotFather** and open the chat.
2. Send `/newbot`.
3. Give it a name (for example `ICT EA Alerts`), then a username ending in `bot` (for example `my_ictea_bot`).
4. BotFather replies with a token like `123456789:AAH...`. Paste it into `TELEGRAM_BOT_TOKEN=`.
5. Open your new bot's chat and press **Start**, or send it any message. The bot can't message you until you do.
6. Search for **@userinfobot**, press **Start**, and it replies with your **Id** (a number). Paste it into `TELEGRAM_CHAT_ID=`.

---

## Step 7: Check your `.env` and save

It should look like this, with your values:

```
MFFP_DATA_KEY=fp_live_xxxxxxxxxxxxxxxx
MFFP_TRADE_KEY=
MFFP_ACCOUNT_ID=

SYMBOLS=BTC,ETH
INTERVAL=5m
HISTORY_CANDLES=2500

RISK_PCT=0.5
LOSS_ROOM_GUARD=0.5
ACCOUNT_SIZE=100000

TELEGRAM_BOT_TOKEN=123456789:AAHxxxxxxxxxxxxxxxx
TELEGRAM_CHAT_ID=987654321

DISCORD_BOT_TOKEN=MTIzNDU2Nzg5.xxxxxx.xxxxxxxxxxxx
DISCORD_CHANNEL_ID=112233445566778899
DISCORD_OWNER_ID=998877665544332211

NOTIFY_STEPS=true
KZ_ONLY=true
ENTRY_MODE=ce
MIN_RR=2
FALLBACK_RR=2
DISPLACEMENT=1.5
SWING_STRENGTH=3
```

- **SYMBOLS:** any MFFP symbols, comma separated (for example `BTC,ETH,SOL,XAU`).
- **ACCOUNT_SIZE:** the account size the alerts use to calculate position size, until a trade key is set.
- **NOTIFY_STEPS=true:** also message on each sweep and MSS. Set it to `false` for "setup ready" alerts only.

Below these, `.env` has a **Strategy rules** section (`STOP_MODE`, `BIAS`, `SWEEP_LEVELS`, the killzone times, and so on). Each one is explained in `.env.example`. Leave them at their defaults until a backtest shows a change is worth it (see **Step 12**).

Press **Ctrl + S** to save, then close Notepad.

---

## Step 8: Test with a history scan

```powershell
python -m ictea scan
```

This downloads about 9 days of 5-minute candles and replays them through the setup engine. It sends no alerts and places no orders. You should see something like:

```
══ BTC · 2500 × 5m candles (Wed 19 Nov 04:10 NY → Fri 28 Nov 12:25 NY) ══
Thu 20 Nov 07:40 NY  LONG  READY  sweep Asia L    entry 91,250.00  SL 90,880.00  TP 92,400.00 (PDH, 3.1R)
Thu 20 Nov 07:55 NY        BTC: price reached entry 91250
Thu 20 Nov 09:10 NY        BTC: LONG target hit at PDH (+3.1R)
...
Setups: 6 · filled→target 2 · stop 1 · time-out 0 · never filled/invalid 3
```

Open the MFFP chart with the indicator at the same times and check that the setups match. If you get an error instead, see **Troubleshooting** below.

---

## Step 9: Go live

```powershell
python -m ictea run
```

- A **"ICT-EA companion started"** message should appear in Discord and/or Telegram within a few seconds.
- The bot loads history, then watches live candles. **Keep the PowerShell window open.** Closing it stops the bot.
- To stop it, press **Ctrl + C**.

**When to expect alerts:** setups only form inside the killzones, in New York time:

| Killzone | New York time |
|---|---|
| London | 02:00 – 05:00 |
| NY AM | 07:00 – 10:00 |
| NY PM | 13:30 – 16:00 |

New York is UTC−5 in winter and UTC−4 in summer, so convert to your local time. Some days have no setup at all. That's normal: the bot only alerts when the full sequence happens.

---

## Step 10 (later): Turn on one-tap orders

This needs a sandbox key. Apply to the Builders Program (https://myfundedperpetuals.com/builders); sandbox access starts once you're accepted.

1. **Settings → API keys:** create a **Test (Sandbox)** key (it starts with `fp_test_`).
2. In `.env`, set `MFFP_TRADE_KEY=fp_test_xxxxxxxx`.
3. List your sandbox accounts:
   ```powershell
   python -m ictea accounts
   ```
   Copy the account id into `MFFP_ACCOUNT_ID=`. If you leave it empty, the first active account is used.
4. Restart: `python -m ictea run`. Alerts now show **✅ Place order** and **❌ Skip** buttons.

When you press **Place order**, the bot:
- reads your live balance and remaining daily-loss room;
- sizes the trade so it never risks more than `LOSS_ROOM_GUARD` (50%) of the room left;
- places a **limit order with the stop-loss and take-profit attached**;
- **cancels the order automatically** if the setup is invalidated before it fills.

For real trading later, use a **live Read And Trade** key in `MFFP_TRADE_KEY`. Only do that once you trust the sandbox results.

---

## Step 11 (optional): Keep it running all the time

The bot only works while your PC is on and the window is open. Options:

- **Simple:** leave the PC on with the window open during your trading sessions.
- **Start automatically at login:** create a file `start-ictea.bat` with these lines, and put it in the Startup folder (Win + R, then `shell:startup`):
  ```bat
  cd /d E:\trade\mffp\companion
  python -m ictea run
  pause
  ```
- **24/7:** run it on a small cloud server (VPS). The same steps work on Linux.

---

## Step 12: Backtest and change the strategy rules

```powershell
python -m ictea backtest --symbols BTC,ETH,SOL,NAS100 --compare
```

This compares rule variations over the last 60 days. To change a rule for good:

1. Test it: `python -m ictea backtest --set stop_mode=fvg`.
2. If it holds up over **100+ trades and several markets**, open `.env` (or `.env.indices`) and change the matching line, e.g. `STOP_MODE=fvg`.
3. Restart the bot. The live alerts, `scan` and `backtest` all use the rules in `.env`.

The first line of every backtest report shows the rules that differ from the defaults, e.g. `Rules: stop_mode=fvg`. A typo such as `STOP_MODE=wick` stops the bot with a message listing the valid values.

---

## Troubleshooting

| Message / problem | Fix |
|---|---|
| `'python' is not recognized` | Reinstall Python with **"Add python.exe to PATH"** ticked, or use `py` instead of `python` |
| `The market-data stream needs a LIVE key` | `MFFP_DATA_KEY` is empty or isn't an `fp_live_` key. Check `.env` for spaces or quotes |
| `invalid_api_key` / `401` | The key was copied wrongly or revoked. Create a new one |
| `api_key_required` / `compression_required` | Make sure the packages are up to date: `python -m pip install -U -r requirements.txt` |
| `too_many_connections` | The bot is already running in another window. Close the extra copies |
| `Unknown symbol XYZ` | Use the MFFP display symbol (for example `BTC`, `ETH`, `XAU`). The error lists the valid ones |
| Discord: `Improper token has been passed` | Reset the bot token in the Developer Portal and paste the new one |
| Discord: `403 Missing Access` / no messages | The bot can't see the channel. Check the channel permissions for the bot role, and that `DISCORD_CHANNEL_ID` is the channel's ID, not the server's |
| Telegram: `chat not found` | Press **Start** in your bot's chat first, and check `TELEGRAM_CHAT_ID` |
| Started fine but no alerts | Normal outside killzones, or on days with no valid setup. Set `NOTIFY_STEPS=true` to see sweeps and MSS as they happen |
| `scan` shows 0 setups | Try more symbols, or `KZ_ONLY=false` to check the engine works at all |

If something else goes wrong, run with `-v` for detailed logs and share the output (**remove your keys first**):
```powershell
python -m ictea run -v
```
