"""Captura das intimações do DJEN pela OAB dos advogados do escritório.

Para cada OAB cadastrada, o Nomos consulta a API pública do CNJ e grava cada
comunicação nova uma vez por escritório:

- processo cadastrado no Nomos: vira andamento "djen-<id>" com prazo e aviso,
  e aparece na tela de publicações junto com os avisos da Juri+;
- processo fora do Nomos: fica na lista "a vincular", já com o prazo
  calculado, e se liga sozinha quando o processo for cadastrado.

A Juri+ também manda as intimações como andamento, com o mesmo texto. Quando
as duas fontes trazem o mesmo ato, vale o que chegou primeiro e não há segundo
prazo nem segundo aviso.

O prazo é contado da data de disponibilização (art. 224 do CPC e art. 4º da
Lei 11.419): a publicação é o primeiro dia útil seguinte e a contagem começa
no dia útil depois dela.
"""

from __future__ import annotations

import json
import logging
import re
import unicodedata
from datetime import date, datetime, time, timedelta, timezone
from difflib import SequenceMatcher
from html.parser import HTMLParser
from typing import Any, Iterable, Optional

from sqlalchemy import or_
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.domain.prazo_processual import (
    STATUS_ABERTO,
    STATUS_CONFERIR,
    STATUS_NENHUM,
    PrazoCalculado,
    apenas_digitos,
    decidir_prazo,
)
from app.models.advogado_oab import AdvogadoOab
from app.models.intimacao import Intimacao
from app.models.legal_action import LegalAction
from app.models.notification import Notification
from app.models.organization import Organization
from app.models.processo_movimento import ProcessoMovimento
from app.models.processo_prazo import ProcessoPrazo
from app.services.djen_client import DjenClient, DjenError

logger = logging.getLogger(__name__)

PREFIXO_CODIGO = "djen-"
ORIGEM_PRAZO = "PUBLICACAO"
# Primeira busca de uma OAB: o bastante para pegar prazos que ainda correm.
DIAS_PRIMEIRA_BUSCA = 30
# As buscas seguintes repetem um dia para não perder o que saiu depois da última.
DIAS_SOBREPOSICAO = 1
# A Juri+ data o andamento pela expedição ou pela disponibilização; aceitamos a diferença.
JANELA_MESMO_ATO = (timedelta(days=3), timedelta(days=1))
# Trecho em comum, em letras e números, para dizer que dois textos são o mesmo ato.
TRECHO_MINIMO_MESMO_ATO = 40
LIMITE_TEXTO_AVISO = 220

UFS = {
    "AC", "AL", "AM", "AP", "BA", "CE", "DF", "ES", "GO", "MA", "MG", "MS", "MT", "PA",
    "PB", "PE", "PI", "PR", "RJ", "RN", "RO", "RR", "RS", "SC", "SE", "SP", "TO",
}


# --------------------------------------------------------------------- texto


class _Texto(HTMLParser):
    _BLOCOS = {"p", "br", "div", "section", "tr", "header", "article", "li", "h1", "h2", "h3", "h4", "h5", "h6", "table"}
    _IGNORAR = {"style", "script", "head", "title"}

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.partes: list[str] = []
        self._ignorando = 0

    def handle_starttag(self, tag: str, attrs: Any) -> None:
        if tag in self._IGNORAR:
            self._ignorando += 1
        elif tag in self._BLOCOS:
            self.partes.append("\n")
        elif tag == "td":
            self.partes.append(" ")

    def handle_endtag(self, tag: str) -> None:
        if tag in self._IGNORAR:
            self._ignorando = max(0, self._ignorando - 1)
        elif tag in self._BLOCOS:
            self.partes.append("\n")

    def handle_data(self, data: str) -> None:
        if not self._ignorando:
            self.partes.append(data)


def texto_da_comunicacao(html_ou_texto: Optional[str]) -> str:
    """O DJEN manda o texto em HTML, com entidades (N&ordm;). Devolve texto corrido em linhas."""
    leitor = _Texto()
    leitor.feed(str(html_ou_texto or ""))
    leitor.close()
    linhas = [" ".join(linha.split()) for linha in "".join(leitor.partes).splitlines()]
    return "\n".join(linha for linha in linhas if linha)


def _assinatura(texto: object) -> str:
    """Só letras e números, sem acento e em minúsculas: o que sobra igual entre DJEN e Juri+."""
    decomposto = unicodedata.normalize("NFKD", str(texto or ""))
    return "".join(c for c in decomposto if c.isalnum() and not unicodedata.combining(c)).casefold()


