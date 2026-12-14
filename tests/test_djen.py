import json
import unittest
from datetime import date, datetime, timedelta, timezone

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

import app.models  # noqa: F401  registra todos os modelos
from app.database import Base
from app.models.advogado_oab import AdvogadoOab
from app.models.intimacao import Intimacao
from app.models.legal_action import LegalAction
from app.models.notification import Notification
from app.models.organization import Organization
from app.models.processo_movimento import ProcessoMovimento
from app.models.processo_prazo import ProcessoPrazo
from app.models.user import User
from app.services.djen_client import DjenClient, DjenError
from app.services.djen_service import (
    DjenService,
    mesmo_ato,
    normalizar_oab,
    prazo_da_comunicacao,
    texto_da_comunicacao,
)
from app.services.monitoramento_service import MonitoramentoService

CNJ = "1016124-65.2023.8.26.0477"
DIGITOS = "10161246520238260477"
OUTRO = "40073257820258260196"
HOJE = date(2026, 12, 14)  # segunda-feira

HTML = (
    "<html><head><style>p{}</style></head><body><article>"
    "<section><b>Procedimento Comum C&iacute;vel  N&ordm; 1016124-65.2023.8.26.0477/SP</b></section>"
    "<section><b><table><tr><td>AUTOR</td><td>: FULANA DE TAL</td></tr></table></b></section>"
    "<section><p align=\"center\">ATO ORDINAT&Oacute;RIO</p></section>"
    "<section><p><span><strong>1.</strong> Fica a parte autora intimada para que, no prazo de "
    "quinze dias, manifeste-se acerca da contesta&ccedil;&atilde;o (art. 350 do CPC).</span></p></section>"
    "</article></body></html>"
)


def comunicacao(djen_id=1, numero=DIGITOS, dia="2026-12-11", **extra):
    item = {
        "id": djen_id,
        "data_disponibilizacao": dia,
        "siglaTribunal": "TJSP",
        "tipoComunicacao": "Intimação",
        "nomeOrgao": "1ª Vara Cível",
        "texto": HTML,
        "numero_processo": numero,
        "link": "https://exemplo/doc",
        "tipoDocumento": "Ato ordinatório",
        "nomeClasse": "PROCEDIMENTO COMUM CÍVEL",
        "ativo": True,
        "status": "P",
        "data_cancelamento": None,
        "numeroprocessocommascara": CNJ if numero == DIGITOS else None,
    }
    item.update(extra)
    return item


class DjenFalso:
    def __init__(self, itens):
        self.itens = itens
        self.chamadas = []

    def comunicacoes_da_oab(self, numero, uf, inicio, fim):
        self.chamadas.append((numero, uf, inicio, fim))
        yield from self.itens


class TextoTest(unittest.TestCase):
    def test_html_vira_texto_corrido_com_entidades_convertidas(self):
        texto = texto_da_comunicacao(HTML)
        self.assertIn("Procedimento Comum Cível Nº 1016124-65.2023.8.26.0477/SP", texto)
        self.assertIn("AUTOR : FULANA DE TAL", texto)
        self.assertIn("ATO ORDINATÓRIO", texto)
        self.assertNotIn("<", texto)
        self.assertNotIn("p{}", texto)

    def test_mesmo_ato_entre_djen_e_juri(self):
        djen = texto_da_comunicacao(HTML)
        juri = "Ato ordinatório. Procedimento Comum Civel Nº 1016124-65.2023.8.26.0477/SP AUTOR: FULANA DE TAL"
        self.assertTrue(mesmo_ato(djen, juri))
        self.assertFalse(mesmo_ato(djen, "Juntada de certidão - suspensão do prazo"))

    def test_normalizar_oab(self):
        self.assertEqual(normalizar_oab("172.650", "sp"), ("172650", "SP"))
        self.assertEqual(normalizar_oab("0012345", "MG"), ("12345", "MG"))
        with self.assertRaises(ValueError):
            normalizar_oab("abc", "SP")
        with self.assertRaises(ValueError):
            normalizar_oab("123", "XX")

    def test_prazo_por_extenso_conta_da_disponibilizacao(self):
        prazo = prazo_da_comunicacao(comunicacao(), texto_da_comunicacao(HTML), date(2026, 11, 25))
        self.assertEqual(prazo.status, "aberto")
        self.assertEqual(prazo.dias, 15)
        # Disponibilizada quarta 25/11: publicação 26/11, contagem a partir de 27/11.
        self.assertEqual(prazo.data_vencimento, date(2026, 12, 17))

    def test_lista_de_distribuicao_nao_tem_prazo(self):
        item = comunicacao(tipoComunicacao="Lista de distribuição")
        prazo = prazo_da_comunicacao(item, "Processo distribuído por sorteio", date(2026, 11, 25))
        self.assertEqual(prazo.status, "nenhum")


