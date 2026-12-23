from typing import Optional, List, Tuple
from sqlalchemy.orm import Session

from app.models.legal_action_type import LegalActionType
from app.schemas.legal_action_type import LegalActionTypeCreate, LegalActionTypeUpdate
from app.core.listing import paginate
from app.services.catalogo_escritorio import exigir_proprio, visivel

class LegalActionTypeService:
    """Serviço para CRUD de tipos de ação jurídica."""

    @staticmethod
    def get_by_id(db: Session, type_id: int, organization_id: Optional[int]) -> Optional[LegalActionType]:
        """Busca tipo por ID."""
        return db.query(LegalActionType).filter(LegalActionType.id == type_id, visivel(LegalActionType, organization_id)).first()

    @staticmethod
    def get_by_code(db: Session, code: str, organization_id: Optional[int]) -> Optional[LegalActionType]:
        """Busca tipo por código."""
        return db.query(LegalActionType).filter(LegalActionType.code == code, visivel(LegalActionType, organization_id)).first()

    @staticmethod
    def get_all(
        db: Session,
        organization_id: Optional[int],
        skip: int = 0,
        limit: int = 100,
        search: Optional[str] = None,
        sort_by: Optional[str] = None,
        sort_dir: Optional[str] = None,
    ) -> Tuple[List[LegalActionType], int]:
        """Lista tipos com paginação, busca e ordenação no banco."""
        query = db.query(LegalActionType).filter(visivel(LegalActionType, organization_id))
        if search:
            term = f"%{search}%"
            query = query.filter(
                LegalActionType.name.ilike(term) | LegalActionType.code.ilike(term)
            )
        return paginate(
            query,
            columns={
                "name": LegalActionType.name,
                "code": LegalActionType.code,
                "description": LegalActionType.description,
                "id": LegalActionType.id,
            },
            sort_by=sort_by,
            sort_dir=sort_dir,
            default="id",
            tiebreaker=LegalActionType.id,
            skip=skip,
            limit=limit,
        )

    @staticmethod
    def create(db: Session, data_in: LegalActionTypeCreate, organization_id: int) -> LegalActionType:
        """Cria um novo tipo."""
        code = data_in.code.strip().lower()
        if LegalActionTypeService.get_by_code(db, code, organization_id):
            return None  # caller should check and raise 400
        db_type = LegalActionType(
            organization_id=organization_id,
            name=data_in.name,
            code=code,
            description=data_in.description,
        )
        db.add(db_type)
        db.commit()
        db.refresh(db_type)
        return db_type

    @staticmethod
    def update(
        db: Session,
        type_id: int,
        organization_id: int,
        data_in: LegalActionTypeUpdate,
    ) -> Optional[LegalActionType]:
        """Atualiza um tipo."""
        db_type = LegalActionTypeService.get_by_id(db, type_id, organization_id)
        if not db_type:
            return None
        exigir_proprio(db_type)
        update_data = data_in.model_dump(exclude_unset=True)
        for campo in ("name", "code"):
            if update_data.get(campo, "") is None:
                update_data.pop(campo)
        if "code" in update_data:
            update_data["code"] = update_data["code"].strip().lower()
        for field, value in update_data.items():
            setattr(db_type, field, value)
        db.add(db_type)
        db.commit()
        db.refresh(db_type)
        return db_type

    @staticmethod
    def delete(db: Session, type_id: int, organization_id: int) -> Optional[LegalActionType]:
        """Remove um tipo (falha se houver legal_actions usando)."""
        db_type = LegalActionTypeService.get_by_id(db, type_id, organization_id)
        if not db_type:
            return None
        exigir_proprio(db_type)
        db.delete(db_type)
        db.commit()
        return db_type