def mesmo_ato(texto_a: object, texto_b: object) -> bool:
    a = _assinatura(texto_a)[:600]
    b = _assinatura(texto_b)[:600]
    if len(a) < TRECHO_MINIMO_MESMO_ATO or len(b) < TRECHO_MINIMO_MESMO_ATO:
        return False
    comparacao = SequenceMatcher(None, a, b, autojunk=False)
    trecho = comparacao.find_longest_match(0, len(a), 0, len(b))
    return trecho.size >= TRECHO_MINIMO_MESMO_ATO


# ------------------------------------------------------------------------ OAB


def normalizar_oab(numero: object, uf: object) -> tuple[str, str]:
    """Número só com dígitos e sem zeros à esquerda; UF em maiúsculas. ValueError se inválida."""
    digitos = apenas_digitos(str(numero or "")).lstrip("0")
    sigla = str(uf or "").strip().upper()
    if not digitos or len(digitos) > 9:
        raise ValueError("Número da OAB inválido.")
    if sigla not in UFS:
        raise ValueError("UF da OAB inválida.")
    return digitos, sigla


# --------------------------------------------------------------------- prazo


def _eh(tipo: Optional[str], *palavras: str) -> bool:
    base = _assinatura(tipo)
    return any(base.startswith(palavra) for palavra in palavras)


def prazo_da_comunicacao(item: dict[str, Any], texto: str, disponibilizacao: date) -> PrazoCalculado:
    tipo = item.get("tipoComunicacao")
    if _eh(tipo, "listadedistribuicao"):
        return PrazoCalculado(status=STATUS_NENHUM, dias=None, data_vencimento=None)
    tipo_prazo = ORIGEM_PRAZO if _eh(tipo, "intimacao", "citacao") else None
    return decidir_prazo(
        tipo=tipo_prazo,
        conteudo=texto,
        texto_extra=str(item.get("tipoDocumento") or ""),
        data_movimentacao=disponibilizacao,
    )


# ------------------------------------------------------------------- serviço


def _data(valor: object) -> Optional[date]:
    if not isinstance(valor, str) or len(valor) < 10:
        return None
    try:
        return date.fromisoformat(valor[:10])
    except ValueError:
        return None


def _cancelada(item: dict[str, Any]) -> bool:
    return item.get("ativo") is False or bool(item.get("data_cancelamento")) or item.get("status") == "C"


def _meia_noite(dia: date) -> datetime:
    return datetime.combine(dia, time.min, tzinfo=timezone.utc)


def _cortar(texto: Optional[str], tamanho: int) -> Optional[str]:
    if texto is None:
        return None
    texto = str(texto).strip()
    return texto[:tamanho] or None