class CapturaTest(unittest.TestCase):
    def setUp(self):
        engine = create_engine("sqlite://")
        Base.metadata.create_all(engine)
        self.db = sessionmaker(bind=engine, autoflush=False)()
        self.db.add(Organization(id=1, name="Escritório", owner_id=1, is_active=True))
        self.db.add(User(id=1, email="bia@teste.com.br", hashed_password="x", organization_id=1))
        self.db.add(User(id=2, email="rui@teste.com.br", hashed_password="x", organization_id=1))
        self.db.add(
            LegalAction(
                id=1,
                number=CNJ,
                title="Processo teste",
                client_id=1,
                organization_id=1,
                user_id=2,
                action_type_id=1,
                legal_status_id=1,
                is_active=True,
            )
        )
        # Já buscada antes: as rodadas seguintes avisam uma a uma.
        self.oab = AdvogadoOab(
            id=1, user_id=1, organization_id=1, numero="172650", uf="SP",
            buscado_ate=datetime(2026, 12, 13, 10, tzinfo=timezone.utc),
        )
        self.db.add(self.oab)
        self.db.commit()

    def tearDown(self):
        self.db.close()

    def _capturar(self, itens, oab=None):
        return DjenService.capturar_oab(self.db, oab or self.oab, DjenFalso(itens), hoje=HOJE)

    def test_processo_cadastrado_ganha_andamento_prazo_e_aviso(self):
        self.assertEqual(self._capturar([comunicacao()]), 1)

        mov = self.db.query(ProcessoMovimento).one()
        self.assertEqual(mov.codigo, "djen-1")
        self.assertIsNone(mov.tratado_em)
        self.assertTrue(mov.nome.startswith("Intimação – Ato ordinatório (DJEN)."))
        self.assertEqual(json.loads(mov.complemento_json)["origem"], "DJEN")

        prazo = self.db.query(ProcessoPrazo).one()
        self.assertEqual((prazo.status, prazo.dias_prazo, prazo.origem), ("aberto", 15, "PUBLICACAO"))
        # Sexta 11/12: publicação 14/12, contagem de 15/12, sem 25/12 e 01/01.
        self.assertEqual(prazo.data_vencimento, date(2027, 1, 6))

        intimacao = self.db.query(Intimacao).one()
        self.assertEqual((intimacao.legal_action_id, intimacao.movimento_id), (1, mov.id))
        # Responsável pelo processo e dono da OAB.
        self.assertEqual({n.user_id for n in self.db.query(Notification)}, {1, 2})
        self.assertTrue(self.db.query(Notification).first().title.startswith("Intimação: prazo de 15 dias"))

    def test_aparece_na_tela_de_publicacoes(self):
        self._capturar([comunicacao()])
        itens, total, pendentes = MonitoramentoService.listar_publicacoes(
            self.db, 1, user_id=None, situacao="pendente", skip=0, limit=10
        )
        self.assertEqual((total, pendentes), (1, 1))
        self.assertEqual(itens[0][2].dias_prazo, 15)

    def test_processo_fora_do_nomos_fica_a_vincular_e_avisa_o_advogado(self):
        self._capturar([comunicacao(djen_id=2, numero=OUTRO)])

        intimacao = self.db.query(Intimacao).one()
        self.assertIsNone(intimacao.legal_action_id)
        self.assertEqual(intimacao.prazo_status, "aberto")
        self.assertEqual(self.db.query(ProcessoMovimento).count(), 0)
        avisos = self.db.query(Notification).all()
        self.assertEqual([n.user_id for n in avisos], [1])
        self.assertIn("ainda não está cadastrado", avisos[0].message)

    def test_cadastrar_o_processo_liga_a_intimacao_sem_novo_aviso(self):
        self._capturar([comunicacao(djen_id=2, numero=OUTRO)])
        acao = LegalAction(
            id=2, number="4007325-78.2025.8.26.0196", title="Novo", client_id=1, organization_id=1,
            user_id=1, action_type_id=1, legal_status_id=1, is_active=True,
        )
        self.db.add(acao)
        self.db.commit()

        self.assertEqual(DjenService.vincular_pendentes(self.db, acao), 1)
        self.db.commit()

        self.assertEqual(self.db.query(Intimacao).one().legal_action_id, 2)
        self.assertEqual(self.db.query(ProcessoMovimento).one().codigo, "djen-2")
        self.assertEqual(self.db.query(ProcessoPrazo).count(), 1)
        self.assertEqual(self.db.query(Notification).count(), 1)  # só o da chegada

    def test_repetir_a_busca_nao_duplica(self):
        self._capturar([comunicacao()])
        self.assertEqual(self._capturar([comunicacao()]), 0)
        self.assertEqual(self.db.query(Intimacao).count(), 1)
        self.assertEqual(self.db.query(ProcessoMovimento).count(), 1)
        self.assertEqual(self.db.query(Notification).count(), 2)

    def test_dois_advogados_intimados_na_mesma_comunicacao_gravam_uma_vez(self):
        outra = AdvogadoOab(id=2, user_id=2, organization_id=1, numero="466155", uf="SP",
                            buscado_ate=self.oab.buscado_ate)
        self.db.add(outra)
        self.db.commit()
        self._capturar([comunicacao()])
        self._capturar([comunicacao()], oab=outra)
        self.assertEqual(self.db.query(Intimacao).count(), 1)

    def test_comunicacao_cancelada_e_ignorada(self):
        self._capturar([comunicacao(ativo=False), comunicacao(djen_id=3, data_cancelamento="2026-12-12")])
        self.assertEqual(self.db.query(Intimacao).count(), 0)

    def test_busca_seguinte_repete_um_dia(self):
        falso = DjenFalso([])
        DjenService.capturar_oab(self.db, self.oab, falso, hoje=HOJE)
        self.assertEqual(falso.chamadas[0][2:], (date(2026, 12, 12), HOJE))
        self.assertIsNotNone(self.oab.buscado_ate)

    def test_primeira_busca_pega_30_dias_e_manda_um_resumo(self):
        nova = AdvogadoOab(id=3, user_id=1, organization_id=1, numero="999", uf="SP")
        self.db.add(nova)
        self.db.commit()
        falso = DjenFalso([comunicacao(), comunicacao(djen_id=2, numero=OUTRO)])

        DjenService.capturar_oab(self.db, nova, falso, hoje=HOJE)

        self.assertEqual(falso.chamadas[0][2], HOJE - timedelta(days=30))
        avisos = self.db.query(Notification).all()
        self.assertEqual(len(avisos), 1)
        self.assertIn("2 comunicações", avisos[0].message)
        self.assertEqual(self.db.query(ProcessoPrazo).count(), 1)  # o prazo nasce, só sem aviso individual

    def test_prazo_ja_vencido_entra_como_historico(self):
        self._capturar([comunicacao(dia="2026-10-01")])
        self.assertIsNotNone(self.db.query(ProcessoMovimento).one().tratado_em)
        self.assertEqual(self.db.query(ProcessoPrazo).count(), 0)
        self.assertEqual(self.db.query(Notification).count(), 0)


