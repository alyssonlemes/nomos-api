import unittest
from unittest.mock import MagicMock

from app.models.jurimai_conta import JurimaiConta
from app.services.jurimai_client import JurimaiError
from app.services.jurimai_conta_service import conferir


def _cliente(erro=None, saldo=None):
    client = MagicMock(saldo_centavos=saldo)
    if erro:
        client.listar_monitoramentos.side_effect = JurimaiError("x", erro)
    return client


def _banco(conta=None, acompanha=True):
    db = MagicMock()
    db.query.return_value.filter.return_value.first.return_value = (1,) if acompanha else None
    db.get.return_value = conta
    return db


class ContaDaJurimai(unittest.TestCase):
    def test_erros_que_param_o_acompanhamento(self):
        for codigo, situacao in {402: "sem_saldo", 401: "chave_recusada", 403: "bloqueada"}.items():
            self.assertEqual(conferir(_banco(), _cliente(codigo)).situacao, situacao)

    def test_em_dia_guarda_o_saldo(self):
        conta = conferir(_banco(), _cliente(saldo=4710))
        self.assertEqual((conta.situacao, conta.saldo_centavos), ("ok", 4710))

    def test_continua_sem_saldo_mantem_o_inicio(self):
        antes = conferir(_banco(), _cliente(402))
        inicio = antes.desde
        self.assertEqual(conferir(_banco(antes), _cliente(402)).desde, inicio)
        depois = conferir(_banco(antes), _cliente(saldo=20000))
        self.assertEqual(depois.situacao, "ok")
        self.assertGreaterEqual(depois.desde, inicio)

    def test_falha_passageira_nao_muda_nada(self):
        for codigo in (429, 500, 504):
            db = _banco(JurimaiConta(id=1, situacao="sem_saldo"))
            self.assertIsNone(conferir(db, _cliente(codigo)))
            db.commit.assert_not_called()

    def test_sem_processo_acompanhado_nao_pergunta(self):
        client = _cliente(402)
        self.assertIsNone(conferir(_banco(acompanha=False), client))
        client.listar_monitoramentos.assert_not_called()


if __name__ == "__main__":
    unittest.main()