class DjenService:
    """Regras da captura. As funções recebem a sessão e não fazem commit, salvo capturar_*."""

    # ------------------------------------------------------------ captura

    @staticmethod
    def capturar_todas(
        db: Session,
        client: Optional[DjenClient] = None,
        hoje: Optional[date] = None,
        buscadas_antes_de: Optional[datetime] = None,
    ) -> int:
        """Busca as intimações das OABs e dos processos de escritórios ativos. Devolve quantas são novas.

        buscadas_antes_de pula o que foi atualizado há pouco (por outra instância ou pelo botão).
        """
        client = client or DjenClient()
        consulta = (
            db.query(AdvogadoOab)
            .join(Organization, Organization.id == AdvogadoOab.organization_id)
            .filter(Organization.is_active.is_(True))
        )
        if buscadas_antes_de is not None:
            consulta = consulta.filter(
                or_(AdvogadoOab.buscado_ate.is_(None), AdvogadoOab.buscado_ate < buscadas_antes_de)
            )
        oabs = consulta.order_by(AdvogadoOab.id).all()
        novas = 0
        for oab in oabs:
            try:
                novas += DjenService.capturar_oab(db, oab, client, hoje)
            except DjenError as exc:
                db.rollback()
                logger.warning("DJEN: busca da OAB %s/%s falhou: %s", oab.numero, oab.uf, exc)
                if exc.status_code == 429:
                    return novas  # o resto fica para a próxima rodada

        # Pelo número, cada processo cadastrado recebe as intimações mesmo sem OAB do escritório.
        processos = (
            db.query(LegalAction)
            .join(Organization, Organization.id == LegalAction.organization_id)
            .filter(Organization.is_active.is_(True), LegalAction.is_active.isnot(False))
        )
        if buscadas_antes_de is not None:
            processos = processos.filter(
                or_(LegalAction.djen_buscado_ate.is_(None), LegalAction.djen_buscado_ate < buscadas_antes_de)
            )
        for acao in processos.order_by(LegalAction.id).all():
            if len(apenas_digitos(acao.number or "")) != 20:
                continue
            try:
                novas += DjenService.capturar_processo(db, acao, client, hoje)
            except DjenError as exc:
                db.rollback()
                logger.warning("DJEN: busca do processo %s falhou: %s", acao.id, exc)
                if exc.status_code == 429:
                    break
        return novas

    @staticmethod
    def capturar_processo(
        db: Session,
        acao: LegalAction,
        client: Optional[DjenClient] = None,
        hoje: Optional[date] = None,
    ) -> int:
        """Intimações do processo pelo número. A primeira busca traz o último mês sem aviso individual."""
        client = client or DjenClient()
        hoje = hoje or datetime.now(timezone.utc).date()
        numero = apenas_digitos(acao.number or "")
        if len(numero) != 20:
            return 0
        primeira = acao.djen_buscado_ate is None
        inicio = _inicio_da_busca(acao.djen_buscado_ate, hoje)

        novas: list[Intimacao] = []
        for item in client.comunicacoes_do_processo(numero, inicio, hoje):
            if apenas_digitos(str(item.get("numero_processo") or "")) != numero:
                continue
            intimacao = DjenService._gravar(
                db, acao.organization_id, None, item, avisar=not primeira, hoje=hoje
            )
            if intimacao is not None:
                novas.append(intimacao)

        if primeira and novas:
            _resumo_do_processo(db, acao, novas)
        acao.djen_buscado_ate = datetime.now(timezone.utc)
        db.add(acao)
        try:
            db.commit()
        except IntegrityError:
            db.rollback()
            logger.info("DJEN: busca concorrente do processo %s; descartada.", acao.id)
            return 0
        return len(novas)

    @staticmethod
    def capturar_oab(
        db: Session,
        oab: AdvogadoOab,
        client: Optional[DjenClient] = None,
        hoje: Optional[date] = None,
    ) -> int:
        client = client or DjenClient()
        hoje = hoje or datetime.now(timezone.utc).date()
        primeira = oab.buscado_ate is None
        inicio = _inicio_da_busca(oab.buscado_ate, hoje)

        novas: list[Intimacao] = []
        for item in client.comunicacoes_da_oab(oab.numero, oab.uf, inicio, hoje):
            intimacao = DjenService._gravar(
                db, oab.organization_id, oab.user_id, item, avisar=not primeira, hoje=hoje
            )
            if intimacao is not None:
                novas.append(intimacao)

        if primeira and novas:
            _resumo_da_primeira_busca(db, oab, novas)
        oab.buscado_ate = datetime.now(timezone.utc)
        db.add(oab)
        try:
            db.commit()
        except IntegrityError:
            # Outra busca gravou a mesma comunicação ao mesmo tempo; a próxima rodada acerta.
            db.rollback()
            logger.info("DJEN: busca concorrente da OAB %s/%s; descartada.", oab.numero, oab.uf)
            return 0
        return len(novas)

    @staticmethod
    def _gravar(
        db: Session,
        organization_id: int,
        user_id: Optional[int],
        item: dict[str, Any],
        *,
        avisar: bool,
        hoje: date,
    ) -> Optional[Intimacao]:
        djen_id = item.get("id")
        disponibilizacao = _data(item.get("data_disponibilizacao"))
        numero = apenas_digitos(str(item.get("numero_processo") or ""))
        if not isinstance(djen_id, int) or disponibilizacao is None or len(numero) != 20 or _cancelada(item):
            return None
        existente = (
            db.query(Intimacao.id)
            .filter(Intimacao.organization_id == organization_id, Intimacao.djen_id == djen_id)
            .first()
        )
        if existente:
            return None

        texto = texto_da_comunicacao(item.get("texto")) or str(item.get("tipoDocumento") or "Comunicação sem texto")
        prazo = prazo_da_comunicacao(item, texto, disponibilizacao)
        intimacao = Intimacao(
            organization_id=organization_id,
            user_id=user_id,
            djen_id=djen_id,
            numero_processo=numero,
            numero_processo_mascara=_cortar(item.get("numeroprocessocommascara"), 32),
            sigla_tribunal=_cortar(item.get("siglaTribunal"), 16),
            tipo_comunicacao=_cortar(item.get("tipoComunicacao"), 64),
            tipo_documento=_cortar(item.get("tipoDocumento"), 128),
            nome_orgao=_cortar(item.get("nomeOrgao"), 255),
            nome_classe=_cortar(item.get("nomeClasse"), 255),
            data_disponibilizacao=disponibilizacao,
            texto=texto,
            link=_cortar(item.get("link"), 1024),
            dias_prazo=prazo.dias,
            data_vencimento=prazo.data_vencimento,
            prazo_status=prazo.status,
        )
        db.add(intimacao)
        db.flush()

        acao = _processo_do_escritorio(db, organization_id, numero)
        if acao is not None:
            DjenService.vincular(db, intimacao, acao, avisar=avisar, hoje=hoje)
        elif avisar and prazo.status != STATUS_NENHUM:
            _avisar_sem_processo(db, intimacao)
        return intimacao

    # ------------------------------------------------------------ vínculo

    @staticmethod
    def vincular(
        db: Session,
        intimacao: Intimacao,
        acao: LegalAction,
        *,
        avisar: bool = True,
        hoje: Optional[date] = None,
    ) -> None:
        """Liga a intimação ao processo: andamento, prazo e aviso, sem repetir o que a Juri+ já trouxe."""
        hoje = hoje or datetime.now(timezone.utc).date()
        intimacao.legal_action_id = acao.id
        db.add(intimacao)

        igual = _andamento_igual_da_juri(db, acao.id, intimacao)
        if igual is not None:
            intimacao.movimento_id = igual.id
            _melhorar_prazo_da_juri(db, acao, igual, intimacao)
            return

        codigo = f"{PREFIXO_CODIGO}{intimacao.djen_id}"
        if db.query(ProcessoMovimento.id).filter(
            ProcessoMovimento.legal_action_id == acao.id, ProcessoMovimento.codigo == codigo
        ).first():
            return
        vencido = intimacao.data_vencimento is not None and intimacao.data_vencimento < hoje
        sem_prazo = intimacao.prazo_status == STATUS_NENHUM
        # O que já venceu (primeira busca, processo cadastrado depois) entra como histórico.
        tratado_em = datetime.now(timezone.utc) if vencido or intimacao.descartada_em else None
        movimento = ProcessoMovimento(
            legal_action_id=acao.id,
            codigo=codigo,
            nome=_titulo_andamento(intimacao)[:4000],
            data_hora=_meia_noite(intimacao.data_disponibilizacao),
            complemento_json=json.dumps(
                {
                    "origem": "DJEN",
                    "djen_id": intimacao.djen_id,
                    "tribunal": intimacao.sigla_tribunal,
                    "orgao": intimacao.nome_orgao,
                    "link": intimacao.link,
                },
                ensure_ascii=False,
            ),
            tratado_em=tratado_em,
        )
        db.add(movimento)
        db.flush()
        intimacao.movimento_id = movimento.id

        if sem_prazo or tratado_em is not None:
            return
        if not db.query(ProcessoPrazo.id).filter(
            ProcessoPrazo.legal_action_id == acao.id, ProcessoPrazo.escavador_movimentacao_id == codigo
        ).first():
            db.add(
                ProcessoPrazo(
                    organization_id=acao.organization_id,
                    legal_action_id=acao.id,
                    escavador_movimentacao_id=codigo,
                    origem=ORIGEM_PRAZO,
                    conteudo=intimacao.texto,
                    data_movimentacao=intimacao.data_disponibilizacao,
                    dias_prazo=intimacao.dias_prazo,
                    data_vencimento=intimacao.data_vencimento,
                    status=intimacao.prazo_status,
                )
            )
        if avisar:
            _avisar_no_processo(db, acao, intimacao)

    @staticmethod
    def vincular_pendentes(db: Session, acao: LegalAction) -> int:
        """Processo recém-cadastrado: liga as intimações que estavam esperando por ele.

        O advogado já foi avisado quando a intimação chegou; aqui só nasce o prazo no processo.
        """
        numero = apenas_digitos(acao.number or "")
        if len(numero) != 20:
            return 0
        pendentes = (
            db.query(Intimacao)
            .filter(
                Intimacao.organization_id == acao.organization_id,
                Intimacao.numero_processo == numero,
                Intimacao.legal_action_id.is_(None),
            )
            .order_by(Intimacao.data_disponibilizacao)
            .all()
        )
        for intimacao in pendentes:
            DjenService.vincular(db, intimacao, acao, avisar=False)
        return len(pendentes)

    @staticmethod
    def cobre_andamento_da_juri(db: Session, legal_action_id: int, texto: str, dia: Optional[date]) -> bool:
        """A Juri+ mandou um andamento que já entrou pelo DJEN? Usado no aviso da Juri+."""
        if dia is None:
            return False
        antes, depois = JANELA_MESMO_ATO
        candidatas = (
            db.query(Intimacao)
            .filter(
                Intimacao.legal_action_id == legal_action_id,
                Intimacao.data_disponibilizacao >= dia - depois,
                Intimacao.data_disponibilizacao <= dia + antes,
            )
            .all()
        )
        return any(mesmo_ato(intimacao.texto, texto) for intimacao in candidatas)