class DjenPorProcessoFalso:
    def __init__(self, itens):
        self.itens = itens
        self.chamadas = []

    def comunicacoes_do_processo(self, numero, inicio, fim):
        self.chamadas.append((numero, inicio, fim))
        yield from self.itens

    def comunicacoes_da_oab(self, numero, uf, inicio, fim):
        return iter(())


class CapturaPorProcessoTest(unittest.TestCase):
    def setUp(self):
        CapturaTest.setUp(self)
        self.acao = self.db.get(LegalAction, 1)

    def tearDown(self):
        self.db.close()

    def test_primeira_busca_do_processo_traz_o_mes_e_manda_um_resumo(self):
        falso = DjenPorProcessoFalso([comunicacao(dia="2026-12-11"), comunicacao(djen_id=2, dia="2026-12-01")])

        self.assertEqual(DjenService.capturar_processo(self.db, self.acao, falso, hoje=HOJE), 2)

        self.assertEqual(falso.chamadas, [(DIGITOS, HOJE - timedelta(days=30), HOJE)])
        intimacoes = self.db.query(Intimacao).all()
        self.assertEqual({i.legal_action_id for i in intimacoes}, {1})
        self.assertEqual({i.user_id for i in intimacoes}, {None})
        self.assertEqual(self.db.query(ProcessoMovimento).count(), 2)
        avisos = self.db.query(Notification).all()
        self.assertEqual([a.user_id for a in avisos], [2])  # responsável pelo processo
        self.assertIn("2 comunicações", avisos[0].message)
        self.assertIsNotNone(self.acao.djen_buscado_ate)

    def test_busca_seguinte_avisa_cada_intimacao(self):
        self.acao.djen_buscado_ate = datetime(2026, 12, 13, tzinfo=timezone.utc)
        self.db.commit()
        DjenService.capturar_processo(self.db, self.acao, DjenPorProcessoFalso([comunicacao()]), hoje=HOJE)
        self.assertTrue(self.db.query(Notification).one().title.startswith("Intimação: prazo de 15 dias"))

    def test_processo_e_oab_nao_duplicam(self):
        DjenService.capturar_processo(self.db, self.acao, DjenPorProcessoFalso([comunicacao()]), hoje=HOJE)
        DjenService.capturar_oab(self.db, self.oab, DjenFalso([comunicacao()]), hoje=HOJE)
        self.assertEqual(self.db.query(Intimacao).count(), 1)
        self.assertEqual(self.db.query(ProcessoMovimento).count(), 1)

    def test_rodada_completa_busca_oabs_e_processos(self):
        falso = DjenPorProcessoFalso([comunicacao()])
        self.assertEqual(DjenService.capturar_todas(self.db, falso, hoje=HOJE), 1)
        # Logo em seguida, com o limite de tempo, ninguém é buscado de novo.
        falso2 = DjenPorProcessoFalso([])
        DjenService.capturar_todas(self.db, falso2, hoje=HOJE, buscadas_antes_de=datetime.now(timezone.utc) - timedelta(hours=1))
        self.assertEqual(falso2.chamadas, [])


