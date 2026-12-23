"""上行分配水位、不可变收据及正常采集。"""
from alembic import op
import sqlalchemy as sa

revision = "20261220_0007"
down_revision = "20261218_0006"
branch_labels = None
depends_on = None


def upgrade():
    op.create_index('uq_task_assignment_scope', 'training_tasks', ['tenant_id', 'site_id', 'edge_node_id', 'session_id', 'id', 'assignment_id'], unique=True)
    op.create_table('assignment_streams',
        sa.Column('assignment_id', sa.String(length=36), nullable=False),
        sa.Column('next_edge_seq', sa.BigInteger(), nullable=False),
        sa.CheckConstraint('next_edge_seq BETWEEN 2 AND 9007199254740991'),
        sa.ForeignKeyConstraint(['assignment_id'], ['training_tasks.assignment_id'], ),
        sa.PrimaryKeyConstraint('assignment_id')
    )
    op.create_table('sync_inbox',
        sa.Column('event_id', sa.String(length=36), nullable=False),
        sa.Column('tenant_id', sa.String(length=36), nullable=False),
        sa.Column('site_id', sa.String(length=36), nullable=False),
        sa.Column('edge_node_id', sa.String(length=36), nullable=False),
        sa.Column('session_id', sa.String(length=36), nullable=False),
        sa.Column('task_id', sa.String(length=36), nullable=False),
        sa.Column('assignment_id', sa.String(length=36), nullable=False),
        sa.Column('sequence', sa.BigInteger(), nullable=False),
        sa.Column('task_version', sa.Integer(), nullable=False),
        sa.Column('kind', sa.String(length=32), nullable=False),
        sa.Column('fingerprint', sa.String(length=64), nullable=False),
        sa.Column('received_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('disposition', sa.String(length=24), nullable=False),
        sa.Column('conflict_reasons', sa.JSON(), nullable=False),
        sa.Column('outcome', sa.String(length=24), nullable=True),
        sa.Column('cancel_event_id', sa.String(length=36), nullable=True),
        sa.Column('capture_id', sa.String(length=36), nullable=True),
        sa.Column('device_id', sa.String(length=36), nullable=True),
        sa.Column('captured_at_utc', sa.String(length=32), nullable=True),
        sa.Column('device_observed_at_raw', sa.JSON(none_as_null=True), nullable=True),
        sa.CheckConstraint("(kind = 'capture.recorded') = (capture_id IS NOT NULL) AND (kind = 'capture.recorded') = (device_id IS NOT NULL)"),
        sa.CheckConstraint("(kind = 'training_task.finished') = (outcome IS NOT NULL)"),
        sa.CheckConstraint("disposition IN ('applied','conflict_recorded')"),
        sa.CheckConstraint("kind IN ('training_task.accepted','training_task.finished','capture.recorded')"),
        sa.CheckConstraint('sequence BETWEEN 1 AND 9007199254740991 AND task_version IN (1,2)'),
        sa.ForeignKeyConstraint(['assignment_id'], ['assignment_streams.assignment_id'], ),
        sa.ForeignKeyConstraint(['cancel_event_id'], ['task_commands.event_id'], ),
        sa.ForeignKeyConstraint(['tenant_id', 'site_id', 'edge_node_id', 'device_id'], ['devices.tenant_id', 'devices.site_id', 'devices.edge_node_id', 'devices.id'], ),
        sa.ForeignKeyConstraint(['tenant_id', 'site_id', 'edge_node_id', 'session_id', 'task_id', 'assignment_id'], ['training_tasks.tenant_id', 'training_tasks.site_id', 'training_tasks.edge_node_id', 'training_tasks.session_id', 'training_tasks.id', 'training_tasks.assignment_id'], ),
        sa.PrimaryKeyConstraint('event_id'),
        sa.UniqueConstraint('assignment_id', 'capture_id', name='uq_inbox_capture'),
        sa.UniqueConstraint('assignment_id', 'sequence', name='uq_inbox_position')
    )
    op.create_index('uq_inbox_once', 'sync_inbox', ['assignment_id', 'kind'], unique=True, sqlite_where=sa.text("kind <> 'capture.recorded'"), postgresql_where=sa.text("kind <> 'capture.recorded'"))


def downgrade():
    tables = ("sync_inbox", "assignment_streams")
    for name in tables:
        if op.get_bind().scalar(sa.text(f"SELECT 1 FROM {name} LIMIT 1")):
            raise RuntimeError(f"拒绝降级：{name} 包含同步历史")
    for name in tables:
        op.drop_table(name)
    op.drop_index("uq_task_assignment_scope", table_name="training_tasks")