# ------------------------------------------------------------- auxiliares


def _inicio_da_busca(buscado_ate: Optional[datetime], hoje: date) -> date:
    if buscado_ate is None:
        return hoje - timedelta(days=DIAS_PRIMEIRA_BUSCA)
    return min(buscado_ate.date(), hoje) - timedelta(days=DIAS_SOBREPOSICAO)


def _processo_do_escritorio(db: Session, organization_id: int, numero: str) -> Optional[LegalAction]:
    """Processo cadastrado com o mesmo número, com ou sem máscara."""
    candidatos = (
        db.query(LegalAction)
        .filter(
            LegalAction.organization_id == organization_id,
            LegalAction.is_active.isnot(False),
            LegalAction.number.like(f"%{numero[-4:]}%"),
        )
        .all()
    )
    for acao in candidatos:
        if apenas_digitos(acao.number or "") == numero:
            return acao
    return None


def _andamento_igual_da_juri(db: Session, legal_action_id: int, intimacao: Intimacao) -> Optional[ProcessoMovimento]:
    antes, depois = JANELA_MESMO_ATO
    dia = intimacao.data_disponibilizacao
    candidatos = (
        db.query(ProcessoMovimento)
        .filter(
            ProcessoMovimento.legal_action_id == legal_action_id,
            ProcessoMovimento.codigo.like("juri-%"),
            ProcessoMovimento.data_hora >= _meia_noite(dia - antes),
            ProcessoMovimento.data_hora <= _meia_noite(dia + depois),
        )
        .all()
    )
    for movimento in candidatos:
        if mesmo_ato(intimacao.texto, movimento.nome):
            return movimento
    return None


