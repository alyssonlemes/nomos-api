import unittest
from datetime import date, datetime, timezone

from app.core.datas import hoje_no_brasil


class HojeNoBrasil(unittest.TestCase):
    def test_noite_de_brasilia_ainda_e_o_mesmo_dia(self):
        self.assertEqual(hoje_no_brasil(datetime(2026, 12, 23, 1, 30, tzinfo=timezone.utc)), date(2026, 12, 22))

    def test_vira_a_meia_noite_de_brasilia(self):
        self.assertEqual(hoje_no_brasil(datetime(2026, 12, 23, 3, 0, tzinfo=timezone.utc)), date(2026, 12, 23))


if __name__ == "__main__":
    unittest.main()
