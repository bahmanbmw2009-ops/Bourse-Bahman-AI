# Bourse Bahman AI

Automated Iranian stock-market screening using public TSETMC market data and Telegram delivery.

## Current capabilities

- Reads the live TSETMC MarketWatch universe.
- Screens ordinary shares, rights, gold funds, and investment funds using an explicit registry of verified `flow:yVal` pairs in `asset_classification.json`.
- Supports selecting one asset category or all currently verified categories in the GitHub Actions manual-run menu.
- Screens up to 200 eligible instruments per run with category-balanced capacity when all categories are selected: 100 ordinary shares, 20 rights, 40 gold funds, and 40 investment funds; unused quota is redistributed. A single-category run can use the full 200-symbol capacity.
- Groups the Telegram report by asset category and shows up to three top-ranked candidates per category.
- Compares current-session volume with up to 20 completed previous sessions and requires at least 10 usable historical sessions.
- Ranks unusual-volume candidates and reports volume, historical average, volume ratio, percentage increase, closing price, closing-price change, and traded value where available.
- Sends up to three top-ranked candidates per selected asset category to Telegram and saves CSV/TXT reports plus TSETMC classification and fixed-income fund audit CSVs.
- Formats report numbers in Persian digits and timestamps in the Solar Hijri calendar.

The volume ratio is today's traded volume divided by the average volume of prior completed sessions. A 2.0x ratio means today's volume is twice its historical average. This is a screening report, not a buy/sell signal.

## Verified instrument categories

| Category | TSETMC `flow:yVal` pairs | Status |
|---|---|---|
| Ordinary shares | `1:300`, `2:303` | Enabled |
| Rights | `1:400`, `2:403`, `4:404` | Enabled |
| Gold funds | `7:380` | Enabled; periodically revalidate |
| Investment funds | `1:305`, `2:305` | Enabled |
| Fixed-income funds | No verified pair yet | Disabled pending instrument-level validation |

Unknown and unmapped instruments are excluded rather than guessed. Fixed-income funds are deliberately not exposed as a selectable category until the live data can reliably distinguish them from other fund units. The scanner now queries the TSETMC `Fund/GetFunds/4` list and writes `fixed_income_fund_audit.csv`, matching only explicit `insCode` values against MarketWatch. This is diagnostic evidence only; it does not automatically classify or trade any instrument.

## GitHub Actions

1. Add repository secret `BOT_TOKEN` under **Settings → Secrets and variables → Actions**.
2. Add `TELEGRAM_CHAT_ID` only if the destination differs from `@Bourse_BahmanAI`. The bot must be allowed to post in the channel.
3. Open **Actions → Daily Bourse Bahman AI Volume Report → Run workflow** and choose `all`, `common_stock`, `rights`, `gold_fund`, or `investment_fund`.
4. If no category is selected through a repository variable, scheduled runs default to all currently verified categories.
5. The scheduled workflow runs Saturday through Wednesday at 16:15 Tehran time (12:45 UTC). GitHub may delay scheduled workflows during busy periods.

## Local run

Python 3.12 is recommended.

```bash
python -m unittest discover -s tests -v
ASSET_CATEGORIES=all BOT_TOKEN="your-token" python volume_scan.py
```

Never commit bot tokens or hardcode them in source files.

## Data limitations and validation

The scanner depends on the public TSETMC API and its response schema, which may change or be temporarily unavailable. Unit tests validate classification and calculation logic, but do not replace live-data validation.

The historical screening universe is capped at 200 eligible instruments selected by current traded volume. Lower-volume instruments may be missed even if their relative volume increase is high. Ranking uses traded volume and does not by itself account for free float, market capitalization, price movement, liquidity quality, or trading restrictions.