def _melhorar_prazo_da_juri(db: Session, acao: LegalAction, movimento: ProcessoMovimento, intimacao: Intimacao) -> None:
    """O DJEN traz a data oficial de disponibilização; se a Juri+ não achou os dias, usamos os nossos."""
    if intimacao.prazo_status != STATUS_ABERTO or movimento.tratado_em is not None:
        return
    prazo = (
        db.query(ProcessoPrazo)
        .filter(
            ProcessoPrazo.legal_action_id == acao.id,
            ProcessoPrazo.escavador_movimentacao_id == movimento.codigo,
        )
        .first()
    )
    if prazo is None:
        db.add(
            ProcessoPrazo(
                organization_id=acao.organization_id,
                legal_action_id=acao.id,
                escavador_movimentacao_id=movimento.codigo,
                origem=ORIGEM_PRAZO,
                conteudo=intimacao.texto,
                data_movimentacao=intimacao.data_disponibilizacao,
                dias_prazo=intimacao.dias_prazo,
                data_vencimento=intimacao.data_vencimento,
                status=intimacao.prazo_status,
            )
        )
    elif prazo.status == STATUS_CONFERIR:
        prazo.status = intimacao.prazo_status
        prazo.dias_prazo = intimacao.dias_prazo
        prazo.data_vencimento = intimacao.data_vencimento
        prazo.data_movimentacao = intimacao.data_disponibilizacao
        db.add(prazo)


def _titulo_andamento(intimacao: Intimacao) -> str:
    rotulo = " – ".join(parte for parte in (intimacao.tipo_comunicacao, intimacao.tipo_documento) if parte)
    rotulo = f"{rotulo} (DJEN)" if rotulo else "Comunicação (DJEN)"
    return f"{rotulo}. {intimacao.texto}"


def _trecho(texto: str) -> str:
    corrido = " ".join(texto.split())
    if len(corrido) > LIMITE_TEXTO_AVISO:
        return corrido[: LIMITE_TEXTO_AVISO - 1] + "…"
    return corrido


