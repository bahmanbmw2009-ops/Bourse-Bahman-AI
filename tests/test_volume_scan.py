import unittest
from datetime import datetime
from zoneinfo import ZoneInfo

from volume_scan import build_report, calculate_volume_ratio


class VolumeScannerTests(unittest.TestCase):
    def test_volume_ratio(self):
        average, ratio = calculate_volume_ratio(300, [100] * 20)
        self.assertEqual(average, 100)
        self.assertEqual(ratio, 3)

    def test_requires_minimum_history(self):
        average, ratio = calculate_volume_ratio(300, [100] * 9)
        self.assertIsNone(average)
        self.assertIsNone(ratio)

    def test_ignores_zero_history(self):
        average, ratio = calculate_volume_ratio(200, [0, 100] * 10)
        self.assertEqual(average, 100)
        self.assertEqual(ratio, 2)

    def test_empty_report_is_explained(self):
        report = build_report([], datetime(2026, 12, 1, tzinfo=ZoneInfo("Asia/Tehran")))
        self.assertIn("پیدا نشد", report)
        self.assertIn("حجم غیرعادی", report)


if __name__ == "__main__":
    unittest.main()
