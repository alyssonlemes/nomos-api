"""Recebe o aviso da Juri+ e grava a movimentação nova no processo.

O acompanhamento de processo manda dois eventos: monitoramento_iniciado, com o
histórico, logo depois de criado, e movimentacao, a cada andamento novo. Os dois
já trazem as movimentações no aviso. A consulta paga só entra quando o aviso
avisa de andamento novo que não coube nele.

O evento monitoramento.novidade é dos acompanhamentos de lista (CPF, CNPJ, nome,
OAB) e traz só números. Para ele buscamos a lista de movimentações.

A lista paga devolve o processo inteiro e não traz o id da Juri+. Por isso ela é
comparada com o que já está gravado pela data e pelo texto: só entra o que falta.
Processo em segredo de justiça chega sem conteúdo e a lista responde 404; nesse
caso fica um aviso para conferir nos autos, sem consultar a lista.
"""

from __future__ import annotations

import hashlib
import html
import json
import logging
from dataclasses import dataclass
from datetime import date, datetime, timezone
from typing import Any, Optional

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, selectinload

from app.core.datas import hoje_no_brasil
from app.domain.prazo_processual import (
    STATUS_ABERTO,
    STATUS_CONFERIR,
    STATUS_CUMPRIDO,
    STATUS_NENHUM,
    apenas_digitos,
    decidir_prazo,
)
from app.models.escavador_callback import EscavadorCallback
from app.models.legal_action import LegalAction
from app.models.notification import Notification
from app.models.processo_monitoramento import ProcessoMonitoramento
from app.models.processo_movimento import ProcessoMovimento
from app.models.processo_prazo import ProcessoPrazo
from app.services.djen_service import DjenService
from app.services.jurimai_client import JurimaiClient, JurimaiError

logger = logging.getLogger(__name__)

_LIMITE_TEXTO = 280

EVENTO_LISTA = "monitoramento.novidade"
EVENTO_INICIADO = "monitoramento_iniciado"
EVENTO_MOVIMENTACAO = "movimentacao"
EVENTOS_TRATADOS = (EVENTO_LISTA, EVENTO_INICIADO, EVENTO_MOVIMENTACAO)

_CAMPOS_COM_MOVIMENTACOES = ("movimentacoes_novas", "movimentacoes", "historico")
_CARGA_HISTORICO = "historico"

TEXTO_SEGREDO = (
    "Movimentação nova em processo sob segredo de justiça. "
    "O conteúdo não vem no aviso; consulte os autos no tribunal."
)


@dataclass
class Lote:
    """Andamentos de um aviso.

    lista_completa marca a lista paga, que traz o processo inteiro. so_novas marca o
    aviso de movimentação, que por definição só traz novidade: mesmo sem nada gravado
    antes (o aviso com o histórico pode não ter chegado), tudo nele fica a tratar.
    """

    itens: list[dict[str, Any]]
    lista_completa: bool = False
    novas: Optional[int] = None
    so_novas: bool = False


class JurimaiCallbackService:
    @staticmethod
    def processar(db: Session, payload: dict[str, Any], client: JurimaiClient | None = None) -> None:
        evento = payload.get("evento") or payload.get("event")
        if evento not in EVENTOS_TRATADOS:
            logger.info("Aviso da Juri+ ignorado: evento %s", evento)
            return

        chave = _chave(payload)
        db.add(EscavadorCallback(uuid=chave, event=str(evento)[:64]))
        try:
            db.flush()
        except IntegrityError:
            db.rollback()
            logger.info("Aviso da Juri+ já processado")
            return

        registros = _localizar(db, payload)
        if not registros:
            db.commit()
            return

        try:
            lote = _movimentos(evento, payload, registros[0], client or JurimaiClient())
        except JurimaiError:
            db.rollback()
            raise

        historico = evento == EVENTO_INICIADO
        verificado = _data_hora(payload.get("em") or payload.get("ts"))
        for registro in registros:
            registro.status = "ENCONTRADO"
            if verificado:
                registro.data_ultima_verificacao = verificado
            _aplicar_lista(db, registro, lote, historico)
            db.add(registro)

        try:
            db.commit()
        except IntegrityError as exc:
            # Outro aviso do mesmo processo gravou ao mesmo tempo. Nada deste fica
            # gravado, nem a marca de recebido: a Juri+ reenvia e o reenvio entra.
            db.rollback()
            logger.warning("Aviso da Juri+ colidiu com outro do mesmo processo; pedindo reenvio")
            raise JurimaiError("Aviso concorrente do mesmo processo. Reenvie.", 503) from exc


