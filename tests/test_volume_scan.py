import unittest
import csv
import os
import tempfile
from unittest.mock import patch
from datetime import datetime
from zoneinfo import ZoneInfo

from volume_scan import (
    MAX_SYMBOLS,
    apply_attention_score, build_report, calculate_volume_ratio, get_market_watch_rows, gregorian_to_jalali,
    scan_one_history, market_data_quality_flags,
    is_eligible_company_stock, classify_instrument, instrument_classification_pair,
    jalali_datetime_text, market_volume, persian_number, save_classification_audit,
    to_persian_digits, volume_quality_flag, data_field_coverage, save_reports, telegram_delivery_enabled,
    select_candidates_by_category, build_fixed_income_fund_audit, selected_asset_categories,
    scan_summary_text, validate_report_artifacts, save_history_failure_audit,
    is_primary_share_symbol,
)


class VolumeScannerTests(unittest.TestCase):

    def test_brsapi_failure_falls_back_to_tsetmc_without_exposing_credentials(self):
        brs_key = "private-test-key"
        tsetmc_rows = [{"insCode": "123", "lVal18AFC": "نماد", "qTotTran5J": 100}]
        with patch.dict(os.environ, {"BRS_API_KEY": brs_key, "MARKETWATCH_REQUEST_ATTEMPTS": "1"}):
            with patch("volume_scan.get_json", side_effect=[RuntimeError("BrsApi HTTP failure"), {"marketwatch": tsetmc_rows}]) as fetch:
                with patch("builtins.print") as output:
                    rows = get_market_watch_rows(attempts=1)
        self.assertEqual(rows, tsetmc_rows)
        self.assertEqual(fetch.call_count, 2)
        logged = " ".join(str(call) for call in output.call_args_list)
        self.assertNotIn(brs_key, logged)
        self.assertIn("TSETMC", logged)

    def test_brsapi_empty_response_falls_back_to_tsetmc(self):
        tsetmc_rows = [{"insCode": "456", "lVal18AFC": "نمادب", "qTotTran5J": 200}]
        with patch.dict(os.environ, {"BRS_API_KEY": "private-test-key", "MARKETWATCH_REQUEST_ATTEMPTS": "1"}):
            with patch("volume_scan.get_json", side_effect=[[], {"marketwatch": tsetmc_rows}]):
                rows = get_market_watch_rows(attempts=1)
        self.assertEqual(rows, tsetmc_rows)

    def test_telegram_delivery_can_be_disabled_for_customer_preview(self):
        with patch.dict(os.environ, {"SEND_TELEGRAM": "false"}):
            self.assertFalse(telegram_delivery_enabled())

    def test_telegram_delivery_is_disabled_by_default(self):
        with patch.dict(os.environ, {}, clear=True):
            self.assertFalse(telegram_delivery_enabled())

    def test_telegram_delivery_requires_explicit_enablement(self):
        with patch.dict(os.environ, {"SEND_TELEGRAM": "true"}):
            self.assertTrue(telegram_delivery_enabled())

    def test_only_tse_and_farabourse_ordinary_shares_are_eligible(self):
        self.assertTrue(is_eligible_company_stock({"flow": 1, "yVal": 300}))
        self.assertTrue(is_eligible_company_stock({"flow": 2, "yval": "303"}))
        self.assertTrue(is_eligible_company_stock({
            "instrument": {"flow": 2, "yVal": 303}
        }))
        # Rights, funds, bonds/derivatives and base/other markets are excluded.
        self.assertFalse(is_eligible_company_stock({"flow": 1, "yVal": 301}))
        self.assertFalse(is_eligible_company_stock({"flow": 2, "yVal": 300}))
        self.assertFalse(is_eligible_company_stock({"flow": 3, "yVal": 300}))
        self.assertFalse(is_eligible_company_stock({"flow": 4, "yVal": 300}))
        self.assertFalse(is_eligible_company_stock({"flow": 18, "yVal": 303}))
        self.assertFalse(is_eligible_company_stock({"flow": 1}))
        self.assertFalse(is_eligible_company_stock({}))


    def test_verified_asset_category_registry(self):
        self.assertEqual(instrument_classification_pair({"flow": 1, "yVal": 300}), "1:300")
        self.assertEqual(classify_instrument({"flow": 1, "yVal": 300}), "common_stock")
        self.assertEqual(classify_instrument({"flow": 2, "yVal": 303}), "common_stock")
        # Unmapped classes must remain excluded until live TSETMC codes are verified.
        self.assertIsNone(classify_instrument({"flow": 1, "yVal": 301}))
        self.assertIsNone(classify_instrument({"flow": 2, "yVal": 300}))
        self.assertIsNone(classify_instrument({"flow": 1}))
        self.assertEqual(
            classify_instrument({"instrument": {"flow": 2, "yVal": 303}}),
            "common_stock",
        )
        self.assertEqual(classify_instrument({"flow": 1, "yVal": 400}), "rights")
        self.assertEqual(classify_instrument({"flow": 2, "yVal": 403}), "rights")
        self.assertEqual(classify_instrument({"flow": 4, "yVal": 404}), "rights")
        self.assertEqual(classify_instrument({"flow": 7, "yVal": 380}), "gold_fund")
        self.assertEqual(classify_instrument({"flow": 1, "yVal": 305}), "investment_fund")
        self.assertEqual(classify_instrument({"flow": 2, "yVal": 305}), "investment_fund")
        self.assertIsNone(classify_instrument({"flow": 1, "yVal": 301}))


    def test_unset_asset_categories_defaults_to_ordinary_shares(self):
        with patch.dict("os.environ", {"ASSET_CATEGORIES": ""}):
            selected = selected_asset_categories()
        self.assertEqual(selected, {"common_stock"})

    def test_all_asset_categories_excludes_unverified_empty_mappings(self):
        with patch.dict("os.environ", {"ASSET_CATEGORIES": "all"}):
            selected = selected_asset_categories()
        self.assertEqual(selected, {"common_stock"})

    def test_mvp_scope_cannot_be_overridden_by_environment(self):
        for override in ("gold_fund", "rights", "investment_fund", "rights,gold_fund", "all"):
            with self.subTest(override=override):
                with patch.dict("os.environ", {"ASSET_CATEGORIES": override}):
                    self.assertEqual(selected_asset_categories(), {"common_stock"})

    def test_classification_audit_groups_codes_and_sample_symbols(self):
        rows = [
            {"flow": 1, "yVal": 300, "lVal18AFC": "نمادالف"},
            {"flow": 1, "yVal": 300, "lVal18AFC": "نمادب"},
            {"flow": 2, "yVal": 303, "lva": "صندوقالف"},
        ]
        with tempfile.TemporaryDirectory() as directory:
            previous = os.getcwd()
            try:
                os.chdir(directory)
                save_classification_audit(rows)
                with open("asset_universe_audit.csv", encoding="utf-8-sig") as file:
                    result = list(csv.DictReader(file))
            finally:
                os.chdir(previous)
        self.assertEqual(len(result), 2)
        self.assertEqual(result[0]["flow"], "1")
        self.assertEqual(result[0]["yVal"], "300")
        self.assertEqual(result[0]["instrument_count"], "2")
        self.assertIn("نمادالف", result[0]["sample_symbols"])
        self.assertIn("صندوقالف", result[1]["sample_symbols"])

    def test_only_primary_tickers_are_included_not_numeric_suffix_variants(self):
        for symbol in ("شاوان", "شتران", "فملی"):
            with self.subTest(symbol=symbol):
                self.assertTrue(is_primary_share_symbol(symbol))
        for symbol in ("شاوان3", "شتران3", "شاوان۳", "شتران 3", "نماد٣",
                       "سيسكو2", "وخاور۲", "آوند4", "نماد٢"):
            with self.subTest(symbol=symbol):
                self.assertFalse(is_primary_share_symbol(symbol))

    def test_history_failure_audit_persists_symbol_code_and_reason(self):
        failures = [{
            "symbol": "نماد آزمایشی", "code": "12345",
            "failure_reason": "RuntimeError: TSETMC request failed after 2 attempt(s): timed out",
        }]
        with tempfile.TemporaryDirectory() as directory:
            path = os.path.join(directory, "history_failures.csv")
            save_history_failure_audit(failures, path)
            with open(path, encoding="utf-8-sig", newline="") as file:
                rows = list(csv.DictReader(file))
        self.assertEqual(rows, failures)

    def test_fixed_income_fund_audit_matches_exact_marketwatch_inscode(self):
        payload = {"funds": [
            {"mfName": "صندوق درآمد ثابت الف", "regNo": 123, "fixIncome": 4, "fundType": 1, "insInvNo": 7001, "insCode": "1001"},
            {"fundName": "صندوق درآمد ثابت ب", "instrument": {"insCode": "2002"}},
            {"mfName": "بدون شناسه", "regNo": 456},
        ]}
        market = [
            {"insCode": "1001", "lVal18AFC": "الف"},
            {"insCode": "9999", "lVal18AFC": "نماد دیگر"},
        ]
        audit = build_fixed_income_fund_audit(payload, market)
        self.assertEqual(len(audit), 3)
        self.assertEqual(audit[0]["marketwatch_match"], "yes")
        self.assertEqual(audit[0]["matched_symbols"], "الف")
        self.assertEqual(audit[0]["fix_income_type"], "4")
        self.assertEqual(audit[0]["provider_fund_type"], "1")
        self.assertEqual(audit[0]["investment_number"], "7001")
        self.assertEqual(audit[0]["match_status"], "exact_insCode_match")
        self.assertEqual(audit[1]["marketwatch_match"], "no")
        self.assertEqual(audit[1]["match_status"], "insCode_not_in_marketwatch")
        self.assertEqual(audit[2]["ins_codes"], "")
        self.assertEqual(audit[2]["match_status"], "no_insCode_in_fund_record")

    def test_fixed_income_fund_audit_rejects_unexpected_funds_schema(self):
        with self.assertRaisesRegex(ValueError, "funds must be a list"):
            build_fixed_income_fund_audit({"funds": {}}, [])

    def test_market_watch_retries_empty_response_then_succeeds(self):
        with patch.dict(os.environ, {"BRS_API_KEY": ""}), patch("volume_scan.get_json", side_effect=[
            {"marketwatch": []},
            {"marketwatch": [{"insCode": "123"}]},
        ]) as fetch, patch("volume_scan.time.sleep") as sleep:
            rows = get_market_watch_rows(attempts=3)
        self.assertEqual(rows, [{"insCode": "123"}])
        self.assertEqual(fetch.call_count, 2)
        sleep.assert_called_once_with(1)

    def test_market_watch_uses_configurable_request_retries(self):
        with patch.dict(os.environ, {"BRS_API_KEY": "", "MARKETWATCH_REQUEST_ATTEMPTS": "4"}), patch(
            "volume_scan.get_json", return_value={"marketwatch": [{"insCode": "123"}]}
        ) as fetch:
            self.assertEqual(get_market_watch_rows(), [{"insCode": "123"}])
        fetch.assert_called_once()
        self.assertEqual(fetch.call_args.kwargs["attempts"], 4)

    def test_brsapi_market_watch_normalizes_ordinary_shares(self):
        payload = [
            {"l18": "وبملت", "id": "12345", "tvol": 250000, "pc": 3000, "py": 2900, "pcp": 3.45, "tval": 750000000},
            {"l18": "شاوان3", "id": "67890", "tvol": 1000, "pc": 100, "py": 100, "pcp": 0, "tval": 100000},
        ]
        with patch.dict(os.environ, {"BRS_API_KEY": "test-key"}), patch(
            "volume_scan.get_json", return_value=payload
        ) as fetch:
            rows = get_market_watch_rows()
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0]["_source"], "brsapi")
        self.assertEqual(rows[0]["lVal18AFC"], "وبملت")
        self.assertEqual(rows[0]["qTotTran5J"], 250000)
        self.assertEqual(rows[0]["pClosing"], 3000)
        self.assertEqual(rows[0]["qTotCap"], 750000000)
        self.assertIn("type=1", fetch.call_args.args[0])

    def test_brsapi_history_uses_completed_jalali_sessions(self):
        history = [
            {"date": f"1405-09-{day:02d}", "tvol": 100}
            for day in range(25, 5, -1)
        ]
        item = {
            "symbol": "وبملت", "code": "12345", "volume": 200,
            "today": "1405-09-26", "history_source": "brsapi",
            "close_price": 3000, "price_change_percent": 1.5, "trade_value": 600000000,
        }
        with patch.dict(os.environ, {"BRS_API_KEY": "test-key"}), patch(
            "volume_scan.get_json", return_value=history
        ) as fetch:
            result = scan_one_history(item)
        self.assertEqual(result["volume_ratio"], 2.0)
        self.assertEqual(result["average_volume_20d"], 100)
        self.assertIn("l18=%D9%88%D8%A8%D9%85%D9%84%D8%AA", fetch.call_args.args[0])

    def test_market_watch_rejects_unbounded_request_retry_configuration(self):
        with patch.dict(os.environ, {"MARKETWATCH_REQUEST_ATTEMPTS": "6"}):
            with self.assertRaisesRegex(ValueError, "between 1 and 5"):
                get_market_watch_rows()

    def test_market_watch_fails_after_repeated_empty_responses(self):
        with patch.dict(os.environ, {"BRS_API_KEY": ""}), patch("volume_scan.get_json", return_value={"marketwatch": []}) as fetch, patch(
            "volume_scan.time.sleep"
        ):
            with self.assertRaisesRegex(RuntimeError, "no symbols after 2 attempts"):
                get_market_watch_rows(attempts=2)
        self.assertEqual(fetch.call_count, 2)

    def test_scan_capacity_is_reserved_for_each_asset_category(self):
        candidates = []
        for category, count, base_volume in (
            ("common_stock", 150, 10000),
            ("rights", 40, 5000),
            ("gold_fund", 60, 3000),
            ("investment_fund", 60, 2000),
        ):
            for index in range(count):
                candidates.append({
                    "asset_category": category,
                    "code": f"{category}-{index}",
                    "volume": base_volume - index,
                })
        selected = select_candidates_by_category(
            candidates,
            {"common_stock", "rights", "gold_fund", "investment_fund"},
            200,
        )
        counts = {}
        for item in selected:
            counts[item["asset_category"]] = counts.get(item["asset_category"], 0) + 1
        self.assertEqual(len(selected), 200)
        self.assertEqual(counts, {
            "common_stock": 100,
            "rights": 20,
            "gold_fund": 40,
            "investment_fund": 40,
        })
        self.assertEqual(len({item["code"] for item in selected}), 200)

    def test_default_history_scan_capacity_covers_current_ordinary_share_universe(self):
        self.assertEqual(MAX_SYMBOLS, 1000)

    def test_full_market_capacity_covers_all_eligible_shares(self):
        candidates = [
            {"asset_category": "common_stock", "code": str(i), "volume": 10000 - i}
            for i in range(619)
        ]
        selected = select_candidates_by_category(candidates, {"common_stock"}, 1000)
        self.assertEqual(len(selected), 619)
        self.assertEqual({item["code"] for item in selected}, {str(i) for i in range(619)})

    def test_candidate_selection_prefers_traded_value_then_falls_back_to_volume(self):
        candidates = [
            {"asset_category": "common_stock", "code": "A", "volume": 900000, "trade_value": 9000},
            {"asset_category": "common_stock", "code": "B", "volume": 300000, "trade_value": 50000},
            {"asset_category": "common_stock", "code": "C", "volume": 700000},
        ]
        selected = select_candidates_by_category(candidates, {"common_stock"}, 3)
        self.assertEqual([item["code"] for item in selected], ["B", "A", "C"])

    def test_single_category_keeps_full_scan_capacity(self):
        candidates = [
            {"asset_category": "common_stock", "code": str(i), "volume": 1000 - i}
            for i in range(250)
        ]
        selected = select_candidates_by_category(candidates, {"common_stock"}, 200)
        self.assertEqual(len(selected), 200)
        self.assertEqual(selected[0]["volume"], 1000)

    def test_attention_score_balances_relative_volume_and_traded_value(self):
        results = [
            {"symbol": "الف", "volume_ratio": 8, "trade_value": 1000},
            {"symbol": "ب", "volume_ratio": 4, "trade_value": 9000},
            {"symbol": "ج", "volume_ratio": 2, "trade_value": None},
        ]
        ranked = apply_attention_score(results)
        self.assertEqual(ranked[0]["symbol"], "ب")
        self.assertEqual(ranked[0]["attention_score"], 58)
        self.assertEqual(ranked[0]["liquidity_percentile"], 100)
        self.assertEqual(ranked[1]["symbol"], "الف")
        self.assertEqual(ranked[1]["attention_score"], 56)
        self.assertEqual(ranked[2]["liquidity_percentile"], 50)
        self.assertEqual(ranked[2]["attention_score"], 29)

    def test_attention_score_flags_bottom_quintile_liquidity_without_dropping_candidate(self):
        results = [
            {"symbol": "الف", "volume_ratio": 2, "trade_value": 100},
            {"symbol": "ب", "volume_ratio": 2, "trade_value": 200},
            {"symbol": "ج", "volume_ratio": 2, "trade_value": 300},
            {"symbol": "د", "volume_ratio": 2, "trade_value": 400},
            {"symbol": "ه", "volume_ratio": 2, "trade_value": 500},
        ]
        ranked = apply_attention_score(results)
        lowest = next(item for item in ranked if item["symbol"] == "الف")
        highest = next(item for item in ranked if item["symbol"] == "ه")
        self.assertIn("ارزش معاملات در ۲۰٪ پایین نمادهای بررسی‌شده", lowest["liquidity_review_flags"])
        self.assertNotIn("ارزش معاملات در ۲۰٪ پایین نمادهای بررسی‌شده", highest.get("liquidity_review_flags", []))
        self.assertEqual(len(ranked), 5)

    def test_equal_traded_values_receive_neutral_liquidity_percentile(self):
        results = [
            {"symbol": "الف", "volume_ratio": 2, "trade_value": 5000},
            {"symbol": "ب", "volume_ratio": 2, "trade_value": 5000},
            {"symbol": "ج", "volume_ratio": 2, "trade_value": 5000},
        ]
        ranked = apply_attention_score(results)
        self.assertEqual(
            [item["liquidity_percentile"] for item in ranked],
            [50.0, 50.0, 50.0],
        )
        self.assertEqual([item["attention_score"] for item in ranked], [29, 29, 29])

    def test_volume_ratio(self):
        average, ratio = calculate_volume_ratio(300, [100] * 20)
        self.assertEqual(average, 100)
        self.assertEqual(ratio, 3)

    def test_history_requests_enable_transient_retries(self):
        item = {
            "code": "123", "symbol": "نماد", "today": "14050916",
            "volume": 300, "asset_category": "common_stock",
            "asset_category_label": "سهام عادی",
        }
        history = {"closingPriceDaily": [
            {"dEven": f"140509{day:02d}", "qTotTran5J": 100}
            for day in range(1, 11)
        ]}
        with patch("volume_scan.get_json", return_value=history) as fetch:
            result = scan_one_history(item)
        fetch.assert_called_once_with(
            "https://cdn.tsetmc.com/api/ClosingPrice/GetClosingPriceDailyList/123/25",
            attempts=4,
        )
        self.assertEqual(result["volume_ratio"], 3.0)

    def test_insufficient_history_is_explicitly_auditable(self):
        item = {
            "code": "123", "symbol": "نماد", "today": "14050916",
            "volume": 300, "asset_category": "common_stock",
            "asset_category_label": "سهام عادی",
        }
        history = {"closingPriceDaily": [
            {"dEven": f"140509{day:02d}", "qTotTran5J": 100}
            for day in range(1, 10)
        ]}
        with patch("volume_scan.get_json", return_value=history):
            with self.assertRaisesRegex(ValueError, "Need at least"):
                scan_one_history(item)

    def test_history_scan_uses_conservative_connection_settings(self):
        from volume_scan import HISTORY_WORKERS, REQUEST_TIMEOUT_SECONDS
        self.assertEqual(HISTORY_WORKERS, 5)
        self.assertEqual(REQUEST_TIMEOUT_SECONDS, 20)

    def test_requires_minimum_history(self):
        average, ratio = calculate_volume_ratio(300, [100] * 9)
        self.assertIsNone(average)
        self.assertIsNone(ratio)

    def test_ignores_zero_history(self):
        average, ratio = calculate_volume_ratio(200, [0, 100] * 10)
        self.assertEqual(average, 100)
        self.assertEqual(ratio, 2)

    def test_market_price_and_value_fields(self):
        from volume_scan import market_price_and_value
        close, change, value = market_price_and_value({
            "pClosing": 1100, "py": 1000, "qTotCap": 2500000
        })
        self.assertEqual(close, 1100)
        self.assertAlmostEqual(change, 10.0)
        self.assertEqual(value, 2500000)
        compact_close, compact_change, compact_value = market_price_and_value({
            "pc": 900, "py": 1000, "qtc": 1750000
        })
        self.assertEqual(compact_close, 900)
        self.assertAlmostEqual(compact_change, -10.0)
        self.assertEqual(compact_value, 1750000)
        pcl_close, pcl_change, pcl_value = market_price_and_value({
            "pcl": 950, "py": 1000, "qtc": 2000000
        })
        self.assertEqual(pcl_close, 950)
        self.assertAlmostEqual(pcl_change, -5.0)
        self.assertEqual(pcl_value, 2000000)
        self.assertEqual(market_price_and_value({"pc": 900, "py": 1000}), (900, -10.0, None))
        self.assertEqual(market_price_and_value({}), (None, None, None))
        # TSETMC price=1 placeholders must not create false -100% reports.
        self.assertEqual(
            market_price_and_value({
                "pClosing": 1, "py": 10000, "qTotCap": 5000, "qTotTran5J": 5000
            }),
            (None, None, None),
        )
        self.assertEqual(
            market_price_and_value({"pClosing": 1, "py": 1, "qTotCap": 100000}),
            (None, None, 100000),
        )

    def test_market_volume_supports_tsetmc_schema_variants(self):
        self.assertEqual(market_volume({"qTotTran5J": "1250"}), 1250)
        self.assertEqual(market_volume({"tvol": 2400}), 2400)
        self.assertEqual(market_volume({"qTotTran5J": 0, "qtj": 1334}), 1334)
        self.assertEqual(market_volume({"instrument": {"volume": 3500}}), 3500)
        self.assertEqual(market_volume({"qTotTran5J": 0, "tvol": 500}), 500)

    def test_extreme_volume_ratios_are_flagged_not_removed(self):
        self.assertEqual(volume_quality_flag(3614.06), "نیازمند بررسی داده")
        self.assertEqual(volume_quality_flag(26.4), "جهش بسیار بالا")
        self.assertEqual(volume_quality_flag(3.0), "عادی")

    def test_missing_market_fields_are_reported_as_data_quality_flags(self):
        flags = market_data_quality_flags({
            "close_price": None,
            "trade_value": None,
        })
        self.assertEqual(flags, ["قیمت پایانی ناموجود", "ارزش معاملات ناموجود"])
        self.assertEqual(
            market_data_quality_flags({"close_price": 1200, "trade_value": 500000}),
            [],
        )

    def test_unusual_price_change_is_flagged_for_manual_review(self):
        flags = market_data_quality_flags({
            "close_price": 17200,
            "trade_value": 4848344467490,
            "price_change_percent": 18.87,
        })
        self.assertIn("تغییر قیمت بیش از ۵٪؛ بررسی بازگشایی یا تعدیل", flags)
        normal_flags = market_data_quality_flags({
            "close_price": 1200,
            "trade_value": 240000,
            "price_change_percent": 2.9,
        })
        self.assertEqual(normal_flags, [])

    def test_persian_digits_and_numbers(self):
        self.assertEqual(to_persian_digits("2026/12/06"), "۲۰۲۶/۱۲/۰۶")
        self.assertEqual(persian_number(1234567), "۱٬۲۳۴٬۵۶۷")
        self.assertEqual(persian_number(3.25, 2), "۳٫۲۵")

    def test_gregorian_to_jalali_date(self):
        self.assertEqual(gregorian_to_jalali(2026, 12, 6), (1405, 9, 15))
        self.assertEqual(jalali_datetime_text(datetime(2026, 12, 6, 16, 15, tzinfo=ZoneInfo("Asia/Tehran"))), "۱۴۰۵/۰۹/۱۵ - ۱۶:۱۵")

    def test_report_includes_volume_price_change_and_traded_value(self):
        report = build_report(
            [{
                "symbol": "نماد",
                "asset_category": "gold_fund",
                "asset_category_label": "صندوق طلا",
                "current_volume": 300,
                "average_volume_20d": 100,
                "volume_ratio": 3.0,
                "volume_increase_percent": 200.0,
                "close_price": 12500,
                "price_change_percent": 5.25,
                "trade_value": 1250000,
            }],
            datetime(2026, 12, 1, tzinfo=ZoneInfo("Asia/Tehran")),
        )
        self.assertIn("افزایش حجم نسبت به میانگین: +۲۰۰٫۰٪", report)
        self.assertIn("زمان تهیه: ۱۴۰۵/۰۹/۱۰ - ۰۰:۰۰", report)
        self.assertIn("صندوق طلا", report)
        self.assertIn("حجم: ۳۰۰", report)
        self.assertIn("قیمت پایانی: ۱۲٬۵۰۰ ریال", report)
        self.assertIn("تغییر قیمت پایانی: +۵٫۲۵٪", report)
        self.assertIn("ارزش معاملات: ۱٬۲۵۰٬۰۰۰ ریال", report)
        self.assertIn("امتیاز توجه: ۷۰٪ بر اساس نسبت حجم امروز به میانگین گذشته + ۳۰٪ بر اساس رتبه نقدشوندگی با معیار ارزش معاملات", report)
        self.assertNotIn("اختلاف:", report)

    def test_customer_report_limits_each_category_to_top_five(self):
        results = [
            {
                "symbol": f"نماد{index}", "asset_category": "common_stock",
                "asset_category_label": "سهام عادی", "current_volume": 300,
                "average_volume_20d": 100, "volume_ratio": 3.0,
                "volume_increase_percent": 200.0, "attention_score": 90 - index,
                "close_price": 1200, "price_change_percent": 2.0,
                "trade_value": 240000,
            }
            for index in range(1, 7)
        ]
        report = build_report(
            results, datetime(2026, 12, 1, tzinfo=ZoneInfo("Asia/Tehran"))
        )
        for index in range(1, 6):
            self.assertIn(f"نماد{to_persian_digits(index)}", report)
        self.assertNotIn("نماد۶", report)

    def test_report_explains_attention_score_components(self):
        report = build_report([{
            "symbol": "نماد", "current_volume": 300,
            "average_volume_20d": 100, "volume_ratio": 3.0,
            "volume_increase_percent": 200.0, "attention_score": 36,
            "liquidity_percentile": 50.0,
            "close_price": 1200, "price_change_percent": 2.0,
            "trade_value": 240000,
        }], datetime(2026, 12, 1, tzinfo=ZoneInfo("Asia/Tehran")))
        self.assertIn("سهم امتیاز: حجم ۲۱/۷۰ | نقدشوندگی ۱۵/۳۰", report)
        self.assertIn("رتبه نقدشوندگی ۵۰٫۰/۱۰۰", report)

    def test_report_discloses_missing_live_market_fields(self):
        report = build_report(
            [{
                "symbol": "نماد", "current_volume": 300,
                "average_volume_20d": 100, "volume_ratio": 3.0,
                "volume_increase_percent": 200.0, "attention_score": 50,
                "close_price": None, "trade_value": None,
                "data_quality_flags": ["قیمت پایانی ناموجود", "ارزش معاملات ناموجود"],
            }],
            datetime(2026, 12, 1, tzinfo=ZoneInfo("Asia/Tehran")),
        )
        self.assertIn("کنترل کیفیت داده: قیمت پایانی ناموجود", report)
        self.assertIn("کنترل کیفیت داده: ارزش معاملات ناموجود", report)

    def test_report_shows_market_data_coverage(self):
        report = build_report(
            [{
                "symbol": "نماد", "current_volume": 300,
                "average_volume_20d": 100, "volume_ratio": 3.0,
                "volume_increase_percent": 200.0, "attention_score": 50,
                "close_price": 1200, "price_change_percent": 2.0,
                "trade_value": None,
            }],
            datetime(2026, 12, 1, tzinfo=ZoneInfo("Asia/Tehran")),
        )
        self.assertIn("پوشش داده در نمادهای رتبه‌بندی‌شده", report)
        self.assertIn("قیمت پایانی ۱/۱", report)
        self.assertIn("ارزش معاملات ۰/۱", report)

    def test_report_discloses_market_scan_capacity(self):
        report = build_report(
            [{
                "symbol": "نماد", "current_volume": 300,
                "average_volume_20d": 100, "volume_ratio": 3.0,
                "volume_increase_percent": 200.0, "attention_score": 50,
                "close_price": 1200, "price_change_percent": 2.0,
                "trade_value": 240000,
            }],
            datetime(2026, 12, 1, tzinfo=ZoneInfo("Asia/Tehran")),
            {"listed": 650, "eligible": 640, "no_trade": 10, "selected": 60, "cap": 60, "excluded_non_primary": 12},
        )
        self.assertIn("در فهرست زنده بازار ۶۵۰ سهم عادی اصلی شناسایی شد؛ ۶۴۰ نماد حجم معامله مثبت داشت و ۱۰ نماد بدون معامله بود", report)
        self.assertIn("از ۶۴۰ نماد واجد شرایط، ۶۰ نماد برای بررسی تاریخچه انتخاب شد", report)
        self.assertIn("این رتبه‌بندی کل بازار نیست", report)
        self.assertIn("نمادهای فرعی با پسوند عددی که از پایش کنار گذاشته شدند: ۱۲", report)

    def test_report_discloses_selected_vs_ranked_history_coverage(self):
        report = build_report(
            [{
                "symbol": "نماد", "current_volume": 300,
                "average_volume_20d": 100, "volume_ratio": 3.0,
                "volume_increase_percent": 200.0, "attention_score": 50,
                "close_price": 1200, "price_change_percent": 2.0,
                "trade_value": 240000,
            }],
            datetime(2026, 12, 1, tzinfo=ZoneInfo("Asia/Tehran")),
            {
                "eligible": 619, "selected": 200, "ranked": 188,
                "failed": 12, "cap": 200,
            },
        )
        self.assertIn("۲۰۰ نماد برای بررسی تاریخچه انتخاب شد", report)
        self.assertIn("۱۸۸ نماد با داده کافی رتبه‌بندی شد", report)
        self.assertIn("نمادهای رتبه‌بندی‌نشده به‌دلیل تاریخچه ناکافی یا خطای دریافت: ۱۲", report)

    def test_scan_summary_uses_asset_neutral_wording(self):
        summary = scan_summary_text(3811, 1200, 640, 200)
        self.assertIn("Received 3811 instruments", summary)
        self.assertIn("excluded 1200 instruments outside selected categories", summary)
        self.assertIn("eligible instruments with volume 640", summary)
        self.assertIn("historical checks 200 (cap 1000)", summary)
        self.assertNotIn("shares", summary)
        self.assertNotIn("company", summary)

    def test_v2_data_field_coverage(self):
        coverage = data_field_coverage([
            {"close_price": 100, "price_change_percent": 2.5, "trade_value": 1000},
            {"close_price": 200, "price_change_percent": None, "trade_value": None},
        ])
        self.assertEqual(coverage, {
            "total": 2, "close_price": 2,
            "price_change_percent": 1, "trade_value": 1,
        })

    def test_save_reports_exports_asset_category_label(self):
        sample = {
            "symbol": "نماد",
            "code": "123",
            "asset_category": "common_stock",
            "asset_category_label": "سهام عادی",
            "current_volume": 200,
            "average_volume_20d": 100,
            "volume_ratio": 2.0,
            "volume_increase_percent": 100.0,
            "close_price": 1200,
            "price_change_percent": 2.0,
            "trade_value": 240000,
            "quality_flag": "عادی",
        }
        generated = datetime(2026, 12, 6, 16, 15, tzinfo=ZoneInfo("Asia/Tehran"))
        with tempfile.TemporaryDirectory() as directory:
            previous = os.getcwd()
            try:
                os.chdir(directory)
                save_reports([sample], generated)
                with open("volume_report.csv", encoding="utf-8-sig", newline="") as file:
                    rows = list(csv.DictReader(file))
            finally:
                os.chdir(previous)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["asset_category_label"], "سهام عادی")
        self.assertEqual(rows[0]["generated_at_jalali"], "۱۴۰۵/۰۹/۱۵ - ۱۶:۱۵")
        self.assertEqual(rows[0]["data_quality_flags"], "")

    def test_customer_artifact_validation_accepts_valid_mvp_outputs(self):
        generated_at = datetime(2026, 12, 7, 16, 15, tzinfo=ZoneInfo("Asia/Tehran"))
        results = [{
            "symbol": "نماد الف", "asset_category": "common_stock",
            "current_volume": 1000, "average_volume_20d": 500,
            "volume_ratio": 2.0, "volume_increase_percent": 100.0,
            "attention_score": 70,
        }]
        with tempfile.TemporaryDirectory() as directory:
            previous = os.getcwd()
            try:
                os.chdir(directory)
                save_reports(results, generated_at)
                with patch("volume_scan.selected_asset_categories", return_value={"common_stock"}):
                    checked = validate_report_artifacts(results, generated_at)
            finally:
                os.chdir(previous)
        self.assertEqual(checked["csv_rows"], 1)
        self.assertIn("common_stock", checked["categories"])

    def test_customer_artifact_validation_rejects_empty_ranked_results(self):
        generated_at = datetime(2026, 12, 7, 16, 15, tzinfo=ZoneInfo("Asia/Tehran"))
        with tempfile.TemporaryDirectory() as directory:
            csv_path = os.path.join(directory, "report.csv")
            text_path = os.path.join(directory, "report.txt")
            with open(csv_path, "w", newline="", encoding="utf-8-sig") as file:
                writer = csv.DictWriter(file, fieldnames=[
                    "symbol", "asset_category", "current_volume", "average_volume_20d",
                    "volume_ratio", "attention_score", "generated_at_jalali",
                ])
                writer.writeheader()
            with open(text_path, "w", encoding="utf-8") as file:
                file.write("نمادی با داده تاریخی کافی پیدا نشد")
            with patch("volume_scan.selected_asset_categories", return_value={"common_stock"}):
                with self.assertRaisesRegex(RuntimeError, "No ordinary-share candidates"):
                    validate_report_artifacts([], generated_at, csv_path, text_path)

    def test_customer_artifact_validation_rejects_csv_row_count_mismatch(self):
        generated_at = datetime(2026, 12, 7, 16, 15, tzinfo=ZoneInfo("Asia/Tehran"))
        results = [{"symbol": "نماد الف", "asset_category": "common_stock"}]
        with tempfile.TemporaryDirectory() as directory:
            csv_path = os.path.join(directory, "report.csv")
            text_path = os.path.join(directory, "report.txt")
            with open(csv_path, "w", newline="", encoding="utf-8-sig") as file:
                writer = csv.DictWriter(file, fieldnames=[
                    "symbol", "asset_category", "current_volume", "average_volume_20d",
                    "volume_ratio", "attention_score", "generated_at_jalali",
                ])
                writer.writeheader()
            with open(text_path, "w", encoding="utf-8") as file:
                file.write("گزارش آزمایشی")
            with self.assertRaisesRegex(RuntimeError, "row count mismatch"):
                validate_report_artifacts(results, generated_at, csv_path, text_path)

    def test_save_reports_exports_data_quality_flags_as_readable_text(self):
        sample = {
            "symbol": "نماد", "code": "123", "current_volume": 200,
            "average_volume_20d": 100, "volume_ratio": 2.0,
            "volume_increase_percent": 100.0,
            "data_quality_flags": ["قیمت پایانی ناموجود", "ارزش معاملات ناموجود"],
            "liquidity_review_flags": ["ارزش معاملات در ۲۰٪ پایین نمادهای بررسی‌شده"],
        }
        generated = datetime(2026, 12, 6, 16, 15, tzinfo=ZoneInfo("Asia/Tehran"))
        with tempfile.TemporaryDirectory() as directory:
            previous = os.getcwd()
            try:
                os.chdir(directory)
                save_reports([sample], generated)
                with open("volume_report.csv", encoding="utf-8-sig", newline="") as file:
                    rows = list(csv.DictReader(file))
            finally:
                os.chdir(previous)
        self.assertEqual(
            rows[0]["data_quality_flags"],
            "قیمت پایانی ناموجود؛ ارزش معاملات ناموجود",
        )
        self.assertEqual(
            rows[0]["liquidity_review_flags"],
            "ارزش معاملات در ۲۰٪ پایین نمادهای بررسی‌شده",
        )

    def test_grouped_report_uses_real_line_breaks(self):
        report = build_report([{
            "symbol": "نماد",
            "asset_category": "gold_fund",
            "asset_category_label": "صندوق طلا",
            "current_volume": 300,
            "average_volume_20d": 100,
            "volume_ratio": 3.0,
            "volume_increase_percent": 200.0,
        }], datetime(2026, 12, 1, tzinfo=ZoneInfo("Asia/Tehran")))
        self.assertIn("\n🔹 صندوق طلا", report)
        self.assertNotIn("\\n🔹", report)

    def test_empty_report_is_explained(self):
        report = build_report([], datetime(2026, 12, 1, tzinfo=ZoneInfo("Asia/Tehran")))
        self.assertIn("پیدا نشد", report)
        self.assertIn("حجم غیرعادی", report)


if __name__ == "__main__":
    unittest.main()
