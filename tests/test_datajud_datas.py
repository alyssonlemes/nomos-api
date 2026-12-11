import unittest
from datetime import date

from app.services.datajud_datas import ler_data


class LerDataDataJudTest(unittest.TestCase):
    def test_formato_compacto(self):
        self.assertEqual(ler_data("20141024113224"), date(2014, 10, 24))
        self.assertEqual(ler_data("20141024"), date(2014, 10, 24))

    def test_iso_com_z(self):
        self.assertEqual(ler_data("2014-12-18T13:51:09.000Z"), date(2014, 12, 18))

    def test_formato_brasileiro(self):
        self.assertEqual(ler_data("18/12/2014"), date(2014, 12, 18))

    def test_valor_invalido(self):
        self.assertIsNone(ler_data("ontem"))
        self.assertIsNone(ler_data(""))
        self.assertIsNone(ler_data(None))
        self.assertIsNone(ler_data("20141399000000"))


if __name__ == "__main__":
    unittest.main()