def movimentos_no_aviso(payload: dict[str, Any]) -> list[dict[str, Any]] | None:
    """A documentação manda uma lista de números. Se um dia vier o andamento, usamos ele e não consultamos de novo."""
    novidades = payload.get("novidades")
    if not isinstance(novidades, list) or not novidades:
        return None
    if all(_eh_andamento(item) for item in novidades):
        return [item for item in novidades if isinstance(item, dict)]
    return None


def movimentacoes_do_processo(payload: dict[str, Any]) -> list[dict[str, Any]]:
    """Andamentos que vêm no próprio aviso de processo (movimentacao ou monitoramento_iniciado)."""
    for campo in _CAMPOS_COM_MOVIMENTACOES:
        itens = payload.get(campo)
        if isinstance(itens, list):
            return [item for item in itens if _eh_andamento(item)]
    return []


def faltou_no_aviso(payload: dict[str, Any], recebidas: list[dict[str, Any]]) -> bool:
    """O aviso tem limite de tamanho. Se diz que há mais andamentos novos do que trouxe, falta buscar."""
    novas = payload.get("qtd_novas")
    return isinstance(novas, int) and not isinstance(novas, bool) and novas > len(recebidas)


def codigo_movimentacao(movimentacao: dict[str, Any]) -> str:
    """Chave do andamento no processo. Com o id da Juri+, a chave é o id: dois andamentos
    iguais no mesmo dia continuam sendo dois."""
    identificador = _id_juri(movimentacao)
    if identificador:
        base = f"id|{identificador}"
    else:
        base = "|".join(
            str(movimentacao.get(campo) or "")
            for campo in ("data", "nome", "descricao", "conteudo", "grau")
        )
    resumo = hashlib.sha256(base.encode("utf-8")).hexdigest()[:32]
    return f"juri-{resumo}"


def _id_juri(movimentacao: dict[str, Any]) -> str:
    valor = movimentacao.get("id")
    if isinstance(valor, bool) or not isinstance(valor, (str, int)):
        return ""
    return str(valor).strip()


def _eh_andamento(item: object) -> bool:
    if not isinstance(item, dict):
        return False
    return any(isinstance(item.get(campo), str) and item.get(campo).strip() for campo in ("nome", "descricao", "conteudo"))


def _movimentos(
    evento: str,
    payload: dict[str, Any],
    registro: ProcessoMonitoramento,
    client: JurimaiClient,
) -> Lote:
    if evento == EVENTO_LISTA:
        embutidos = movimentos_no_aviso(payload)
        if embutidos is not None:
            return Lote(embutidos)
        lista = _consultar_lista(client, registro.numero_cnj)
        return Lote(lista or [], lista_completa=lista is not None)

    recebidas = movimentacoes_do_processo(payload)
    if evento != EVENTO_MOVIMENTACAO:
        return Lote(recebidas)
    if em_segredo(payload) and not recebidas:
        novas = payload.get("qtd_novas")
        if isinstance(novas, int) and not isinstance(novas, bool) and novas <= 0:
            return Lote([])
        return Lote([_aviso_de_segredo(payload)], so_novas=True)
    if faltou_no_aviso(payload, recebidas):
        lista = _consultar_lista(client, registro.numero_cnj)
        if lista is not None:
            return Lote(lista, lista_completa=True, novas=payload["qtd_novas"])
    return Lote(recebidas, so_novas=True)


def em_segredo(payload: dict[str, Any]) -> bool:
    return payload.get("segredo_de_justica") is True


def _aviso_de_segredo(payload: dict[str, Any]) -> dict[str, Any]:
    momento = str(payload.get("ts") or payload.get("em") or "")
    dia = _data(momento) or hoje_no_brasil()
    return {
        "id": f"segredo|{momento or _chave(payload)}",
        "data": dia.isoformat(),
        "nome": TEXTO_SEGREDO,
    }


def _consultar_lista(client: JurimaiClient, numero: str) -> Optional[list[dict[str, Any]]]:
    """A consulta paga. 404 é processo que a Juri+ não devolve (segredo ou não encontrado)."""
    try:
        return client.listar_movimentacoes(numero)
    except JurimaiError as exc:
        if exc.status_code == 404:
            logger.info("Lista de movimentações indisponível para o processo do aviso")
            return None
        raise


def _chave(payload: dict[str, Any]) -> str:
    # O reenvio chega com reenvio: true. É o mesmo aviso.
    conteudo = {campo: valor for campo, valor in payload.items() if campo != "reenvio"}
    bruto = json.dumps(conteudo, sort_keys=True, ensure_ascii=False, default=str)
    return hashlib.sha256(bruto.encode("utf-8")).hexdigest()[:80]


