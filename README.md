# Bourse Bahman AI

Automated Iranian stock-market volume screening using public TSETMC market data.

## What it does

- Receives the available market symbols from TSETMC.
- Supports selectable instrument categories through `ASSET_CATEGORIES` (`common_stock`, `rights`, `gold_fund`, `investment_fund`, `fixed_income_fund`, or `all`).
- Uses `asset_classification.json` as an explicit registry of verified TSETMC `flow:yVal` pairs. Currently only ordinary shares are mapped (`1:300`, `2:300`); rights and fund mappings remain disabled until confirmed by the live audit. Unknown and unmapped pairs are excluded rather than guessed.
- Selects up to 200 eligible shares with the highest current traded volume for historical screening.
- Compares current session volume with up to 20 completed previous sessions.
- Requires at least 10 usable historical sessions before ranking a symbol.
- Creates `volume_report.csv` and `volume_report.txt`, then sends the top five results to Telegram.
- Saves `asset_universe_audit.csv` with observed TSETMC `flow`/`yVal` combinations and sample symbols. This supports verified classification of rights and fund types without guessing code meanings.
- Each CSV row and Telegram result includes the asset category label.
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


## Instrument category selection

Set the GitHub Actions repository variable `ASSET_CATEGORIES` to one or more comma-separated categories, for example `common_stock,gold_fund`, or set it to `all`. The default is `common_stock`. Categories with no verified code pairs in `asset_classification.json` intentionally return no instruments until the live audit confirms their exact TSETMC codes.
