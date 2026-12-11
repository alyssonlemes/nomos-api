import asyncio
import time

from fastapi import APIRouter, Depends, HTTPException, Query, status, WebSocket, WebSocketDisconnect
from fastapi.concurrency import run_in_threadpool
from fastapi.encoders import jsonable_encoder
from jose import JWTError, jwt
from sqlalchemy.orm import Session

from app.database import get_db
from app.api.deps import get_current_active_user, get_user_organization
from app.models.user import User
from app.schemas.notification import NotificationListResponse, NotificationResponse
from app.services.notification_service import NotificationService
from app.services.user_service import UserService
from app.core.config import settings
from app.core.tempo_real import notificacoes
from app.database import SessionLocal

router = APIRouter()

# Leitura do banco mesmo sem aviso: cobre notificação gravada por outro processo da API.
INTERVALO_SEGUNDOS = 5
# Fechamento por token inválido ou vencido. O front não reconecta com esse código.
CODIGO_TOKEN_INVALIDO = 1008
SNAPSHOT_LIMITE = 5

@router.get("", response_model=NotificationListResponse, summary="Listar notificacoes")
def list_notifications(
    skip: int = Query(0, ge=0),
    limit: int = Query(100, ge=1, le=500),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
    organization_id: int = Depends(get_user_organization),
):
    notifications, total = NotificationService.list_for_user(
        db,
        user_id=current_user.id,
        organization_id=organization_id,
        skip=skip,
        limit=limit,
    )
    return NotificationListResponse(total=total, notifications=notifications)

@router.patch(
    "/{notification_id}/read",
    response_model=NotificationResponse,
    summary="Marcar notificacao como lida",
)
def mark_notification_as_read(
    notification_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
    organization_id: int = Depends(get_user_organization),
):
    notification = NotificationService.mark_as_read(
        db,
        notification_id=notification_id,
        user_id=current_user.id,
        organization_id=organization_id,
    )
    if not notification:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Notificacao nao encontrada",
        )
    return notification

def _sessao_do_token(token: str) -> tuple[int, int, float] | None:
    """(usuário, organização, vencimento do token) ou None se não puder ouvir avisos."""
    try:
        payload = jwt.decode(token, settings.SECRET_KEY, algorithms=[settings.ALGORITHM])
    except JWTError:
        return None
    email = payload.get("sub")
    if not email:
        return None
    db = SessionLocal()
    try:
        user = UserService.get_by_email(db, email=email)
        if not user or not user.is_active or not user.organization_id:
            return None
        vence = float(payload.get("exp") or 0) or float("inf")
        return user.id, user.organization_id, vence
    finally:
        db.close()


def _serializar(itens) -> list[dict]:
    return jsonable_encoder([NotificationResponse.model_validate(item) for item in itens])


def _ultimas(user_id: int, organization_id: int) -> tuple[list[dict], int]:
    db = SessionLocal()
    try:
        itens, _ = NotificationService.list_for_user(
            db,
            user_id=user_id,
            organization_id=organization_id,
            skip=0,
            limit=SNAPSHOT_LIMITE,
        )
        ultimo = max((item.id for item in itens), default=0)
        return _serializar(itens), ultimo
    finally:
        db.close()


def _desde(user_id: int, organization_id: int, since_id: int) -> list[dict]:
    db = SessionLocal()
    try:
        return _serializar(
            NotificationService.list_for_user_since_id(
                db,
                user_id=user_id,
                organization_id=organization_id,
                since_id=since_id,
                limit=50,
            )
        )
    finally:
        db.close()


async def _ate_desconectar(websocket: WebSocket) -> None:
    """Lê o socket só para saber quando o cliente sai. Sem isso o laço não termina."""
    try:
        while True:
            mensagem = await websocket.receive()
            if mensagem.get("type") == "websocket.disconnect":
                return
    except (WebSocketDisconnect, RuntimeError):
        return


@router.websocket("/ws")
async def notifications_ws(websocket: WebSocket):
    token = websocket.query_params.get("token")
    sessao = await run_in_threadpool(_sessao_do_token, token) if token else None

    await websocket.accept()
    if sessao is None:
        # Aceita e fecha com código: o navegador vê o motivo e não reconecta em laço.
        await websocket.close(code=CODIGO_TOKEN_INVALIDO)
        return

    user_id, organization_id, vence = sessao
    sinal = notificacoes.inscrever(user_id)
    leitor = asyncio.create_task(_ate_desconectar(websocket))
    try:
        itens, ultimo_id = await run_in_threadpool(_ultimas, user_id, organization_id)
        await websocket.send_json({"type": "snapshot", "notifications": itens})

        while not leitor.done():
            espera = asyncio.create_task(sinal.wait())
            try:
                await asyncio.wait(
                    {leitor, espera},
                    timeout=INTERVALO_SEGUNDOS,
                    return_when=asyncio.FIRST_COMPLETED,
                )
            finally:
                espera.cancel()
            if leitor.done():
                break
            if time.time() >= vence:
                await websocket.close(code=CODIGO_TOKEN_INVALIDO)
                break
            sinal.clear()
            novos = await run_in_threadpool(_desde, user_id, organization_id, ultimo_id)
            if novos:
                ultimo_id = novos[-1]["id"]
                await websocket.send_json({"type": "new", "notifications": novos})
    except (WebSocketDisconnect, RuntimeError, OSError):
        # Cliente saiu no meio de um envio.
        pass
    finally:
        notificacoes.cancelar(user_id, sinal)
        leitor.cancel()
