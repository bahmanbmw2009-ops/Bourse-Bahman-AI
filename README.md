# Bourse Bahman AI

Automated Iranian stock-market volume screening using public TSETMC market data.

## What it does

- Receives the available market symbols from TSETMC.
- Includes ordinary company shares only: TSE and FaraBourse instruments with `flow=1` or `flow=2` and `yVal=300`. Instruments with missing or unknown classification metadata are excluded rather than guessed.
- Selects up to 200 eligible shares with the highest current traded volume for historical screening.
- Compares current session volume with up to 20 completed previous sessions.
- Requires at least 10 usable historical sessions before ranking a symbol.
- Creates `volume_report.csv` and `volume_report.txt`, then sends the top five results to Telegram.
- Saves `asset_universe_audit.csv` with the observed TSETMC `flow`/`yVal` combinations and sample symbols. This supports verified classification of rights and fund types without guessing code meanings.
- Logs the number of received symbols, excluded instruments, eligible shares, historical checks, failed history requests, and live coverage of price/change/traded-value fields before Telegram delivery.

The ratio is today's traded volume divided by the average volume of prior completed sessions. A 2.0x ratio means twice the historical average. A 100% increase means today's volume is double the historical average. Extreme ratios are flagged for data review, not silently discarded. This is a screening report, not a buy/sell signal.

## GitHub Actions setup

1. In **Settings → Secrets and variables → Actions**, add repository secret `BOT_TOKEN`.
2. Add `TELEGRAM_CHAT_ID` only if the destination differs from `@Bourse_BahmanAI`. The bot must be allowed to post in the channel.
3. Use **Actions → Daily Bourse Bahman AI Volume Report → Run workflow** for a manual test.
4. The scheduled workflow runs Saturday through Wednesday at 16:15 Tehran time (12:45 UTC). GitHub scheduled workflows may be delayed during busy periods.

## Local run

Python 3.12 is recommended.

```bash
python -m unittest discover -s tests -v
BOT_TOKEN="your-token" python volume_scan.py
```

Never commit bot tokens or hardcode them in source files.

## Data limitations and validation

The scanner depends on the public TSETMC API and its response schema, which may change or be temporarily unavailable. Unit tests validate the classification and calculation logic, but do not replace a live-data validation run against TSETMC. In particular, the availability and values of `flow` and `yVal` must be confirmed in the live MarketWatch response before treating the filtered universe as production-validated.

The historical screening universe is capped at 200 eligible shares selected by current traded volume; lower-volume shares may be missed even if their relative volume increase is high. Ranking uses traded volume, not transaction value, and does not by itself account for free float, market capitalization, price movement, liquidity quality, or trading restrictions.
