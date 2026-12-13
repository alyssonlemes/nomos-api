import json
import unittest

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

import app.models  # noqa: F401  registra todos os modelos
from app.database import Base
from app.models.escavador_callback import EscavadorCallback
from app.models.legal_action import LegalAction
from app.models.notification import Notification
from app.models.processo_monitoramento import ProcessoMonitoramento
from app.models.processo_movimento import ProcessoMovimento
from app.models.processo_prazo import ProcessoPrazo
from app.models.user import User
from app.services.jurimai_callback_service import (
    TEXTO_SEGREDO,
    JurimaiCallbackService,
    faltou_no_aviso,
    movimentacoes_do_processo,
)
from app.services.jurimai_client import JurimaiError

CNJ = "1016124-65.2023.8.26.0477"
DIGITOS = "10161246520238260477"


class ClienteQueNaoPodeSerChamado:
    def listar_movimentacoes(self, numero):
        raise AssertionError("o aviso de processo já traz as movimentações")


class ClienteSemLista:
    """A Juri+ responde 404 para processo em segredo ou não encontrado."""

    def __init__(self):
        self.chamadas = 0

    def listar_movimentacoes(self, numero):
        self.chamadas += 1
        raise JurimaiError("Processo não encontrado", 404)


class ClienteComLista:
    def __init__(self, movimentacoes):
        self.movimentacoes = movimentacoes
        self.chamadas = 0

    def listar_movimentacoes(self, numero):
        self.chamadas += 1
        return self.movimentacoes


def aviso_iniciado(movimentacoes, **extra):
    return {
        "evento": "monitoramento_iniciado",
        "monitoramento_id": 479,
        "processo": DIGITOS,
        "movimentacoes": movimentacoes,
        "ts": "2026-12-10T14:20:00Z",
        **extra,
    }


def aviso_movimentacao(novas, **extra):
    return {
        "evento": "movimentacao",
        "monitoramento_id": 479,
        "processo": DIGITOS,
        "segredo_de_justica": False,
        "qtd_novas": len(novas),
        "movimentacoes_novas": novas,
        "ts": "2026-12-11T07:00:00Z",
        **extra,
    }


