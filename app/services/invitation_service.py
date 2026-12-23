from sqlalchemy import func
from sqlalchemy.orm import Session
from app.models.invitation import Invitation, InvitationStatus
from app.models.user import User

class InvitationService:
    """Service para operações com convites"""
    
    @staticmethod
    def create(db: Session, email: str, organization_id: int, invited_by_id: int, role: str = None, profile_id: int = None) -> Invitation:
        """Cria um novo convite"""
        # Se já existe um convite aceito para esse email e organização, não criar outro
        existing_accepted = db.query(Invitation).filter(
            func.lower(Invitation.email) == email.lower(),
            Invitation.organization_id == organization_id,
            Invitation.status == InvitationStatus.ACCEPTED
        ).first()

        if existing_accepted:
            membro = db.query(User.id).filter(
                func.lower(User.email) == email.lower(),
                User.organization_id == organization_id,
            ).first()
            if membro:
                raise ValueError("Este usuário já faz parte da organização.")
            # Aceite antigo de quem saiu ou foi excluído: não vale mais e
            # bloquearia o próximo aceite (email, organização e status são únicos).
            db.delete(existing_accepted)
            db.flush()

        # Se já existe um convite pendente, retorne-o em vez de criar duplicado
        existing_pending = db.query(Invitation).filter(
            func.lower(Invitation.email) == email.lower(),
            Invitation.organization_id == organization_id,
            Invitation.status == InvitationStatus.PENDING
        ).first()

        if existing_pending:
            return existing_pending

        invitation = Invitation(
            email=email,
            organization_id=organization_id,
            invited_by_id=invited_by_id,
            status=InvitationStatus.PENDING,
            role=role,
            profile_id=profile_id,
        )
        db.add(invitation)
        db.commit()
        db.refresh(invitation)
        return invitation
    
    @staticmethod
    def get_by_id(db: Session, invitation_id: int) -> Invitation:
        """Busca convite por ID"""
        return db.query(Invitation).filter(Invitation.id == invitation_id).first()
    
    @staticmethod
    def get_pending_by_email(db: Session, email: str) -> list[Invitation]:
        """Busca convites pendentes por email"""
        return db.query(Invitation).filter(
            func.lower(Invitation.email) == email.lower(),
            Invitation.status == InvitationStatus.PENDING
        ).all()
    
    @staticmethod
    def get_by_organization(db: Session, organization_id: int, status: str = None) -> list[Invitation]:
        """Busca convites por organização"""
        query = db.query(Invitation).filter(Invitation.organization_id == organization_id)
        
        if status:
            query = query.filter(Invitation.status == status)
        
        return query.all()
    
    @staticmethod
    def accept(db: Session, invitation_id: int) -> Invitation:
        """Aceita um convite"""
        invitation = db.query(Invitation).filter(Invitation.id == invitation_id).first()

        if invitation:
            InvitationService._liberar_status(db, invitation, InvitationStatus.ACCEPTED)
            invitation.status = InvitationStatus.ACCEPTED
            db.commit()
            db.refresh(invitation)

        return invitation
    
    @staticmethod
    def reject(db: Session, invitation_id: int) -> Invitation:
        """Rejeita um convite"""
        invitation = db.query(Invitation).filter(Invitation.id == invitation_id).first()
        
        if invitation:
            InvitationService._liberar_status(db, invitation, InvitationStatus.REJECTED)
            invitation.status = InvitationStatus.REJECTED
            db.commit()
            db.refresh(invitation)
        
        return invitation

    @staticmethod
    def _liberar_status(db: Session, invitation: Invitation, status: InvitationStatus) -> None:
        """Apaga o convite anterior do mesmo email e organização que já está nesse status.

        A tabela só aceita um convite por email, organização e status. Sem isso,
        recusar o segundo convite (ou aceitar de novo depois de sair) quebra.
        """
        db.query(Invitation).filter(
            Invitation.email == invitation.email,
            Invitation.organization_id == invitation.organization_id,
            Invitation.status == status,
            Invitation.id != invitation.id,
        ).delete(synchronize_session=False)
    
    @staticmethod
    def delete(db: Session, invitation_id: int) -> bool:
        """Deleta um convite"""
        invitation = db.query(Invitation).filter(Invitation.id == invitation_id).first()
        
        if invitation:
            db.delete(invitation)
            db.commit()
            return True
        
        return False
