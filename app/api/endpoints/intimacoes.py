"""Intimações do DJEN e OABs dos advogados."""

from datetime import datetime, timedelta, timezone
from typing import Optional

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, status
from sqlalchemy import or_
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.api.deps import exigir_permissao, get_current_active_user, get_data_filter_user_id
from app.database import SessionLocal, get_db
from app.models.advogado_oab import AdvogadoOab
from app.models.intimacao import Intimacao
from app.models.legal_action import LegalAction
from app.models.user import User
from app.schemas.intimacao import (
    BuscaIntimacoesResponse,
    IntimacaoListResponse,
    IntimacaoResponse,
    OabCreate,
    OabResponse,
)
from app.services.djen_client import DjenError
from app.services.djen_service import DjenService, _processo_do_escritorio, normalizar_oab

router = APIRouter()

# Cada processo é uma chamada ao DJEN, com pausa para respeitar o limite de taxa.
MAX_PROCESSOS_NO_BOTAO = 15


def _organizacao(usuario: User) -> int:
    if not usuario.organization_id:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Usuário sem escritório.")
    return usuario.organization_id


def _buscar_em_segundo_plano(oab_id: int) -> None:
    db = SessionLocal()
    try:
        oab = db.get(AdvogadoOab, oab_id)
        if oab is not None:
            DjenService.capturar_oab(db, oab)
    except DjenError:
        db.rollback()  # a busca agendada tenta de novo
    finally:
        db.close()


# ----------------------------------------------------------------- OABs


@router.get("/oabs", response_model=list[OabResponse], summary="Listar minhas OABs")
def listar_oabs(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    return (
        db.query(AdvogadoOab)
        .filter(AdvogadoOab.user_id == current_user.id)
        .order_by(AdvogadoOab.id)
        .all()
    )


@router.post("/oabs", response_model=OabResponse, status_code=status.HTTP_201_CREATED, summary="Cadastrar OAB")
def cadastrar_oab(
    dados: OabCreate,
    background: BackgroundTasks,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    organization_id = _organizacao(current_user)
    try:
        numero, uf = normalizar_oab(dados.numero, dados.uf)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc))
    oab = AdvogadoOab(user_id=current_user.id, organization_id=organization_id, numero=numero, uf=uf)
    db.add(oab)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Esta OAB já está cadastrada.")
    db.refresh(oab)
    # Primeira busca logo em seguida: o advogado vê as intimações do último mês sem esperar a rodada.
    background.add_task(_buscar_em_segundo_plano, oab.id)
    return oab


@router.delete("/oabs/{oab_id}", status_code=status.HTTP_204_NO_CONTENT, summary="Remover OAB")
def remover_oab(
    oab_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    oab = db.query(AdvogadoOab).filter(AdvogadoOab.id == oab_id, AdvogadoOab.user_id == current_user.id).first()
    if not oab:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="OAB não encontrada.")
    db.delete(oab)
    db.commit()


@router.post("/buscar", response_model=BuscaIntimacoesResponse, summary="Buscar agora as intimações das minhas OABs")
def buscar_agora(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    oabs = db.query(AdvogadoOab).filter(AdvogadoOab.user_id == current_user.id).all()
    # Processos do advogado que não foram buscados na última hora (o resto fica com a rodada automática).
    recente = datetime.now(timezone.utc) - timedelta(hours=1)
    processos = (
        db.query(LegalAction)
        .filter(
            LegalAction.organization_id == _organizacao(current_user),
            LegalAction.is_active.isnot(False),
            or_(LegalAction.user_id == current_user.id, LegalAction.assigned_users.any(User.id == current_user.id)),
            or_(LegalAction.djen_buscado_ate.is_(None), LegalAction.djen_buscado_ate < recente),
        )
        .order_by(LegalAction.djen_buscado_ate.is_(None).desc(), LegalAction.djen_buscado_ate)
        .limit(MAX_PROCESSOS_NO_BOTAO)
        .all()
    )
    novas = 0
    try:
        for oab in oabs:
            novas += DjenService.capturar_oab(db, oab)
        for acao in processos:
            novas += DjenService.capturar_processo(db, acao)
    except DjenError as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"O DJEN não respondeu agora ({exc.status_code}). Tente de novo em alguns minutos.",
        )
    return BuscaIntimacoesResponse(novas=novas, oabs=len(oabs))


