# Bourse Bahman AI

Automated Iranian stock-market screening using BrsApi/TSETMC market data and Telegram delivery.

## Current capabilities

- Cloud runs use BrsApi `AllSymbols.php?type=1` for the TSE/FaraBourse ordinary-share universe when the secure `BRS_API_KEY` Actions secret is configured; local runs can use the direct TSETMC feed.
- MVP scope: screens TSE and FaraBourse ordinary shares only, using the verified `flow:yVal` pairs in `asset_classification.json`.
- Rights, gold funds, and investment funds remain mapped in the codebase for phased rollout, but are excluded from the customer MVP by default.
- Live MVP historical-ranking capacity: up to 1,000 ordinary shares per run, which covers the currently observed eligible universe; actual ranked coverage still depends on provider availability and sufficient history.
- The MVP report ranks up to five leading ordinary-share candidates.
- Compares current-session volume with up to 20 completed previous sessions and requires at least 10 usable historical sessions.
- Ranks unusual-volume candidates with a transparent 0–100 attention score: 70% normalized relative-volume expansion (capped at 10x) and 30% traded-value percentile within the successfully ranked scan. Missing traded value receives a neutral liquidity component rather than being treated as zero. The score is a screening aid, not a recommendation. Reports volume, historical average, volume ratio, percentage increase, closing price, closing-price change, and traded value where available.
- Validates Telegram message length before network delivery and rejects messages longer than Telegram's 4,096-character `sendMessage` limit with a clear local error.
- Validates the generated customer CSV/TXT artifacts before delivery: required columns, row-count consistency, ordinary-share-only scope, consistent Jalali timestamp, non-empty report, and Telegram message-length compatibility. The release gate also blocks delivery when no ordinary-share candidate has enough valid historical data to be ranked.
- The report displays up to five top-ranked ordinary-share candidates and saves CSV/TXT reports plus a TSETMC classification audit. The CSV stores data-quality flags as readable Persian text rather than a Python list representation. Missing closing price and traded value are explicitly flagged in the report and CSV; extreme volume ratios remain visible with a separate warning rather than being silently removed. The Telegram report also discloses field-coverage counts for closing price, price change, and traded value across the ranked candidates.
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