def _localizar(db: Session, payload: dict[str, Any]) -> list[ProcessoMonitoramento]:
    consulta = db.query(ProcessoMonitoramento).options(
        selectinload(ProcessoMonitoramento.legal_action).selectinload(LegalAction.assigned_users)
    ).filter(ProcessoMonitoramento.ativo.is_(True))

    alvo = payload.get("processo") or payload.get("alvo")
    digitos = apenas_digitos(alvo) if isinstance(alvo, str) else ""
    if len(digitos) != 20:
        digitos = ""

    monitoramento_id = payload.get("monitoramento_id")
    if isinstance(monitoramento_id, int) or (isinstance(monitoramento_id, str) and monitoramento_id.isdigit()):
        por_id = consulta.filter(ProcessoMonitoramento.escavador_id == int(monitoramento_id)).all()
        # O id só vale se for do mesmo processo do aviso.
        if digitos:
            por_id = [registro for registro in por_id if registro.numero_digitos == digitos]
        if por_id:
            return por_id

    if not digitos:
        return []
    return consulta.filter(ProcessoMonitoramento.numero_digitos == digitos).all()


def permanecer_a_tratar(movimentos: list[dict[str, Any]], primeira_carga: bool) -> list[dict[str, Any]]:
    """Na primeira carga o histórico inteiro chega junto. Só a mais recente fica a tratar."""
    if primeira_carga and len(movimentos) > 1:
        return [_mais_recente(movimentos)]
    return list(movimentos)


def _aplicar_lista(
    db: Session,
    registro: ProcessoMonitoramento,
    lote: Lote | list[dict[str, Any]],
    historico: bool = False,
) -> None:
    if not isinstance(lote, Lote):
        lote = Lote(list(lote))
    anteriores = (
        db.query(ProcessoMovimento)
        .filter(
            ProcessoMovimento.legal_action_id == registro.legal_action_id,
            ProcessoMovimento.codigo.like("juri-%"),
        )
        .all()
    )
    # Sem nada gravado, só é histórico o que não diz quantas novidades traz.
    primeira_carga = historico or (not anteriores and not lote.so_novas and lote.novas is None)
    itens = so_as_novas(anteriores, lote.itens) if lote.lista_completa else lote.itens
    gravados = {mov.codigo for mov in anteriores}
    # Prazo cujo andamento foi apagado ainda segura a chave (o banco exige chave única).
    ocupados = gravados | {
        codigo
        for (codigo,) in db.query(ProcessoPrazo.escavador_movimentacao_id)
        .filter(ProcessoPrazo.legal_action_id == registro.legal_action_id)
        .all()
    }
    ids_no_aviso: set[str] = set()
    novos: list[tuple[str, dict[str, Any]]] = []
    for movimentacao in itens:
        identificador = _id_juri(movimentacao)
        if identificador and identificador in ids_no_aviso:
            continue
        codigo = _codigo_livre(movimentacao, gravados, ocupados, lote.lista_completa)
        if codigo is None:
            continue
        if identificador:
            ids_no_aviso.add(identificador)
        ocupados.add(codigo)
        novos.append((codigo, movimentacao))
    if not novos:
        return

    agora = datetime.now(timezone.utc)
    em_aberto = permanecer_a_tratar([item for _, item in novos], primeira_carga)
    if primeira_carga:
        em_aberto = _um_so_do_historico(db, anteriores, em_aberto, agora)
    elif lote.novas is not None and len(em_aberto) > lote.novas:
        # O que passa da quantidade de novas é histórico que não tinha chegado.
        em_aberto = _mais_recentes(em_aberto, max(lote.novas, 0))
    # A intimação que já entrou pelo DJEN fica gravada, mas sem segundo prazo nem segundo aviso.
    pelo_djen = {
        id(item)
        for item in em_aberto
        if DjenService.cobre_andamento_da_juri(db, registro.legal_action_id, _conteudo(item), _data(item.get("data")))
    }
    em_aberto = [item for item in em_aberto if id(item) not in pelo_djen]
    abertos = {id(item) for item in em_aberto}
    for codigo, item in novos:
        tratado_em = None if id(item) in abertos else agora
        _gravar(db, registro, item, codigo, primeira_carga, tratado_em)
    for item in em_aberto:
        _avisar(db, registro, item)


