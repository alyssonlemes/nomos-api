import io
import json
import unittest
import urllib.error
from unittest.mock import patch

from app.services import datajud_chave
from app.services.datajud_autocomplete_service import DataJudAutoCompleteService
from app.services.datajud_batch_service import DataJudBatchService
from app.services.jurimetria_chat_service import JurimetriaChatService

ANTIGA = "a" * 58 + "=="
NOVA = "Nova" + "b" * 54 + "=="
PAGINA = f"<p>APIKey atual :</p><code>Authorization: <b>APIKey</b>&nbsp;{NOVA}</code>"


class _Resposta(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()


def _recusa(codigo):
    return urllib.error.HTTPError("https://datajud", codigo, "erro", {}, io.BytesIO(b"{}"))


class ChaveDoDataJud(unittest.TestCase):
    def setUp(self):
        datajud_chave._publicada = None
        datajud_chave._consultada_em = None
        self.addCleanup(setattr, datajud_chave, "_publicada", None)
        self.addCleanup(setattr, datajud_chave, "_consultada_em", None)

    def _consultar(self, aceita):
        usadas = []

        def abrir(requisicao, timeout=None):
            if requisicao.full_url == datajud_chave.PAGINA_DA_CHAVE:
                return _Resposta(PAGINA.encode())
            chave = requisicao.get_header("Authorization").split(" ", 1)[1]
            usadas.append(chave)
            if chave != aceita:
                raise _recusa(401)
            return _Resposta(json.dumps({"ok": True}).encode())

        with patch("urllib.request.urlopen", side_effect=abrir):
            return DataJudBatchService._post_json("https://datajud/x", ANTIGA, {}), usadas

    def test_le_a_chave_da_pagina_do_cnj(self):
        self.assertEqual(datajud_chave.extrair(PAGINA), NOVA)
        self.assertIsNone(datajud_chave.extrair("<p>página fora do ar</p>"))

    def test_chave_trocada_e_renovada_na_mesma_consulta(self):
        resposta, usadas = self._consultar(aceita=NOVA)
        self.assertEqual(resposta, {"ok": True})
        self.assertEqual(usadas, [ANTIGA, NOVA])
        self.assertEqual(datajud_chave.atual(), NOVA)

    def test_chave_valida_nao_consulta_a_pagina(self):
        _, usadas = self._consultar(aceita=ANTIGA)
        self.assertEqual(usadas, [ANTIGA])
        self.assertIsNone(datajud_chave._consultada_em)

    def test_recusa_continua_vira_erro_sem_insistir(self):
        with self.assertRaisesRegex(RuntimeError, "HTTP 401"):
            self._consultar(aceita="outra")
        with patch.object(datajud_chave, "_ler_pagina") as ler:
            self.assertIsNone(datajud_chave.renovar(NOVA))
            ler.assert_not_called()

    def test_pagina_fora_do_ar_nao_derruba(self):
        with patch.object(datajud_chave, "_ler_pagina", side_effect=OSError("fora")):
            self.assertIsNone(datajud_chave.renovar(ANTIGA))


class RespostaIncompleta(unittest.TestCase):
    def _consultar(self, *respostas):
        fila = [_Resposta(json.dumps(r).encode()) for r in respostas]
        with patch("urllib.request.urlopen", side_effect=fila), patch("time.sleep"):
            return DataJudBatchService._post_json("https://datajud/x", NOVA, {})

    def test_vazio_parcial_tenta_de_novo(self):
        parcial = {"timed_out": False, "_shards": {"failed": 2}, "hits": {"hits": []}}
        achou = {"timed_out": False, "_shards": {"failed": 0}, "hits": {"hits": [{"_id": "1"}]}}
        self.assertEqual(self._consultar(parcial, achou), achou)

    def test_sempre_parcial_vira_erro_e_nao_inexistente(self):
        parcial = {"timed_out": True, "_shards": {"failed": 0}, "hits": {"hits": []}}
        with self.assertRaisesRegex(RuntimeError, "Timeout"):
            self._consultar(parcial, parcial, parcial)

    def test_vazio_completo_e_aceito(self):
        vazio = {"timed_out": False, "_shards": {"failed": 0}, "hits": {"hits": []}}
        self.assertEqual(self._consultar(vazio), vazio)


class TribunalPeloNumero(unittest.TestCase):
    def test_codigos_do_cnj(self):
        for segmento, esperado in {
            "826": "tjsp", "807": "tjdft", "401": "trf1", "406": "trf6", "502": "trt2", "500": "tst",
            "300": "stj", "626": "tre-sp", "625": "tre-se", "607": "tre-df", "600": "tse",
            "700": "stm", "701": "stm", "926": "tjmsp", "913": "tjmmg",
        }.items():
            url, alias = DataJudAutoCompleteService.resolve_tribunal_endpoint(f"0000001002024{segmento}0001")
            self.assertEqual(alias, esperado)
            self.assertIn(f"api_publica_{esperado}/", url)

    def test_stf_nao_esta_no_datajud(self):
        with self.assertRaises(ValueError):
            DataJudAutoCompleteService.resolve_tribunal_endpoint("00000010020241000001")

    def test_conversa_reconhece_tribunal_eleitoral(self):
        self.assertEqual(JurimetriaChatService._extrair_tribunal("processo no TRE-SP"), "tre-sp")
        self.assertEqual(JurimetriaChatService._extrair_tribunal("e no TJSP?"), "tjsp")


if __name__ == "__main__":
    unittest.main()