The scheduled workflow runs Saturday through Wednesday at 16:15 Tehran time (12:45 UTC). Cloud execution requires two GitHub Actions secrets: `BOT_TOKEN` (Telegram bot token) and `BRS_API_KEY` (BrsApi data key). Obtain a free data key from [BrsApi](https://brsapi.ir/) using its «درخواست API Key رایگان» page; never paste the key into source code, issues, or chat. The optional repository variable `TELEGRAM_CHAT_ID` defaults to `@Bourse_BahmanAI`. The bot must be an administrator of that channel with permission to post. Telegram delivery runs only after the market scan, unit tests, and report validation succeed. The workflow runs only on its scheduled time or when manually started from GitHub Actions; ordinary code pushes do not publish duplicate Telegram posts. GitHub may delay scheduled workflows during busy periods.

## Local run

Python 3.12 is recommended.

```bash
python -m unittest discover -s tests -v
ASSET_CATEGORIES=common_stock SEND_TELEGRAM=false MAX_SYMBOLS=1000 HISTORY_WORKERS=5 REQUEST_TIMEOUT_SECONDS=30 HISTORY_REQUEST_ATTEMPTS=2 python volume_scan.py
```

On Windows, download the repository and double-click `run_customer_preview.bat`. It runs the unit tests, then creates the live ordinary-share report locally with Telegram delivery explicitly disabled. It creates `volume_report.csv`, `volume_report.txt`, `asset_universe_audit.csv`, and `history_failures.csv` in the project folder. The last two are diagnostic files, not customer-facing reports. The local run uses the computer network rather than GitHub-hosted runner egress. Do not enable Telegram delivery for a customer preview.

Customer-preview and scan stages keep `SEND_TELEGRAM=false`; the daily workflow sends only on its scheduled or manually dispatched run, after all checks pass and both `BOT_TOKEN` and `BRS_API_KEY` secrets are present.
```

Never commit bot tokens or hardcode them in source files.

## Data limitations and validation

The scanner depends on the public TSETMC API and its response schema, which may change or be temporarily unavailable. Unit tests validate classification and calculation logic, but do not replace live-data validation.

The MVP reads the full ordinary-share universe from BrsApi in cloud runs (or the direct TSETMC MarketWatch feed in local runs), counts those with and without positive trading volume, then fetches historical data for up to 1,000 eligible candidates prioritized by traded value. The current observed universe contains fewer than 1,000 eligible shares. The report explicitly distinguishes the live listed universe, actively traded candidates, history-selected candidates, and successfully ranked symbols. This is subject to endpoint availability and sufficient history; it is not a claim that every eligible symbol always receives a successful historical-volume calculation. The attention score's liquidity percentile is relative only to successfully ranked symbols, not the entire market. Results are a screened shortlist rather than a complete-market investment ranking. The separate historical-validation utility currently evaluates a 50-symbol sample. Any symbol without enough usable history or a successful data fetch is reported as unranked rather than silently treated as covered. The attention score is relative to the screened results and does not account for free float, market capitalization, order-book depth, price trend quality, or trading restrictions.


## Historical ranking validation

Run a separate historical evaluation (does not send Telegram messages):

```bash
python run_historical_validation.py
```

The utility requests up to 90 daily observations for a sample of up to 50 currently listed ordinary shares prioritized by liquidity, ranks the top five symbols per historical session using the same 70/30 volume/liquidity score, and reports subsequent 1-, 3-, and 5-session closing-price returns. It writes `historical_validation_summary.csv`, `historical_validation_signals.csv`, `historical_validation_failures.csv` (symbol-level fetch/coverage failures), and `historical_validation_report.txt` with candidate/history coverage counts. Results have current-universe survivorship bias and exclude transaction costs, price limits, suspensions, queues, and slippage; they must not be interpreted as executable strategy returns.


## Customer preview (live data, no Telegram message)

To generate a current ordinary-share report for review without posting to any Telegram channel, open **Actions → BourseAI Customer Preview (No Telegram) → Run workflow**. The workflow compiles the source, runs the unit tests, probes market-data endpoint reachability, and only starts a live scan if at least one endpoint responds. When GitHub-hosted runners cannot reach the Iranian market-data endpoints, it safely skips the scan and uploads diagnostics. In that case, use the local Windows preview instructions above on a network that can access TSETMC. The separate scheduled workflow can deliver the validated report to Telegram when `BRS_API_KEY` and `BOT_TOKEN` are configured; the customer-preview workflow and local Windows preview always keep Telegram delivery disabled.


## Start here

The Persian [`START_HERE_FA.md`](START_HERE_FA.md) guide explains the MVP, its current coverage limits, the sample run, and what a customer receives.

## Customer launch copy

Persian customer-facing product introduction, Instagram post/story copy, Telegram channel description, FAQ, and a truthful MVP status statement are available in [`CUSTOMER_LAUNCH_COPY_FA.md`](CUSTOMER_LAUNCH_COPY_FA.md). The copy explicitly avoids unverified performance or profitability claims.

## Telegram customer post template

A Persian copy-ready daily channel post, including the required coverage disclosure and pre-publication checklist, is available in [`TELEGRAM_POST_TEMPLATE_FA.md`](TELEGRAM_POST_TEMPLATE_FA.md). The template documents the report format and manual fallback. The scheduled workflow sends automatically only when the `BRS_API_KEY` and `BOT_TOKEN` secrets are configured; do not infer successful delivery from preview artifacts alone. Confirm delivery from the scheduled run's `Deliver scheduled report to Telegram` step.


## Historical validation results (2026-12-13)

A historical sample test covered 47 of 50 selected ordinary shares and produced 375 top-five signal observations. Their average subsequent close-to-close returns were +0.64% after 1 session, +1.85% after 3 sessions, and +2.90% after 5 sessions. However, the full eligible-candidate comparison returned +0.67%, +2.08%, and +3.45% at the same horizons. In this sample, the top-five ranking did **not** outperform the broader eligible-candidate set. This is descriptive, has current-universe survivorship bias, and excludes fees, price limits, suspensions, queues, and slippage. Therefore BourseAI must be presented as an unusual-volume monitoring/screening product, not as a proven predictive strategy or a source of buy/sell signals. Repeat validation on larger, out-of-sample periods before making any performance claim.
