# Bourse Bahman AI

Automated Iranian stock-market screening using public TSETMC market data and Telegram delivery.

## Current capabilities

- Reads the live TSETMC MarketWatch universe.
- MVP scope: screens TSE and FaraBourse ordinary shares only, using the verified `flow:yVal` pairs in `asset_classification.json`.
- Rights, gold funds, and investment funds remain mapped in the codebase for phased rollout, but are excluded from the customer MVP by default.
- Screens up to 200 eligible ordinary shares per run, subject to available market data.
- The Telegram MVP report ranks up to three leading ordinary-share candidates.
- Compares current-session volume with up to 20 completed previous sessions and requires at least 10 usable historical sessions.
- Ranks unusual-volume candidates with a transparent 0–100 attention score: 70% normalized relative-volume expansion (capped at 10x) and 30% traded-value percentile within the successfully ranked scan. Missing traded value receives a neutral liquidity component rather than being treated as zero. The score is a screening aid, not a recommendation. Reports volume, historical average, volume ratio, percentage increase, closing price, closing-price change, and traded value where available.
- Validates Telegram message length before network delivery and rejects messages longer than Telegram's 4,096-character `sendMessage` limit with a clear local error.
- Validates the generated customer CSV/TXT artifacts before delivery: required columns, row-count consistency, ordinary-share-only scope, consistent Jalali timestamp, non-empty report, and Telegram message-length compatibility. The release gate also blocks delivery when no ordinary-share candidate has enough valid historical data to be ranked.
- Sends up to three top-ranked ordinary-share candidates to Telegram and saves CSV/TXT reports plus a TSETMC classification audit. The CSV stores data-quality flags as readable Persian text rather than a Python list representation. Missing closing price and traded value are explicitly flagged in the report and CSV; extreme volume ratios remain visible with a separate warning rather than being silently removed. The Telegram report also discloses field-coverage counts for closing price, price change, and traded value across the ranked candidates.
- Formats report numbers in Persian digits and timestamps in the Solar Hijri calendar.

The volume ratio is today's traded volume divided by the average volume of prior completed sessions. A 2.0x ratio means today's volume is twice its historical average. This is a screening report, not a buy/sell signal.

## MVP scope and phased rollout

The first customer-facing release focuses exclusively on ordinary shares listed on the Tehran Stock Exchange and Iran Fara Bourse.

| Category | TSETMC `flow:yVal` pairs | MVP status |
|---|---|---|
| Ordinary shares | `1:300`, `2:303` | Enabled |
| Rights | `1:400`, `2:403`, `4:404` | Deferred |
| Gold funds | `7:380` | Deferred |
| Investment funds | `1:305`, `2:305` | Deferred |
| Fixed-income funds | No verified pair yet | Deferred pending validation |

Unknown and unmapped instruments are excluded rather than guessed. The scanner defaults to ordinary shares even when `ASSET_CATEGORIES` is unset or set to `all`. Additional asset classes will be introduced in later releases after separate validation. Fund-registry API calls are skipped during the ordinary-share MVP to reduce unnecessary requests and keep the scan focused.

## GitHub Actions

1. Add repository secret `BOT_TOKEN` under **Settings → Secrets and variables → Actions**.
2. Add `TELEGRAM_CHAT_ID` only if the destination differs from `@Bourse_BahmanAI`. The bot must be allowed to post in the channel.
3. The manual workflow and scheduled workflow both default to ordinary shares only.
4. The scheduled workflow runs Saturday through Wednesday at 16:15 Tehran time (12:45 UTC). GitHub may delay scheduled workflows during busy periods.

## Local run

Python 3.12 is recommended.

```bash
python -m unittest discover -s tests -v
ASSET_CATEGORIES=common_stock SEND_TELEGRAM=false python volume_scan.py
```

On Windows Command Prompt, run the customer preview locally (no Telegram delivery):

```bat
set ASSET_CATEGORIES=common_stock
set SEND_TELEGRAM=false
set MAX_SYMBOLS=200
python -m unittest discover -s tests -v
python volume_scan.py
```

The local run uses the computer network rather than GitHub-hosted runner egress. It creates `volume_report.csv`, `volume_report.txt`, and `asset_universe_audit.csv` in the project folder. Do not set `SEND_TELEGRAM=true` for a customer preview.

To intentionally send a local report to the configured Telegram destination, explicitly set `SEND_TELEGRAM=true` and provide the bot credentials.
```

Never commit bot tokens or hardcode them in source files.

## Data limitations and validation

The scanner depends on the public TSETMC API and its response schema, which may change or be temporarily unavailable. Unit tests validate classification and calculation logic, but do not replace live-data validation.

The historical screening universe is capped at 200 eligible instruments prioritized by traded value where available, with volume as a fallback only when traded value is unavailable for the whole candidate set. Lower-liquidity instruments may be missed even if their relative volume increase is high. The attention score is relative to the screened results and does not account for free float, market capitalization, order-book depth, price trend quality, or trading restrictions.


## Historical ranking validation

Run a separate historical evaluation (does not send Telegram messages):

```bash
python run_historical_validation.py
```

The utility requests up to 90 daily observations for the 200 most liquid currently listed ordinary shares, ranks the top three symbols per historical session using the same 70/30 volume/liquidity score, and reports subsequent 1-, 3-, and 5-session closing-price returns. It writes `historical_validation_summary.csv`, `historical_validation_signals.csv`, `historical_validation_failures.csv` (symbol-level fetch/coverage failures), and `historical_validation_report.txt` with candidate/history coverage counts. Results have current-universe survivorship bias and exclude transaction costs, price limits, suspensions, queues, and slippage; they must not be interpreted as executable strategy returns.


## Customer preview (live data, no Telegram message)

To generate a current ordinary-share report for review without posting to any Telegram channel, open **Actions → BourseAI Customer Preview (No Telegram) → Run workflow**. The workflow compiles the source, runs the unit tests, probes market-data endpoint reachability, and only starts a live scan if at least one endpoint responds. When GitHub-hosted runners cannot reach the Iranian market-data endpoints, it safely skips the scan and uploads diagnostics. In that case, use the local Windows preview instructions above on a network that can access TSETMC. The scheduled production workflow explicitly enables Telegram delivery; the preview workflow does not require Telegram secrets.