# ----------------------------------------------------------- intimações


def _consulta(db: Session, organization_id: int, filter_user_id: Optional[int]):
    consulta = db.query(Intimacao).filter(Intimacao.organization_id == organization_id)
    if filter_user_id is not None:
        consulta = consulta.filter(Intimacao.user_id == filter_user_id)
    return consulta


@router.get("", response_model=IntimacaoListResponse, summary="Listar intimações do DJEN")
def listar_intimacoes(
    situacao: str = Query("a_vincular", pattern="^(a_vincular|vinculadas|descartadas|todas)$"),
    search: Optional[str] = Query(None),
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=200),
    db: Session = Depends(get_db),
    current_user: User = Depends(exigir_permissao("processos", "visualizar")),
    filter_user_id: Optional[int] = Depends(get_data_filter_user_id),
):
    base = _consulta(db, _organizacao(current_user), filter_user_id)
    a_vincular_q = base.filter(Intimacao.legal_action_id.is_(None), Intimacao.descartada_em.is_(None))
    if situacao == "a_vincular":
        consulta = a_vincular_q
    elif situacao == "vinculadas":
        consulta = base.filter(Intimacao.legal_action_id.isnot(None))
    elif situacao == "descartadas":
        consulta = base.filter(Intimacao.descartada_em.isnot(None))
    else:
        consulta = base
    if search and search.strip():
        termo = search.strip()
        digitos = "".join(c for c in termo if c.isdigit())
        filtros = [Intimacao.texto.ilike(f"%{termo}%"), Intimacao.nome_orgao.ilike(f"%{termo}%")]
        if digitos:
            filtros.append(Intimacao.numero_processo.like(f"%{digitos}%"))
        consulta = consulta.filter(or_(*filtros))
    total = consulta.count()
    itens = (
        consulta.order_by(Intimacao.data_disponibilizacao.desc(), Intimacao.id.desc())
        .offset(skip)
        .limit(limit)
        .all()
    )
    return IntimacaoListResponse(total=total, a_vincular=a_vincular_q.count(), intimacoes=itens)


def _intimacao(db: Session, intimacao_id: int, usuario: User, filter_user_id: Optional[int]) -> Intimacao:
    intimacao = _consulta(db, _organizacao(usuario), filter_user_id).filter(Intimacao.id == intimacao_id).first()
    if not intimacao:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Intimação não encontrada.")
    return intimacao


@router.post("/{intimacao_id}/vincular", response_model=IntimacaoResponse, summary="Ligar ao processo cadastrado")
def vincular_intimacao(
    intimacao_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(exigir_permissao("processos", "editar")),
    filter_user_id: Optional[int] = Depends(get_data_filter_user_id),
):
    intimacao = _intimacao(db, intimacao_id, current_user, filter_user_id)
    if intimacao.legal_action_id is None:
        acao = _processo_do_escritorio(db, intimacao.organization_id, intimacao.numero_processo)
        if acao is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Nenhum processo com este número está cadastrado. Cadastre o processo primeiro.",
            )
        DjenService.vincular(db, intimacao, acao, avisar=False)
        db.commit()
        db.refresh(intimacao)
    return intimacao


@router.post("/{intimacao_id}/descartar", response_model=IntimacaoResponse, summary="Descartar intimação")
def descartar_intimacao(
    intimacao_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(exigir_permissao("processos", "editar")),
    filter_user_id: Optional[int] = Depends(get_data_filter_user_id),
):
    intimacao = _intimacao(db, intimacao_id, current_user, filter_user_id)
    if intimacao.descartada_em is None:
        intimacao.descartada_em = datetime.now(timezone.utc)
        db.add(intimacao)
        db.commit()
        db.refresh(intimacao)
    return intimacao


@router.post("/{intimacao_id}/restaurar", response_model=IntimacaoResponse, summary="Desfazer o descarte")
def restaurar_intimacao(
    intimacao_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(exigir_permissao("processos", "editar")),
    filter_user_id: Optional[int] = Depends(get_data_filter_user_id),
):
    intimacao = _intimacao(db, intimacao_id, current_user, filter_user_id)
    if intimacao.descartada_em is not None:
        intimacao.descartada_em = None
        db.add(intimacao)
        db.commit()
        db.refresh(intimacao)
    return intimacao