class JuriMaisDjenTest(unittest.TestCase):
    """A mesma intimação chega pelas duas fontes: um andamento, um prazo, um aviso."""

    TEXTO_JURI = (
        "Ato ordinatório. Procedimento Comum Civel Nº 1016124-65.2023.8.26.0477/SP "
        "AUTOR: FULANA DE TAL ATO ORDINATÓRIO 1. Fica a parte autora intimada"
    )

    def setUp(self):
        CapturaTest.setUp(self)

    def tearDown(self):
        self.db.close()

    def test_djen_depois_da_juri_reaproveita_o_andamento(self):
        juri = ProcessoMovimento(
            legal_action_id=1, codigo="juri-abc", nome=self.TEXTO_JURI,
            data_hora=datetime(2026, 12, 11, tzinfo=timezone.utc),
        )
        self.db.add(juri)
        self.db.add(ProcessoPrazo(
            organization_id=1, legal_action_id=1, escavador_movimentacao_id="juri-abc",
            origem="ANDAMENTO", conteudo=self.TEXTO_JURI, data_movimentacao=date(2026, 12, 11), status="conferir",
        ))
        self.db.commit()

        DjenService.capturar_oab(self.db, self.oab, DjenFalso([comunicacao()]), hoje=HOJE)

        self.assertEqual([m.codigo for m in self.db.query(ProcessoMovimento)], ["juri-abc"])
        self.assertEqual(self.db.query(Intimacao).one().movimento_id, juri.id)
        prazo = self.db.query(ProcessoPrazo).one()
        # O DJEN achou os dias: o prazo "conferir" da Juri+ passa a ter vencimento.
        self.assertEqual((prazo.status, prazo.dias_prazo), ("aberto", 15))
        self.assertEqual(self.db.query(Notification).count(), 0)

    def test_juri_depois_do_djen_e_reconhecida(self):
        DjenService.capturar_oab(self.db, self.oab, DjenFalso([comunicacao()]), hoje=HOJE)
        self.assertTrue(DjenService.cobre_andamento_da_juri(self.db, 1, self.TEXTO_JURI, date(2026, 12, 11)))
        self.assertFalse(DjenService.cobre_andamento_da_juri(self.db, 1, "Conclusos para despacho", date(2026, 12, 11)))
        self.assertFalse(DjenService.cobre_andamento_da_juri(self.db, 1, self.TEXTO_JURI, date(2026, 11, 1)))


