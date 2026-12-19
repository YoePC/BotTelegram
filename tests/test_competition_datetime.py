import unittest
from datetime import datetime

from bot.admin import parse_competition_datetime


class CompetitionDateTimeTests(unittest.TestCase):
    def test_accepts_date_and_time(self):
        self.assertEqual(
            parse_competition_datetime("2026-12-20 18:00"),
            datetime(2026, 12, 20, 18, 0),
        )

    def test_rejects_date_without_time(self):
        self.assertIsNone(parse_competition_datetime("2026-12-20"))

    def test_rejects_invalid_date_or_time(self):
        self.assertIsNone(parse_competition_datetime("2026-02-30 18:00"))
        self.assertIsNone(parse_competition_datetime("2026-12-20 25:00"))

    def test_rejects_wrong_format(self):
        self.assertIsNone(parse_competition_datetime("20/12/2026 18:00"))


if __name__ == "__main__":
    unittest.main()