def so_as_novas(anteriores: list[ProcessoMovimento], itens: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Tira da lista completa o que já está gravado, um por um, pela data e pelo texto.

    O aviso traz o andamento sem descrição e a lista paga traz com descrição e grau,
    então a chave não serve para comparar as duas origens.
    """
    livres = list(anteriores)
    pendentes = list(itens)
    for exato in (True, False):
        sobra = []
        for item in pendentes:
            par = next((mov for mov in livres if _mesmo_andamento(mov, item, exato)), None)
            if par is None:
                sobra.append(item)
            else:
                livres.remove(par)
        pendentes = sobra
    return pendentes


def _mesmo_andamento(movimento: ProcessoMovimento, item: dict[str, Any], exato: bool) -> bool:
    if _dia(movimento.data_hora) != _data(item.get("data")):
        return False
    salvo = _normalizar(movimento.nome)
    if exato:
        return salvo == _normalizar(_conteudo(item)[:4000])
    nome = _normalizar(item.get("nome"))
    return bool(nome) and (salvo == nome or salvo.startswith(f"{nome}. "))


def _codigo_livre(
    movimentacao: dict[str, Any],
    gravados: set[str],
    ocupados: set[str],
    lista_completa: bool,
) -> Optional[str]:
    """Chave para gravar, ou None se o andamento já foi recebido.

    Na lista completa a comparação com o gravado já foi feita, então chave repetida é
    outro andamento igual e ganha sufixo. No aviso, chave já gravada é reentrega.
    """
    base = codigo_movimentacao(movimentacao)
    if base in gravados and not lista_completa:
        return None
    codigo, sufixo = base, 2
    while codigo in ocupados:
        codigo = f"{base}-{sufixo}"
        sufixo += 1
    return codigo


def _mais_recentes(movimentos: list[dict[str, Any]], quantidade: int) -> list[dict[str, Any]]:
    def ordem(item: dict[str, Any]) -> date:
        return _data(item.get("data")) or date.min

    return sorted(movimentos, key=ordem, reverse=True)[:quantidade]


def _um_so_do_historico(
    db: Session,
    anteriores: list[ProcessoMovimento],
    em_aberto: list[dict[str, Any]],
    agora: datetime,
) -> list[dict[str, Any]]:
    """O histórico pode chegar em várias partes. Só o andamento mais recente dele fica a tratar."""
    if not em_aberto:
        return em_aberto
    candidata = _data(em_aberto[0].get("data")) or date.min
    pendentes = [mov for mov in anteriores if mov.tratado_em is None and _do_historico(mov)]
    if any(mov.data_hora and _dia(mov.data_hora) >= candidata for mov in pendentes):
        return []
    for mov in pendentes:
        mov.tratado_em = agora
    _fechar_prazos(db, pendentes)
    return em_aberto


def _fechar_prazos(db: Session, movimentos: list[ProcessoMovimento]) -> None:
    """Andamento do histórico que deixou de ser o mais recente não segura prazo aberto."""
    if not movimentos:
        return
    db.query(ProcessoPrazo).filter(
        ProcessoPrazo.legal_action_id == movimentos[0].legal_action_id,
        ProcessoPrazo.escavador_movimentacao_id.in_([mov.codigo for mov in movimentos]),
        ProcessoPrazo.status.in_((STATUS_ABERTO, STATUS_CONFERIR)),
    ).update({ProcessoPrazo.status: STATUS_CUMPRIDO}, synchronize_session=False)


def _do_historico(movimento: ProcessoMovimento) -> bool:
    try:
        complemento = json.loads(movimento.complemento_json or "{}")
    except (TypeError, ValueError):
        return False
    return isinstance(complemento, dict) and complemento.get("carga") == _CARGA_HISTORICO


def _gravar(
    db: Session,
    registro: ProcessoMonitoramento,
    movimentacao: dict[str, Any],
    codigo: str,
    historico: bool = False,
    tratado_em: Optional[datetime] = None,
) -> ProcessoMovimento:
    """Grava o andamento. O que já chega tratado (histórico) não abre prazo."""
    acao = registro.legal_action
    conteudo = _conteudo(movimentacao)
    data_mov = _data(movimentacao.get("data"))
    calculado = decidir_prazo(
        tipo="ANDAMENTO",
        conteudo=conteudo,
        texto_extra=_texto(movimentacao.get("nome")),
        data_movimentacao=data_mov,
    )
    complemento: dict[str, Any] = {"origem": "ANDAMENTO", "grau": movimentacao.get("grau")}
    if _id_juri(movimentacao):
        complemento["id"] = _id_juri(movimentacao)
    if historico:
        complemento["carga"] = _CARGA_HISTORICO
    movimento = ProcessoMovimento(
        legal_action_id=acao.id,
        codigo=codigo,
        nome=conteudo[:4000],
        data_hora=datetime.combine(data_mov, datetime.min.time(), tzinfo=timezone.utc) if data_mov else None,
        complemento_json=json.dumps(complemento, ensure_ascii=False),
        tratado_em=tratado_em,
    )
    db.add(movimento)
    if calculado.status != STATUS_NENHUM and tratado_em is None:
        db.add(
            ProcessoPrazo(
                organization_id=acao.organization_id,
                legal_action_id=acao.id,
                escavador_movimentacao_id=codigo,
                origem="ANDAMENTO",
                conteudo=conteudo,
                data_movimentacao=data_mov,
                dias_prazo=calculado.dias,
                data_vencimento=calculado.data_vencimento,
                status=calculado.status,
            )
        )
    return movimento


def _avisar(db: Session, registro: ProcessoMonitoramento, movimentacao: dict[str, Any]) -> None:
    conteudo = _conteudo(movimentacao)
    data_mov = _data(movimentacao.get("data"))
    calculado = decidir_prazo(
        tipo="ANDAMENTO",
        conteudo=conteudo,
        texto_extra=_texto(movimentacao.get("nome")),
        data_movimentacao=data_mov,
    )
    titulo, mensagem = _texto_alerta(
        registro.legal_action.number,
        conteudo,
        calculado.status,
        calculado.data_vencimento,
        calculado.dias,
    )
    _notificar(db, registro, titulo, mensagem)


def _mais_recente(movimentos: list[dict[str, Any]]) -> dict[str, Any]:
    def ordem(item: dict[str, Any]) -> date:
        return _data(item.get("data")) or date.min

    return max(movimentos, key=ordem)


def _texto(valor: object) -> str:
    """A Juri+ manda o texto com entidades HTML (N&ordm;, &quot;); grava já convertido."""
    return html.unescape(str(valor or "")).strip()


def _conteudo(movimentacao: dict[str, Any]) -> str:
    nome = _texto(movimentacao.get("nome"))
    descricao = _texto(movimentacao.get("descricao") or movimentacao.get("conteudo"))
    if nome and descricao and descricao not in nome:
        return f"{nome}. {descricao}"
    return descricao or nome or "Movimentação sem texto"


def _texto_alerta(
    numero: str,
    conteudo: str,
    status: str,
    vencimento: Optional[date],
    dias: Optional[int],
) -> tuple[str, str]:
    trecho = conteudo.replace("\n", " ").strip()
    if len(trecho) > _LIMITE_TEXTO:
        trecho = trecho[: _LIMITE_TEXTO - 1] + "…"
    if status == STATUS_ABERTO and vencimento and dias:
        return (
            f"Prazo de {dias} dias no processo {numero}",
            f"{trecho} Vencimento estimado: {vencimento.strftime('%d/%m/%Y')}. Confira o texto oficial.",
        )
    if status == STATUS_CONFERIR:
        return (
            f"Movimentação para conferir prazo — {numero}",
            f"{trecho} O texto não informa a quantidade de dias. Abra o processo e confira o prazo.",
        )
    return (f"Nova movimentação no processo {numero}", trecho)


def _notificar(db: Session, registro: ProcessoMonitoramento, titulo: str, mensagem: str) -> None:
    acao = registro.legal_action
    destinatarios = {usuario.id for usuario in acao.assigned_users}
    if acao.user_id:
        destinatarios.add(acao.user_id)
    for user_id in destinatarios:
        db.add(
            Notification(
                user_id=user_id,
                organization_id=acao.organization_id,
                legal_action_id=acao.id,
                title=titulo[:255],
                message=mensagem[:1000],
            )
        )


def _dia(valor: Optional[datetime]) -> Optional[date]:
    """Dia do andamento. Gravamos meia-noite UTC; a sessão do banco pode estar em outro fuso."""
    if valor is None:
        return None
    if valor.tzinfo is not None:
        valor = valor.astimezone(timezone.utc)
    return valor.date()


def _normalizar(texto: object) -> str:
    return " ".join(html.unescape(str(texto or "")).split()).casefold()


def _data(valor: object) -> Optional[date]:
    if not isinstance(valor, str) or not valor.strip():
        return None
    try:
        return date.fromisoformat(valor[:10])
    except ValueError:
        return None


def _data_hora(valor: object) -> Optional[datetime]:
    if not isinstance(valor, str) or not valor.strip():
        return None
    try:
        return datetime.fromisoformat(valor.replace("Z", "+00:00"))
    except ValueError:
        return None