def _texto_aviso(intimacao: Intimacao, numero: str) -> tuple[str, str]:
    trecho = _trecho(intimacao.texto)
    if intimacao.prazo_status == STATUS_ABERTO and intimacao.data_vencimento and intimacao.dias_prazo:
        return (
            f"Intimação: prazo de {intimacao.dias_prazo} dias — {numero}",
            f"{trecho} Vencimento estimado: {intimacao.data_vencimento.strftime('%d/%m/%Y')}. Confira o texto oficial.",
        )
    if intimacao.prazo_status == STATUS_CONFERIR:
        return (
            f"Intimação para conferir prazo — {numero}",
            f"{trecho} O texto não informa a quantidade de dias. Confira o prazo.",
        )
    return (f"Nova comunicação no DJEN — {numero}", trecho)


def _destinatarios(acao: Optional[LegalAction], intimacao: Intimacao) -> set[int]:
    pessoas: set[int] = set()
    if acao is not None:
        pessoas.update(usuario.id for usuario in acao.assigned_users)
        if acao.user_id:
            pessoas.add(acao.user_id)
    if intimacao.user_id:
        pessoas.add(intimacao.user_id)
    return pessoas


def _notificar(db: Session, pessoas: Iterable[int], intimacao: Intimacao, titulo: str, mensagem: str) -> None:
    for user_id in pessoas:
        db.add(
            Notification(
                user_id=user_id,
                organization_id=intimacao.organization_id,
                legal_action_id=intimacao.legal_action_id,
                title=titulo[:255],
                message=mensagem[:1000],
            )
        )


def _avisar_no_processo(db: Session, acao: LegalAction, intimacao: Intimacao) -> None:
    titulo, mensagem = _texto_aviso(intimacao, acao.number)
    _notificar(db, _destinatarios(acao, intimacao), intimacao, titulo, mensagem)


def _avisar_sem_processo(db: Session, intimacao: Intimacao) -> None:
    numero = intimacao.numero_processo_mascara or intimacao.numero_processo
    titulo, mensagem = _texto_aviso(intimacao, numero)
    mensagem = f"{mensagem} Este processo ainda não está cadastrado no Nomos."
    _notificar(db, _destinatarios(None, intimacao), intimacao, titulo, mensagem)


def _resumo_da_primeira_busca(db: Session, oab: AdvogadoOab, novas: list[Intimacao]) -> None:
    """Na primeira busca chegam semanas de intimações: um aviso só, em vez de um por intimação."""
    com_prazo = sum(1 for intimacao in novas if intimacao.prazo_status != STATUS_NENHUM)
    sem_processo = sum(1 for intimacao in novas if intimacao.legal_action_id is None)
    partes = [f"{len(novas)} comunicações dos últimos {DIAS_PRIMEIRA_BUSCA} dias"]
    if com_prazo:
        partes.append(f"{com_prazo} com prazo")
    if sem_processo:
        partes.append(f"{sem_processo} de processos que ainda não estão no Nomos")
    db.add(
        Notification(
            user_id=oab.user_id,
            organization_id=oab.organization_id,
            legal_action_id=None,
            title=f"Intimações da OAB {oab.numero}/{oab.uf} importadas do DJEN",
            message="; ".join(partes) + ".",
        )
    )


def _resumo_do_processo(db: Session, acao: LegalAction, novas: list[Intimacao]) -> None:
    """Primeira busca do processo: um aviso só para os responsáveis."""
    com_prazo = [
        intimacao for intimacao in novas
        if intimacao.prazo_status == STATUS_ABERTO
        and intimacao.data_vencimento is not None
        and intimacao.data_vencimento >= datetime.now(timezone.utc).date()
    ]
    mensagem = f"{len(novas)} comunicações dos últimos {DIAS_PRIMEIRA_BUSCA} dias."
    if com_prazo:
        proximo = min(intimacao.data_vencimento for intimacao in com_prazo)
        mensagem += f" {len(com_prazo)} com prazo correndo; o mais próximo vence em {proximo.strftime('%d/%m/%Y')}."
    pessoas = {usuario.id for usuario in acao.assigned_users}
    if acao.user_id:
        pessoas.add(acao.user_id)
    for user_id in pessoas:
        db.add(
            Notification(
                user_id=user_id,
                organization_id=acao.organization_id,
                legal_action_id=acao.id,
                title=f"Intimações do DJEN importadas — {acao.number}",
                message=mensagem,
            )
        )
