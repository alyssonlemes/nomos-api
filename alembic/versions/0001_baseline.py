"""baseline: schema completo do Nomos

Substitui a cadeia antiga de migrations, que dependia de tabelas criadas
por create_all e por isso não rodava num banco vazio. Cria todo o schema
atual e os catálogos globais de tipos e status de ação.

Bancos que já estavam no head antigo (u6v7w8x9y0z1) devem ser marcados uma
única vez com: alembic stamp --purge 0001_baseline

Revision ID: 0001_baseline
Revises:
Create Date: 2026-12-01
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0001_baseline"
down_revision: Union[str, None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

DEFAULT_TYPES = [
    ("labor", "Trabalhista"),
    ("civil", "Cível"),
    ("criminal", "Criminal"),
    ("admin", "Administrativa"),
    ("tax", "Tributária"),
    ("commercial", "Comercial"),
    ("family", "Família"),
    ("real_estate", "Imóvel"),
    ("other", "Outra"),
]

DEFAULT_STATUSES = [
    ("pre_trial", "Pré-processual"),
    ("filing", "Ajuizamento"),
    ("litigation", "Contencioso"),
    ("execution", "Execução"),
    ("appeal", "Recurso"),
    ("finalized", "Finalizado"),
    ("archived", "Arquivado"),
]


def _seed_catalog(table: str, rows: list[tuple[str, str]]) -> None:
    catalog = sa.table(
        table,
        sa.column("id", sa.Integer),
        sa.column("name", sa.String),
        sa.column("code", sa.String),
    )
    op.bulk_insert(
        catalog,
        [{"id": i, "name": name, "code": code} for i, (code, name) in enumerate(rows, start=1)],
    )
    op.execute(f"SELECT setval(pg_get_serial_sequence('{table}', 'id'), {len(rows)})")


def upgrade() -> None:
    op.create_table('access_profiles',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('organization_id', sa.Integer(), nullable=False),
    sa.Column('name', sa.String(), nullable=False),
    sa.Column('description', sa.String(), nullable=True),
    sa.Column('is_system', sa.Boolean(), nullable=False),
    sa.Column('isolate_data', sa.Boolean(), nullable=False),
    sa.Column('permissions', sa.JSON(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=True),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=True),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('organization_id', 'name', name='uq_access_profile_org_name')
    )
    op.create_index(op.f('ix_access_profiles_id'), 'access_profiles', ['id'], unique=False)
    op.create_index(op.f('ix_access_profiles_organization_id'), 'access_profiles', ['organization_id'], unique=False)
    op.create_table('escavador_callbacks',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('uuid', sa.String(length=80), nullable=False),
    sa.Column('event', sa.String(length=64), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=True),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_escavador_callbacks_id'), 'escavador_callbacks', ['id'], unique=False)
    op.create_index(op.f('ix_escavador_callbacks_uuid'), 'escavador_callbacks', ['uuid'], unique=True)
    op.create_table('jurimetria_dataset',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('tribunal', sa.String(), nullable=False),
    sa.Column('numero_processo', sa.String(), nullable=False),
    sa.Column('data_ajuizamento', sa.Date(), nullable=False),
    sa.Column('classe_processual', sa.String(), nullable=True),
    sa.Column('assunto_codigo', sa.String(), nullable=True),
    sa.Column('area_juridica_principal', sa.String(), nullable=True),
    sa.Column('classe_principal_nome', sa.String(), nullable=True),
    sa.Column('assuntos_json', sa.Text(), nullable=True),
    sa.Column('data_fim', sa.Date(), nullable=True),
    sa.Column('status_processo', sa.String(), nullable=True),
    sa.Column('movimento_encerramento', sa.String(), nullable=True),
    sa.Column('duracao_dias', sa.Integer(), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=True),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=True),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('tribunal', 'numero_processo', name='uq_jurimetria_tribunal_numero')
    )
    op.create_index('idx_jurimetria_area_juridica', 'jurimetria_dataset', ['area_juridica_principal'], unique=False)
    op.create_index('idx_jurimetria_area_status', 'jurimetria_dataset', ['area_juridica_principal', 'status_processo'], unique=False)
    op.create_index('idx_jurimetria_classe_assunto', 'jurimetria_dataset', ['classe_processual', 'assunto_codigo'], unique=False)
    op.create_index('idx_jurimetria_status', 'jurimetria_dataset', ['status_processo'], unique=False)
    op.create_index('idx_jurimetria_tribunal_data', 'jurimetria_dataset', ['tribunal', 'data_ajuizamento'], unique=False)
    op.create_index(op.f('ix_jurimetria_dataset_id'), 'jurimetria_dataset', ['id'], unique=False)
    op.create_index(op.f('ix_jurimetria_dataset_numero_processo'), 'jurimetria_dataset', ['numero_processo'], unique=False)
    op.create_index(op.f('ix_jurimetria_dataset_tribunal'), 'jurimetria_dataset', ['tribunal'], unique=False)
    op.create_table('legal_action_statuses',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('name', sa.String(length=100), nullable=False),
    sa.Column('code', sa.String(length=50), nullable=False),
    sa.Column('description', sa.Text(), nullable=True),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_legal_action_statuses_code'), 'legal_action_statuses', ['code'], unique=True)
    op.create_index(op.f('ix_legal_action_statuses_id'), 'legal_action_statuses', ['id'], unique=False)
    op.create_index(op.f('ix_legal_action_statuses_name'), 'legal_action_statuses', ['name'], unique=False)
    op.create_table('legal_action_types',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('name', sa.String(length=100), nullable=False),
    sa.Column('code', sa.String(length=50), nullable=False),
    sa.Column('description', sa.Text(), nullable=True),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_legal_action_types_code'), 'legal_action_types', ['code'], unique=True)
    op.create_index(op.f('ix_legal_action_types_id'), 'legal_action_types', ['id'], unique=False)
    op.create_index(op.f('ix_legal_action_types_name'), 'legal_action_types', ['name'], unique=False)
    op.create_table('organizations',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('name', sa.String(), nullable=False),
    sa.Column('document', sa.String(), nullable=True),
    sa.Column('legal_representative_name', sa.String(), nullable=True),
    sa.Column('legal_representative_document', sa.String(), nullable=True),
    sa.Column('owner_id', sa.Integer(), nullable=False),
    sa.Column('plano', sa.String(length=32), server_default='essencial', nullable=False),
    sa.Column('mensalidade_centavos', sa.Integer(), nullable=True),
    sa.Column('mensalidade_dia', sa.Integer(), nullable=True),
    sa.Column('is_active', sa.Boolean(), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=True),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=True),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_organizations_document'), 'organizations', ['document'], unique=True)
    op.create_index(op.f('ix_organizations_id'), 'organizations', ['id'], unique=False)
    op.create_index(op.f('ix_organizations_name'), 'organizations', ['name'], unique=False)
    op.create_table('users',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('email', sa.String(), nullable=False),
    sa.Column('hashed_password', sa.String(), nullable=False),
    sa.Column('full_name', sa.String(), nullable=True),
    sa.Column('is_active', sa.Boolean(), nullable=True),
    sa.Column('is_superuser', sa.Boolean(), nullable=True),
    sa.Column('role', sa.String(), nullable=True),
    sa.Column('profile_id', sa.Integer(), nullable=True),
    sa.Column('organization_id', sa.Integer(), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=True),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=True),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_users_email'), 'users', ['email'], unique=True)
    op.create_index(op.f('ix_users_id'), 'users', ['id'], unique=False)
    op.create_index(op.f('ix_users_profile_id'), 'users', ['profile_id'], unique=False)
    op.create_table('activities',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('organization_id', sa.Integer(), nullable=False),
    sa.Column('title', sa.String(), nullable=False),
    sa.Column('description', sa.Text(), nullable=True),
    sa.Column('type', sa.String(length=32), nullable=False),
    sa.Column('responsible_id', sa.Integer(), nullable=True),
    sa.Column('priority', sa.String(length=32), nullable=False),
    sa.Column('status', sa.String(length=32), nullable=False),
    sa.Column('start_date', sa.Date(), nullable=False),
    sa.Column('end_date', sa.Date(), nullable=False),
    sa.Column('event_time', sa.Time(), nullable=True),
    sa.Column('location_or_link', sa.String(), nullable=True),
    sa.Column('estimated_hours', sa.Integer(), nullable=True),
    sa.Column('created_by_id', sa.Integer(), nullable=True),
    sa.Column('observations', sa.Text(), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=True),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=True),
    sa.ForeignKeyConstraint(['created_by_id'], ['users.id'], ondelete='SET NULL'),
    sa.ForeignKeyConstraint(['organization_id'], ['organizations.id'], ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['responsible_id'], ['users.id'], ondelete='SET NULL'),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_activities_id'), 'activities', ['id'], unique=False)
    op.create_table('activity_columns',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('organization_id', sa.Integer(), nullable=False),
    sa.Column('name', sa.String(), nullable=False),
    sa.Column('status', sa.String(length=50), nullable=True),
    sa.Column('order_index', sa.Integer(), nullable=False),
    sa.Column('color', sa.String(), nullable=True),
    sa.Column('is_default', sa.Boolean(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=True),
    sa.ForeignKeyConstraint(['organization_id'], ['organizations.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_activity_columns_id'), 'activity_columns', ['id'], unique=False)
    op.create_index(op.f('ix_activity_columns_status'), 'activity_columns', ['status'], unique=False)
    op.create_table('clients',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('name', sa.String(), nullable=False),
    sa.Column('email', sa.String(), nullable=True),
    sa.Column('phone', sa.String(), nullable=True),
    sa.Column('document', sa.String(), nullable=False),
    sa.Column('client_type', sa.Enum('INDIVIDUAL', 'BUSINESS', name='clienttype'), nullable=False),
    sa.Column('status', sa.Enum('ACTIVE', 'INACTIVE', 'PROSPECT', 'ARCHIVED', name='clientstatus'), nullable=False),
    sa.Column('address', sa.String(), nullable=True),
    sa.Column('city', sa.String(), nullable=True),
    sa.Column('state', sa.String(), nullable=True),
    sa.Column('zip_code', sa.String(), nullable=True),
    sa.Column('company_name', sa.String(), nullable=True),
    sa.Column('organization_id', sa.Integer(), nullable=False),
    sa.Column('user_id', sa.Integer(), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=True),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=True),
    sa.ForeignKeyConstraint(['organization_id'], ['organizations.id'], ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['user_id'], ['users.id'], ondelete='SET NULL'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('document', 'organization_id', name='uq_client_document_org')
    )
    op.create_index('idx_client_org_status', 'clients', ['organization_id', 'status'], unique=False)
    op.create_index(op.f('ix_clients_document'), 'clients', ['document'], unique=False)
    op.create_index(op.f('ix_clients_email'), 'clients', ['email'], unique=False)
    op.create_index(op.f('ix_clients_id'), 'clients', ['id'], unique=False)
    op.create_index(op.f('ix_clients_name'), 'clients', ['name'], unique=False)
    op.create_table('invitations',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('email', sa.String(), nullable=False),
    sa.Column('organization_id', sa.Integer(), nullable=False),
    sa.Column('invited_by_id', sa.Integer(), nullable=True),
    sa.Column('status', sa.Enum('PENDING', 'ACCEPTED', 'REJECTED', name='invitationstatus'), nullable=True),
    sa.Column('role', sa.String(), nullable=True),
    sa.Column('profile_id', sa.Integer(), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=True),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=True),
    sa.ForeignKeyConstraint(['invited_by_id'], ['users.id'], ondelete='SET NULL'),
    sa.ForeignKeyConstraint(['organization_id'], ['organizations.id'], ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['profile_id'], ['access_profiles.id'], ondelete='SET NULL'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('email', 'organization_id', 'status', name='uq_email_org_status')
    )
    op.create_index('idx_invitation_email_status', 'invitations', ['email', 'status'], unique=False)
    op.create_index('idx_invitation_org_status', 'invitations', ['organization_id', 'status'], unique=False)
    op.create_index(op.f('ix_invitations_email'), 'invitations', ['email'], unique=False)
    op.create_index(op.f('ix_invitations_id'), 'invitations', ['id'], unique=False)
    op.create_index(op.f('ix_invitations_profile_id'), 'invitations', ['profile_id'], unique=False)
    op.create_index(op.f('ix_invitations_role'), 'invitations', ['role'], unique=False)
    op.create_index(op.f('ix_invitations_status'), 'invitations', ['status'], unique=False)
    op.create_table('mensalidades',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('organization_id', sa.Integer(), nullable=False),
    sa.Column('competencia', sa.Date(), nullable=False),
    sa.Column('valor_centavos', sa.Integer(), nullable=False),
    sa.Column('pago_em', sa.DateTime(timezone=True), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.ForeignKeyConstraint(['organization_id'], ['organizations.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('organization_id', 'competencia', name='uq_mensalidade_competencia')
    )
    op.create_index(op.f('ix_mensalidades_organization_id'), 'mensalidades', ['organization_id'], unique=False)
    op.create_table('activity_attachments',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('activity_id', sa.Integer(), nullable=False),
    sa.Column('file_url', sa.String(), nullable=False),
    sa.Column('file_name', sa.String(), nullable=True),
    sa.Column('uploaded_by_id', sa.Integer(), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=True),
    sa.ForeignKeyConstraint(['activity_id'], ['activities.id'], ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['uploaded_by_id'], ['users.id'], ondelete='SET NULL'),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_activity_attachments_id'), 'activity_attachments', ['id'], unique=False)
    op.create_table('activity_comments',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('activity_id', sa.Integer(), nullable=False),
    sa.Column('author_id', sa.Integer(), nullable=True),
    sa.Column('content', sa.Text(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=True),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=True),
    sa.ForeignKeyConstraint(['activity_id'], ['activities.id'], ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['author_id'], ['users.id'], ondelete='SET NULL'),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_activity_comments_id'), 'activity_comments', ['id'], unique=False)
    op.create_table('activity_history',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('activity_id', sa.Integer(), nullable=False),
    sa.Column('changed_by_id', sa.Integer(), nullable=True),
    sa.Column('field_changed', sa.String(), nullable=False),
    sa.Column('old_value', sa.String(), nullable=True),
    sa.Column('new_value', sa.String(), nullable=True),
    sa.Column('changed_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=True),
    sa.ForeignKeyConstraint(['activity_id'], ['activities.id'], ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['changed_by_id'], ['users.id'], ondelete='SET NULL'),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_activity_history_id'), 'activity_history', ['id'], unique=False)
    op.create_table('activity_participants',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('activity_id', sa.Integer(), nullable=False),
    sa.Column('user_id', sa.Integer(), nullable=False),
    sa.Column('role', sa.String(length=32), nullable=True),
    sa.ForeignKeyConstraint(['activity_id'], ['activities.id'], ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['user_id'], ['users.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('activity_id', 'user_id', name='uq_activity_participants')
    )
    op.create_index(op.f('ix_activity_participants_id'), 'activity_participants', ['id'], unique=False)
    op.create_table('legal_actions',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('number', sa.String(), nullable=False),
    sa.Column('title', sa.String(), nullable=False),
    sa.Column('description', sa.Text(), nullable=True),
    sa.Column('client_id', sa.Integer(), nullable=False),
    sa.Column('user_id', sa.Integer(), nullable=True),
    sa.Column('organization_id', sa.Integer(), nullable=False),
    sa.Column('action_type_id', sa.Integer(), nullable=False),
    sa.Column('legal_status_id', sa.Integer(), nullable=False),
    sa.Column('court_name', sa.String(), nullable=True),
    sa.Column('tribunal', sa.String(), nullable=True),
    sa.Column('comarca', sa.String(), nullable=True),
    sa.Column('vara', sa.String(), nullable=True),
    sa.Column('orgao_julgador', sa.String(), nullable=True),
    sa.Column('competencia', sa.String(), nullable=True),
    sa.Column('magistrado', sa.String(), nullable=True),
    sa.Column('classe_processual_codigo', sa.String(), nullable=True),
    sa.Column('classe_processual_nome', sa.String(), nullable=True),
    sa.Column('assuntos_json', sa.Text(), nullable=True),
    sa.Column('filing_date', sa.Date(), nullable=True),
    sa.Column('data_distribuicao', sa.Date(), nullable=True),
    sa.Column('closing_date', sa.Date(), nullable=True),
    sa.Column('valor_causa', sa.Numeric(precision=15, scale=2), nullable=True),
    sa.Column('segredo_justica', sa.Boolean(), nullable=True),
    sa.Column('datajud_synced_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('datajud_last_update', sa.String(), nullable=True),
    sa.Column('datajud_preserve_manual', sa.Boolean(), nullable=True),
    sa.Column('is_active', sa.Boolean(), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=True),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=True),
    sa.ForeignKeyConstraint(['action_type_id'], ['legal_action_types.id'], ondelete='RESTRICT'),
    sa.ForeignKeyConstraint(['client_id'], ['clients.id'], ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['legal_status_id'], ['legal_action_statuses.id'], ondelete='RESTRICT'),
    sa.ForeignKeyConstraint(['organization_id'], ['organizations.id'], ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['user_id'], ['users.id'], ondelete='SET NULL'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('organization_id', 'number', name='uq_legal_actions_org_number')
    )
    op.create_index('idx_legal_action_client', 'legal_actions', ['client_id'], unique=False)
    op.create_index('idx_legal_action_org_client', 'legal_actions', ['organization_id', 'client_id'], unique=False)
    op.create_index('idx_legal_action_org_status', 'legal_actions', ['organization_id', 'legal_status_id'], unique=False)
    op.create_index(op.f('ix_legal_actions_classe_processual_codigo'), 'legal_actions', ['classe_processual_codigo'], unique=False)
    op.create_index(op.f('ix_legal_actions_id'), 'legal_actions', ['id'], unique=False)
    op.create_index(op.f('ix_legal_actions_number'), 'legal_actions', ['number'], unique=False)
    op.create_index(op.f('ix_legal_actions_title'), 'legal_actions', ['title'], unique=False)
    op.create_index(op.f('ix_legal_actions_tribunal'), 'legal_actions', ['tribunal'], unique=False)
    op.create_table('legal_action_users',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('legal_action_id', sa.Integer(), nullable=False),
    sa.Column('user_id', sa.Integer(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=True),
    sa.ForeignKeyConstraint(['legal_action_id'], ['legal_actions.id'], ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['user_id'], ['users.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('legal_action_id', 'user_id', name='uq_legal_action_user')
    )
    op.create_index(op.f('ix_legal_action_users_id'), 'legal_action_users', ['id'], unique=False)
    op.create_table('notifications',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('user_id', sa.Integer(), nullable=False),
    sa.Column('organization_id', sa.Integer(), nullable=False),
    sa.Column('legal_action_id', sa.Integer(), nullable=True),
    sa.Column('title', sa.String(), nullable=False),
    sa.Column('message', sa.String(), nullable=False),
    sa.Column('read_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=True),
    sa.ForeignKeyConstraint(['legal_action_id'], ['legal_actions.id'], ondelete='SET NULL'),
    sa.ForeignKeyConstraint(['organization_id'], ['organizations.id'], ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['user_id'], ['users.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_notifications_id'), 'notifications', ['id'], unique=False)
    op.create_table('processo_monitoramentos',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('organization_id', sa.Integer(), nullable=False),
    sa.Column('legal_action_id', sa.Integer(), nullable=False),
    sa.Column('escavador_id', sa.BigInteger(), nullable=True),
    sa.Column('numero_cnj', sa.String(), nullable=False),
    sa.Column('numero_digitos', sa.String(length=20), nullable=False),
    sa.Column('status', sa.String(length=32), nullable=False),
    sa.Column('frequencia', sa.String(length=16), nullable=False),
    sa.Column('ativo', sa.Boolean(), nullable=False),
    sa.Column('data_ultima_verificacao', sa.DateTime(timezone=True), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=True),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=True),
    sa.ForeignKeyConstraint(['legal_action_id'], ['legal_actions.id'], ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['organization_id'], ['organizations.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('legal_action_id', name='uq_processo_monitoramento_acao')
    )
    op.create_index('idx_processo_monitoramento_digitos', 'processo_monitoramentos', ['numero_digitos'], unique=False)
    op.create_index('idx_processo_monitoramento_escavador', 'processo_monitoramentos', ['escavador_id'], unique=False)
    op.create_index('idx_processo_monitoramento_org_ativo', 'processo_monitoramentos', ['organization_id', 'ativo', 'status'], unique=False)
    op.create_index(op.f('ix_processo_monitoramentos_id'), 'processo_monitoramentos', ['id'], unique=False)
    op.create_table('processo_movimentos',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('legal_action_id', sa.Integer(), nullable=False),
    sa.Column('codigo', sa.String(), nullable=True),
    sa.Column('nome', sa.String(), nullable=False),
    sa.Column('data_hora', sa.DateTime(timezone=True), nullable=True),
    sa.Column('complemento_json', sa.Text(), nullable=True),
    sa.Column('tratado_em', sa.DateTime(timezone=True), nullable=True),
    sa.ForeignKeyConstraint(['legal_action_id'], ['legal_actions.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index('idx_processo_movimentos_codigo', 'processo_movimentos', ['codigo'], unique=False)
    op.create_index('idx_processo_movimentos_data', 'processo_movimentos', ['legal_action_id', 'data_hora'], unique=False)
    op.create_index('idx_processo_movimentos_legal_action', 'processo_movimentos', ['legal_action_id'], unique=False)
    op.create_index(op.f('ix_processo_movimentos_codigo'), 'processo_movimentos', ['codigo'], unique=False)
    op.create_index(op.f('ix_processo_movimentos_id'), 'processo_movimentos', ['id'], unique=False)
    op.create_table('processo_partes',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('legal_action_id', sa.Integer(), nullable=False),
    sa.Column('polo', sa.String(length=20), nullable=True),
    sa.Column('tipo_participacao', sa.String(length=30), nullable=True),
    sa.Column('nome', sa.String(), nullable=False),
    sa.Column('documento', sa.String(), nullable=True),
    sa.Column('oab', sa.String(), nullable=True),
    sa.Column('client_id', sa.Integer(), nullable=True),
    sa.ForeignKeyConstraint(['client_id'], ['clients.id'], ondelete='SET NULL'),
    sa.ForeignKeyConstraint(['legal_action_id'], ['legal_actions.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index('idx_processo_partes_client', 'processo_partes', ['client_id'], unique=False)
    op.create_index('idx_processo_partes_documento', 'processo_partes', ['documento'], unique=False)
    op.create_index('idx_processo_partes_legal_action', 'processo_partes', ['legal_action_id'], unique=False)
    op.create_index(op.f('ix_processo_partes_documento'), 'processo_partes', ['documento'], unique=False)
    op.create_index(op.f('ix_processo_partes_id'), 'processo_partes', ['id'], unique=False)
    op.create_table('processo_prazos',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('organization_id', sa.Integer(), nullable=False),
    sa.Column('legal_action_id', sa.Integer(), nullable=False),
    sa.Column('escavador_movimentacao_id', sa.String(), nullable=False),
    sa.Column('origem', sa.String(length=32), nullable=False),
    sa.Column('conteudo', sa.Text(), nullable=False),
    sa.Column('data_movimentacao', sa.Date(), nullable=True),
    sa.Column('dias_prazo', sa.Integer(), nullable=True),
    sa.Column('data_vencimento', sa.Date(), nullable=True),
    sa.Column('status', sa.String(length=16), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=True),
    sa.ForeignKeyConstraint(['legal_action_id'], ['legal_actions.id'], ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['organization_id'], ['organizations.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('legal_action_id', 'escavador_movimentacao_id', name='uq_processo_prazo_movimentacao')
    )
    op.create_index('idx_processo_prazo_acao', 'processo_prazos', ['legal_action_id', 'status'], unique=False)
    op.create_index('idx_processo_prazo_org_status', 'processo_prazos', ['organization_id', 'status'], unique=False)
    op.create_index(op.f('ix_processo_prazos_id'), 'processo_prazos', ['id'], unique=False)
    op.create_foreign_key('fk_access_profiles_organization_id', 'access_profiles', 'organizations', ['organization_id'], ['id'], ondelete='CASCADE')
    op.create_foreign_key('fk_organizations_owner_id', 'organizations', 'users', ['owner_id'], ['id'], ondelete='RESTRICT')
    op.create_foreign_key('fk_users_organization_id', 'users', 'organizations', ['organization_id'], ['id'], ondelete='SET NULL')
    op.create_foreign_key('fk_users_profile_id', 'users', 'access_profiles', ['profile_id'], ['id'], ondelete='SET NULL')

    _seed_catalog("legal_action_types", DEFAULT_TYPES)
    _seed_catalog("legal_action_statuses", DEFAULT_STATUSES)


def downgrade() -> None:
    for table in ['processo_prazos', 'processo_partes', 'processo_movimentos', 'processo_monitoramentos', 'notifications', 'legal_action_users', 'legal_actions', 'activity_participants', 'activity_history', 'activity_comments', 'activity_attachments', 'mensalidades', 'invitations', 'clients', 'activity_columns', 'activities', 'users', 'organizations', 'legal_action_types', 'legal_action_statuses', 'jurimetria_dataset', 'escavador_callbacks', 'access_profiles']:
        op.execute(f'DROP TABLE IF EXISTS "{table}" CASCADE')
    for enum in ["clientstatus", "clienttype", "invitationstatus"]:
        op.execute(f"DROP TYPE IF EXISTS {enum}")
