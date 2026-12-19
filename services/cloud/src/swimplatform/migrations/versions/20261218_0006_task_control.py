"""下行训练任务、固定分配、命令水位和控制收据。"""
import sqlalchemy as sa
from alembic import op

revision = "20261218_0006"
down_revision = "20261211_0005"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table('training_tasks',
        sa.Column('id', sa.String(length=36), nullable=False),
        sa.Column('assignment_id', sa.String(length=36), nullable=False),
        sa.Column('tenant_id', sa.String(length=36), nullable=False),
        sa.Column('site_id', sa.String(length=36), nullable=False),
        sa.Column('session_id', sa.String(length=36), nullable=False),
        sa.Column('edge_node_id', sa.String(length=36), nullable=False),
        sa.Column('status', sa.String(length=16), nullable=False),
        sa.Column('projection_revision', sa.BigInteger(), server_default=sa.text('1'), nullable=False),
        sa.CheckConstraint("projection_revision BETWEEN 1 AND 9007199254740991", name="ck_task_projection_revision"),
        sa.CheckConstraint("status in ('assigned','accepted','completed','failed','cancelled')"),
        sa.ForeignKeyConstraint(['tenant_id', 'site_id', 'edge_node_id'], ['edge_nodes.tenant_id', 'edge_nodes.site_id', 'edge_nodes.id']),
        sa.ForeignKeyConstraint(['tenant_id', 'site_id', 'session_id'], ['training_sessions.tenant_id', 'training_sessions.site_id', 'training_sessions.id']),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('assignment_id'),
        sa.UniqueConstraint('edge_node_id', 'id', name='uq_task_node'),
        sa.UniqueConstraint('tenant_id', 'site_id', 'session_id', name='uq_task_session')
    )
    op.create_table('command_streams',
        sa.Column('node_id', sa.String(length=36), nullable=False),
        sa.Column('head', sa.BigInteger(), nullable=False),
        sa.Column('acked', sa.BigInteger(), nullable=False),
        sa.CheckConstraint('acked >= 0 AND acked <= head AND head <= 9007199254740991'),
        sa.ForeignKeyConstraint(['node_id'], ['edge_nodes.id']),
        sa.PrimaryKeyConstraint('node_id')
    )
    op.create_table('task_commands',
        sa.Column('node_id', sa.String(length=36), nullable=False),
        sa.Column('sequence', sa.BigInteger(), nullable=False),
        sa.Column('task_id', sa.String(length=36), nullable=False),
        sa.Column('version', sa.Integer(), nullable=False),
        sa.Column('event_id', sa.String(length=36), nullable=False),
        sa.Column('envelope', sa.JSON(), nullable=False),
        sa.CheckConstraint('version IN (1,2) AND sequence BETWEEN 1 AND 9007199254740991'),
        sa.ForeignKeyConstraint(['node_id', 'task_id'], ['training_tasks.edge_node_id', 'training_tasks.id']),
        sa.ForeignKeyConstraint(['node_id'], ['command_streams.node_id']),
        sa.PrimaryKeyConstraint('node_id', 'sequence'),
        sa.UniqueConstraint('event_id'),
        sa.UniqueConstraint('task_id', 'version', name='uq_task_command_version')
    )
    op.create_table('control_receipts',
        sa.Column('tenant_id', sa.String(length=36), nullable=False),
        sa.Column('site_id', sa.String(length=36), nullable=False),
        sa.Column('user_id', sa.String(length=36), nullable=False),
        sa.Column('operation', sa.String(length=8), nullable=False),
        sa.Column('key_digest', sa.String(length=64), nullable=False),
        sa.Column('session_id', sa.String(length=36), nullable=False),
        sa.Column('request_digest', sa.String(length=64), nullable=False),
        sa.Column('result', sa.JSON(), nullable=False),
        sa.CheckConstraint("operation IN ('assign','cancel')"),
        sa.ForeignKeyConstraint(['tenant_id', 'site_id', 'session_id'], ['training_tasks.tenant_id', 'training_tasks.site_id', 'training_tasks.session_id']),
        sa.ForeignKeyConstraint(['user_id'], ['users.id']),
        sa.PrimaryKeyConstraint('tenant_id', 'site_id', 'user_id', 'operation', 'key_digest')
    )


def downgrade():
    tables = ("control_receipts", "task_commands", "command_streams", "training_tasks")
    for name in tables:
        if op.get_bind().scalar(sa.text(f"SELECT 1 FROM {name} LIMIT 1")):
            raise RuntimeError(f"拒绝降级：{name} 包含同步历史")
    for name in tables:
        op.drop_table(name)