class ClienteTest(unittest.TestCase):
    def test_pagina_ate_acabar(self):
        paginas = [
            {"count": 150, "items": [{"id": i} for i in range(100)]},
            {"count": 150, "items": [{"id": i} for i in range(100, 150)]},
        ]
        cliente = DjenClient(base_url="http://x", dormir=lambda s: None, pausa=0)
        cliente._consultar = lambda params: paginas[params["pagina"] - 1]
        itens = list(cliente.comunicacoes_da_oab("1", "sp", HOJE, HOJE))
        self.assertEqual(len(itens), 150)

    def test_erro_vira_djen_error(self):
        cliente = DjenClient(base_url="http://127.0.0.1:9", dormir=lambda s: None, pausa=0)
        with self.assertRaises(DjenError):
            list(cliente.comunicacoes_da_oab("1", "SP", HOJE, HOJE))

    def test_consulta_passa_pelo_proxy_configurado(self):
        import threading
        from http.server import BaseHTTPRequestHandler, HTTPServer

        pedidos = []

        class Proxy(BaseHTTPRequestHandler):
            def do_GET(self):
                pedidos.append((self.path, self.headers.get("Proxy-Authorization")))
                corpo = b'{"count": 1, "items": [{"id": 7}]}'
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(corpo)))
                self.end_headers()
                self.wfile.write(corpo)

            def log_message(self, *args):
                pass

        servidor = HTTPServer(("127.0.0.1", 0), Proxy)
        threading.Thread(target=servidor.serve_forever, daemon=True).start()
        try:
            porta = servidor.server_address[1]
            cliente = DjenClient(
                base_url="http://djen.invalido", dormir=lambda s: None, pausa=0,
                proxy_url=f"http://nomos:segredo@127.0.0.1:{porta}",
            )
            itens = list(cliente.comunicacoes_do_processo("1" * 20, HOJE, HOJE))
        finally:
            servidor.shutdown()
        self.assertEqual(itens, [{"id": 7}])
        self.assertTrue(pedidos[0][0].startswith("http://djen.invalido/api/v1/comunicacao?"))
        self.assertTrue(pedidos[0][1].startswith("Basic "))


if __name__ == "__main__":
    unittest.main()