class AvisoDeProcessoTest(unittest.TestCase):
    def setUp(self):
        engine = create_engine("sqlite://")
        Base.metadata.create_all(engine)
        self.db = sessionmaker(bind=engine, autoflush=False)()
        self.db.add(User(id=1, email="bia@teste.com.br", hashed_password="x", organization_id=1))
        self.db.add(
            LegalAction(
                id=1,
                number=CNJ,
                title="Processo teste",
                client_id=1,
                organization_id=1,
                user_id=1,
                action_type_id=1,
                legal_status_id=1,
            )
        )
        self.db.add(
            ProcessoMonitoramento(
                id=1,
                organization_id=1,
                legal_action_id=1,
                escavador_id=479,
                numero_cnj=CNJ,
                numero_digitos=DIGITOS,
                status="PENDENTE",
                ativo=True,
            )
        )
        self.db.commit()

    def tearDown(self):
        self.db.close()

    def _processar(self, payload, client=None):
        JurimaiCallbackService.processar(self.db, payload, client or ClienteQueNaoPodeSerChamado())

    def _movimentos(self):
        return self.db.query(ProcessoMovimento).order_by(ProcessoMovimento.data_hora).all()

    def _abertos(self):
        return [mov for mov in self._movimentos() if mov.tratado_em is None]

    def test_iniciado_grava_historico_e_deixa_so_o_mais_recente_a_tratar(self):
        self._processar(
            aviso_iniciado(
                [
                    {"id": "a1", "data": "2023-05-02", "nome": "Distribuição"},
                    {"id": "a2", "data": "2025-08-10", "nome": "Conclusos para despacho"},
                    {"id": "a3", "data": "2024-01-15", "nome": "Audiência"},
                ]
            )
        )

        self.assertEqual(len(self._movimentos()), 3)
        self.assertEqual([mov.nome for mov in self._abertos()], ["Conclusos para despacho"])
        self.assertEqual(self.db.query(Notification).count(), 1)
        monitoramento = self.db.query(ProcessoMonitoramento).one()
        self.assertEqual(monitoramento.status, "ENCONTRADO")
        self.assertIsNotNone(monitoramento.data_ultima_verificacao)
        self.assertEqual(self.db.query(EscavadorCallback).one().event, "monitoramento_iniciado")

    def test_historico_em_partes_continua_com_um_so_a_tratar(self):
        self._processar(
            aviso_iniciado(
                [{"data": "2023-05-02", "nome": "Distribuição"}, {"data": "2024-01-15", "nome": "Audiência"}],
                parte=1,
                partes=2,
            )
        )
        self._processar(
            aviso_iniciado(
                [{"data": "2025-08-10", "nome": "Sentença"}, {"data": "2025-02-01", "nome": "Réplica"}],
                parte=2,
                partes=2,
            )
        )

        self.assertEqual(len(self._movimentos()), 4)
        self.assertEqual([mov.nome for mov in self._abertos()], ["Sentença"])

    def test_parte_mais_antiga_do_historico_nao_reabre_nada(self):
        self._processar(aviso_iniciado([{"data": "2025-08-10", "nome": "Sentença"}], parte=1, partes=2))
        self._processar(aviso_iniciado([{"data": "2023-05-02", "nome": "Distribuição"}], parte=2, partes=2))

        self.assertEqual([mov.nome for mov in self._abertos()], ["Sentença"])
        self.assertEqual(self.db.query(Notification).count(), 1)

    def _prazos_abertos(self):
        prazos = self.db.query(ProcessoPrazo).filter(ProcessoPrazo.status.in_(("aberto", "conferir")))
        return sorted(prazo.conteudo for prazo in prazos)

    def test_historico_antigo_nao_abre_prazo(self):
        self._processar(
            aviso_iniciado(
                [
                    {"id": "a1", "data": "2024-05-10", "nome": "Citação", "descricao": "Expedida carta de citação."},
                    {"id": "a2", "data": "2025-02-01", "nome": "Intimação", "descricao": "Manifeste-se em 15 dias."},
                    {"id": "a3", "data": "2025-08-10", "nome": "Decisão", "descricao": "Defiro a liminar."},
                ]
            )
        )

        self.assertEqual(self._prazos_abertos(), ["Decisão. Defiro a liminar."])

    def test_parte_mais_nova_do_historico_fecha_o_prazo_da_anterior(self):
        self._processar(aviso_iniciado([{"data": "2024-05-10", "nome": "Intimação"}], parte=1, partes=2))
        self.assertEqual(self._prazos_abertos(), ["Intimação"])

        self._processar(aviso_iniciado([{"data": "2025-08-10", "nome": "Sentença"}], parte=2, partes=2))

        self.assertEqual(self._prazos_abertos(), ["Sentença"])

    def test_movimentacao_nova_fica_a_tratar_e_avisa(self):
        self._processar(aviso_iniciado([{"data": "2025-08-10", "nome": "Conclusos"}]))
        self._processar(
            aviso_movimentacao([{"id": "c4673c5fbe11a2f7", "data": "2026-12-11", "nome": "Intimação"}])
        )

        self.assertEqual([mov.nome for mov in self._abertos()], ["Conclusos", "Intimação"])
        self.assertEqual(self.db.query(Notification).count(), 2)

    def test_movimentacao_sem_historico_antes_entra_a_tratar(self):
        self._processar(aviso_movimentacao([{"data": "2026-12-11", "nome": "Intimação"}]))

        self.assertEqual([mov.nome for mov in self._abertos()], ["Intimação"])

    def test_reenvio_do_mesmo_aviso_nao_duplica(self):
        aviso = aviso_movimentacao([{"data": "2026-12-11", "nome": "Intimação"}])
        self._processar(aviso)
        self._processar({**aviso, "reenvio": True})

        self.assertEqual(len(self._movimentos()), 1)
        self.assertEqual(self.db.query(Notification).count(), 1)

    def test_entidades_html_do_texto_sao_convertidas(self):
        self._processar(
            aviso_movimentacao([{"data": "2026-11-18", "nome": "Ac&oacute;rd&atilde;o. Apelacao N&ordm; 1016124"}])
        )

        self.assertEqual([mov.nome for mov in self._movimentos()], ["Acórdão. Apelacao Nº 1016124"])

    def test_localiza_pelo_numero_quando_o_id_nao_bate(self):
        self._processar(aviso_movimentacao([{"data": "2026-12-11", "nome": "Intimação"}], monitoramento_id=999))

        self.assertEqual(len(self._movimentos()), 1)

    def test_aviso_cortado_busca_a_lista(self):
        lista = [
            {"data": "2026-12-11", "nome": "Intimação", "descricao": None, "grau": "G1"},
            {"data": "2026-12-11", "nome": "Juntada de petição", "descricao": None, "grau": "G1"},
        ]
        cliente = ClienteComLista(lista)
        aviso = aviso_movimentacao([{"data": "2026-12-11", "nome": "Intimação"}])
        aviso["qtd_novas"] = 2
        self._processar(aviso, cliente)

        self.assertEqual(cliente.chamadas, 1)
        self.assertEqual(len(self._movimentos()), 2)

    def test_evento_desconhecido_e_ignorado(self):
        self._processar({"evento": "outro", "monitoramento_id": 479})

        self.assertEqual(self.db.query(EscavadorCallback).count(), 0)
        self.assertEqual(len(self._movimentos()), 0)

    def test_historico_fica_marcado_no_complemento(self):
        self._processar(aviso_iniciado([{"data": "2025-08-10", "nome": "Conclusos", "grau": "G2"}]))

        complemento = json.loads(self._movimentos()[0].complemento_json)
        self.assertEqual(complemento["carga"], "historico")
        self.assertEqual(complemento["grau"], "G2")

    def test_dois_andamentos_iguais_no_mesmo_dia_ficam_os_dois(self):
        self._processar(
            aviso_movimentacao(
                [
                    {"id": "m1", "data": "2026-12-11", "nome": "Intimação"},
                    {"id": "m2", "data": "2026-12-11", "nome": "Intimação"},
                ]
            )
        )

        self.assertEqual(len(self._movimentos()), 2)
        self.assertEqual(len(self._abertos()), 2)

    def test_mesmo_id_repetido_no_aviso_grava_uma_vez(self):
        self._processar(
            aviso_movimentacao(
                [
                    {"id": "m1", "data": "2026-12-11", "nome": "Intimação"},
                    {"id": "m1", "data": "2026-12-11", "nome": "Intimação"},
                ]
            )
        )

        self.assertEqual(len(self._movimentos()), 1)

    def test_aviso_cortado_nao_reabre_o_historico(self):
        self._processar(
            aviso_iniciado(
                [
                    {"data": "2023-05-02", "nome": "Distribuição"},
                    {"data": "2026-12-01", "nome": "Conclusos para despacho"},
                ]
            )
        )
        lista = [
            {"data": "2023-05-02", "nome": "Distribuição", "descricao": "Distribuído por sorteio", "grau": "G1"},
            {"data": "2026-12-01", "nome": "Conclusos para despacho", "descricao": None, "grau": "G1"},
            {"data": "2026-12-11", "nome": "Juntada de petição", "descricao": None, "grau": "G1"},
            {"data": "2026-12-11", "nome": "Despacho", "descricao": "Cite-se.", "grau": "G1"},
        ]
        aviso = aviso_movimentacao([{"id": "n1", "data": "2026-12-11", "nome": "Juntada de petição"}])
        aviso["qtd_novas"] = 2
        self._processar(aviso, ClienteComLista(lista))

        self.assertEqual(len(self._movimentos()), 4)
        self.assertEqual(
            sorted(mov.nome for mov in self._abertos()),
            ["Conclusos para despacho", "Despacho. Cite-se.", "Juntada de petição"],
        )

    def test_aviso_cortado_sem_historico_abre_so_as_novas(self):
        lista = [
            {"data": "2023-05-02", "nome": "Distribuição", "descricao": None, "grau": "G1"},
            {"data": "2026-12-01", "nome": "Conclusos para despacho", "descricao": None, "grau": "G1"},
            {"data": "2026-12-10", "nome": "Intimação", "descricao": None, "grau": "G1"},
            {"data": "2026-12-11", "nome": "Juntada de petição", "descricao": None, "grau": "G1"},
        ]
        aviso = aviso_movimentacao([{"id": "n1", "data": "2026-12-11", "nome": "Juntada de petição"}])
        aviso["qtd_novas"] = 2
        self._processar(aviso, ClienteComLista(lista))

        self.assertEqual(len(self._movimentos()), 4)
        self.assertEqual([mov.nome for mov in self._abertos()], ["Intimação", "Juntada de petição"])

    def test_aviso_cortado_sem_lista_grava_o_que_veio(self):
        cliente = ClienteSemLista()
        aviso = aviso_movimentacao([{"id": "n1", "data": "2026-12-11", "nome": "Intimação"}])
        aviso["qtd_novas"] = 3
        self._processar(aviso, cliente)

        self.assertEqual(cliente.chamadas, 1)
        self.assertEqual([mov.nome for mov in self._movimentos()], ["Intimação"])

    def test_segredo_de_justica_vira_aviso_sem_consultar_a_lista(self):
        aviso = aviso_movimentacao([], segredo_de_justica=True)
        aviso["qtd_novas"] = 2
        self._processar(aviso)
        self._processar({**aviso, "reenvio": True})

        self.assertEqual([mov.nome for mov in self._abertos()], [TEXTO_SEGREDO])
        self.assertEqual(self.db.query(Notification).count(), 1)

    def test_segredo_sem_novidade_nao_grava_nada(self):
        aviso = aviso_movimentacao([], segredo_de_justica=True)
        aviso["qtd_novas"] = 0
        self._processar(aviso)

        self.assertEqual(len(self._movimentos()), 0)


class LeituraDoAvisoTest(unittest.TestCase):
    def test_pega_movimentacoes_novas(self):
        aviso = aviso_movimentacao([{"id": "x", "data": "2026-12-11", "nome": "Intimação"}, "lixo"])
        self.assertEqual(len(movimentacoes_do_processo(aviso)), 1)

    def test_aviso_sem_lista_devolve_vazio(self):
        self.assertEqual(movimentacoes_do_processo({"evento": "movimentacao"}), [])

    def test_faltou_no_aviso(self):
        novas = [{"data": "2026-12-11", "nome": "Intimação"}]
        self.assertFalse(faltou_no_aviso({"qtd_novas": 1}, novas))
        self.assertTrue(faltou_no_aviso({"qtd_novas": 3}, novas))
        self.assertFalse(faltou_no_aviso({}, novas))


if __name__ == "__main__":
    unittest.main()
